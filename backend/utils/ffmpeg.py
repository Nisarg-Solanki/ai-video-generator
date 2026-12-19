"""Thin wrappers around the ffmpeg / ffprobe binaries."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np

from backend.config import get_settings
from backend.utils.errors import RenderError


@dataclass
class ProbeResult:
    duration: float
    width: int = 0
    height: int = 0
    fps: float = 0.0
    has_video: bool = False
    has_audio: bool = False
    has_subtitles: bool = False
    video_codec: str = ""
    audio_codec: str = ""
    format_name: str = ""
    streams: list[dict[str, Any]] = field(default_factory=list)


def _tail(text: str, lines: int = 12) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def run_ffmpeg(args: Sequence[str], *, timeout: float = 1800, threads: bool = True,
               on_progress: Callable[[float], None] | None = None, total_seconds: float | None = None) -> None:
    """Run ffmpeg; raise RenderError with the tail of stderr on failure.

    When ``on_progress`` is given, ffmpeg's ``-progress`` output is parsed and the callback
    receives the processed time in seconds.
    """
    s = get_settings()
    cmd: list[str] = [s.ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error"]
    if on_progress:
        cmd += ["-progress", "pipe:1", "-nostats"]
    cmd += list(args)
    if threads and s.ffmpeg_threads > 0 and "-threads" not in args:
        # Place the output-side thread cap right before the output path (last argument).
        cmd = cmd[:-1] + ["-threads", str(s.ffmpeg_threads), cmd[-1]]
    if not on_progress:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0:
            raise RenderError("FFmpeg failed", detail=_tail(proc.stderr) or "unknown error")
        return

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert proc.stdout is not None
    for line in proc.stdout:
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=", 1)[1])
                on_progress(us / 1_000_000)
            except ValueError:
                pass
    stderr = proc.stderr.read() if proc.stderr else ""
    rc = proc.wait(timeout=timeout)
    if rc != 0:
        raise RenderError("FFmpeg failed", detail=_tail(stderr) or "unknown error")


def probe(path: str | Path) -> ProbeResult:
    s = get_settings()
    proc = subprocess.run(
        [s.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RenderError(f"Could not read media file {Path(path).name}", detail=_tail(proc.stderr))
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})
    result = ProbeResult(duration=float(fmt.get("duration") or 0.0), format_name=fmt.get("format_name", ""),
                         streams=streams)
    for st in streams:
        kind = st.get("codec_type")
        if kind == "video" and not result.has_video and st.get("disposition", {}).get("attached_pic", 0) == 0:
            result.has_video = True
            result.width = int(st.get("width") or 0)
            result.height = int(st.get("height") or 0)
            result.video_codec = st.get("codec_name", "")
            rate = st.get("avg_frame_rate") or st.get("r_frame_rate") or "0/1"
            try:
                num, den = rate.split("/")
                result.fps = float(num) / float(den) if float(den) else 0.0
            except (ValueError, ZeroDivisionError):
                result.fps = 0.0
            if not result.duration and st.get("duration"):
                result.duration = float(st["duration"])
        elif kind == "audio":
            result.has_audio = True
            result.audio_codec = st.get("codec_name", "")
        elif kind == "subtitle":
            result.has_subtitles = True
    return result


def verify_integrity(path: str | Path) -> list[str]:
    """Decode the whole file; return a list of decoder errors (empty list == healthy)."""
    s = get_settings()
    proc = subprocess.run([s.ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"],
                          capture_output=True, text=True, timeout=900)
    errors = [ln for ln in proc.stderr.splitlines() if ln.strip()]
    if proc.returncode != 0 and not errors:
        errors = [f"ffmpeg exited with {proc.returncode}"]
    return errors


def decode_audio(path: str | Path, sample_rate: int = 44100, channels: int = 1) -> np.ndarray:
    """Decode any audio file to float32 samples, shape (n,) for mono or (n, channels)."""
    s = get_settings()
    proc = subprocess.run(
        [s.ffmpeg, "-v", "error", "-i", str(path), "-f", "f32le", "-acodec", "pcm_f32le",
         "-ac", str(channels), "-ar", str(sample_rate), "pipe:1"],
        capture_output=True, timeout=300)
    if proc.returncode != 0:
        raise RenderError(f"Could not decode audio {Path(path).name}",
                          detail=_tail(proc.stderr.decode(errors="replace")))
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    if channels > 1:
        samples = samples.reshape(-1, channels)
    return samples.copy()


def extract_frame(video: str | Path, out_path: str | Path, at: float = 0.5, width: int = 480) -> Path:
    out = Path(out_path)
    run_ffmpeg(["-ss", f"{max(at, 0):.3f}", "-i", str(video), "-frames:v", "1",
                "-vf", f"scale={width}:-2", "-q:v", "4", str(out)], threads=False)
    return out


def sample_frame_rgb(video: str | Path, at: float, size: int = 32) -> np.ndarray:
    """Return a small RGB frame (size x size x 3) at time ``at`` — used by tests to check scene order."""
    s = get_settings()
    proc = subprocess.run(
        [s.ffmpeg, "-v", "error", "-ss", f"{at:.3f}", "-i", str(video), "-frames:v", "1",
         "-vf", f"scale={size}:{size}", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
        capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        raise RenderError("Could not sample frame", detail=_tail(proc.stderr.decode(errors="replace")))
    return np.frombuffer(proc.stdout, dtype=np.uint8).reshape(size, size, 3)


def ffmpeg_version() -> str | None:
    try:
        proc = subprocess.run([get_settings().ffmpeg, "-version"], capture_output=True, text=True, timeout=10)
        return proc.stdout.splitlines()[0] if proc.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def available_encoders() -> set[str]:
    try:
        proc = subprocess.run([get_settings().ffmpeg, "-hide_banner", "-encoders"],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return set()
    names = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 6:
            names.add(parts[1])
    return names
