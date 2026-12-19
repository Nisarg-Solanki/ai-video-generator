"""FFmpeg render provider.

Scene clips: image Ken Burns (zoompan on an oversized frame for smooth motion) or video
scale/crop/loop, colour grade, text overlays and a caption track, encoded as a fast
intermediate. Assembly: xfade/concat chain over all clips, mixed audio, soft subtitle track,
final H.264/AAC encode with +faststart.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from backend.providers.llm.base import ProviderHealth
from backend.providers.render.base import AssemblySpec, ClipSpec, RenderProvider
from backend.utils.errors import RenderError
from backend.utils.ffmpeg import available_encoders, ffmpeg_version, run_ffmpeg

INTERMEDIATE = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p"]


def zoompan_exprs(motion: str, strength: float, frames: int) -> tuple[str, str, str]:
    n = max(frames - 1, 1)
    p = f"(on/{n})"
    s = f"{strength:.4f}"
    center_x, center_y = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    if motion == "zoom_out":
        return f"1+{s}-{s}*{p}", center_x, center_y
    if motion == "pan_right":
        return f"1+{s}", f"(iw-iw/zoom)*{p}", center_y
    if motion == "pan_left":
        return f"1+{s}", f"(iw-iw/zoom)*(1-{p})", center_y
    if motion == "pan_down":
        return f"1+{s}", center_x, f"(ih-ih/zoom)*{p}"
    if motion == "pan_up":
        return f"1+{s}", center_x, f"(ih-ih/zoom)*(1-{p})"
    if motion == "static":
        return "1", "0", "0"
    return f"1+{s}*{p}", center_x, center_y  # zoom_in


class FFmpegRenderProvider(RenderProvider):
    name = "ffmpeg"

    def render_clip(self, spec: ClipSpec) -> Path:
        W, H, fps = spec.width, spec.height, spec.fps
        frames = max(1, int(round(spec.duration * fps)))
        args: list[str] = []
        filters: list[str] = []

        if spec.media_type == "image":
            # Oversample 2x so zoompan's integer crop positions don't cause visible jitter.
            W2, H2 = W * 2, H * 2
            z, x, y = zoompan_exprs(spec.motion, spec.motion_strength, frames)
            args += ["-i", str(spec.media_path)]
            filters.append(
                f"[0:v]scale={W2}:{H2}:force_original_aspect_ratio=increase:flags=lanczos,crop={W2}:{H2},setsar=1,"
                f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={fps}"
                + (f",{spec.grade}" if spec.grade else "") + "[base]")
        else:
            src = spec.source_duration or 0.0
            ratio = spec.duration / src if src > 0 else 1.0
            if src > 0 and 1.0 < ratio <= 1.6:
                # slightly slow the footage instead of looping it
                args += ["-i", str(spec.media_path)]
                speed = f",setpts={ratio:.4f}*PTS"
            else:
                args += ["-stream_loop", "-1", "-i", str(spec.media_path)]
                speed = ""
            filters.append(
                f"[0:v]setpts=PTS-STARTPTS{speed},fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},setsar=1" + (f",{spec.grade}" if spec.grade else "") + "[base]")

        last = "base"
        input_idx = 1
        for i, ov in enumerate(spec.overlays):
            args += ["-loop", "1", "-framerate", str(fps), "-t", f"{spec.duration:.3f}", "-i", str(ov.png)]
            fade_out_start = max(ov.start, ov.end - ov.fade)
            filters.append(
                f"[{input_idx}:v]format=rgba,fade=t=in:st={ov.start:.3f}:d={ov.fade:.3f}:alpha=1,"
                f"fade=t=out:st={fade_out_start:.3f}:d={ov.fade:.3f}:alpha=1[ov{i}]")
            filters.append(f"[{last}][ov{i}]overlay=0:0:eof_action=pass[o{i}]")
            last = f"o{i}"
            input_idx += 1
        if spec.caption_track:
            args += ["-f", "concat", "-safe", "0", "-i", str(spec.caption_track)]
            filters.append(f"[{input_idx}:v]fps={fps},format=rgba[cap]")
            filters.append(f"[{last}][cap]overlay=0:0:eof_action=pass[capd]")
            last = "capd"
            input_idx += 1
        filters.append(f"[{last}]format=yuv420p[vout]")

        spec.out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = spec.out_path.with_name(spec.out_path.stem + ".part.mp4")
        run_ffmpeg(args + ["-filter_complex", ";".join(filters), "-map", "[vout]", "-frames:v", str(frames),
                           "-r", str(fps), "-an", *INTERMEDIATE, str(tmp)])
        tmp.replace(spec.out_path)
        return spec.out_path

    def assemble(self, spec: AssemblySpec, on_progress: Callable[[float], None] | None = None) -> Path:
        if not spec.items:
            raise RenderError("Nothing to render: the project has no scenes")
        args: list[str] = []
        filters: list[str] = []
        for i, item in enumerate(spec.items):
            args += ["-i", str(item.clip)]
            filters.append(f"[{i}:v]settb=AVTB,fps={spec.fps},format=yuv420p,setsar=1[c{i}]")
        last = "c0"
        timeline = spec.items[0].duration
        for i, item in enumerate(spec.items[1:], start=1):
            out = f"x{i}"
            T = item.transition_duration if item.transition_in != "cut" else 0.0
            if T > 0:
                offset = max(timeline - T, 0.0)
                filters.append(f"[{last}][c{i}]xfade=transition={item.transition_in}:duration={T:.3f}:"
                               f"offset={offset:.3f}[{out}]")
                timeline = offset + item.duration
            else:
                filters.append(f"[{last}][c{i}]concat=n=2:v=1:a=0[{out}]")
                timeline += item.duration
            last = out
        audio_idx = len(spec.items)
        args += ["-i", str(spec.audio_path)]
        maps = ["-map", f"[{last}]", "-map", f"{audio_idx}:a"]
        sub_args: list[str] = []
        if spec.srt_path and spec.srt_path.exists() and spec.srt_path.stat().st_size > 0:
            args += ["-i", str(spec.srt_path)]
            maps += ["-map", f"{audio_idx + 1}:s"]
            sub_args = ["-c:s", "mov_text", "-metadata:s:s:0", f"language={spec.subtitle_language}"]

        if spec.encoder == "h264_videotoolbox":
            vcodec = ["-c:v", "h264_videotoolbox", "-b:v", "6M" if spec.height >= 1080 or spec.width >= 1080 else "3500k",
                      "-pix_fmt", "yuv420p"]
        else:
            vcodec = ["-c:v", "libx264", "-preset", spec.preset, "-crf", str(spec.crf), "-pix_fmt", "yuv420p",
                      "-profile:v", "high"]
        spec.out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = spec.out_path.with_name(spec.out_path.stem + ".part.mp4")
        meta = ["-metadata", f"title={spec.title}"] if spec.title else []
        run_ffmpeg(args + ["-filter_complex", ";".join(filters), *maps, *vcodec, "-r", str(spec.fps),
                           "-c:a", "aac", "-b:a", spec.audio_bitrate, "-ar", "44100", *sub_args, *meta,
                           "-t", f"{spec.total_duration:.3f}", "-movflags", "+faststart", str(tmp)],
                   on_progress=on_progress, total_seconds=spec.total_duration)
        tmp.replace(spec.out_path)
        return spec.out_path

    def health(self) -> ProviderHealth:
        version = ffmpeg_version()
        if not version:
            return ProviderHealth(False, "FFmpeg not found. Install with: brew install ffmpeg")
        enc = available_encoders()
        missing = [e for e in ("libx264", "aac") if e not in enc]
        if missing:
            return ProviderHealth(False, f"FFmpeg is missing encoders: {', '.join(missing)}")
        return ProviderHealth(True, version, {"videotoolbox": "h264_videotoolbox" in enc})
