"""Video rendering orchestration with per-scene caching.

Each scene clip is keyed by a hash of everything that affects its pixels; unchanged scenes are
reused, so editing one scene re-renders that clip plus the (fast) final assembly only.
"""
from __future__ import annotations

import logging
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models.entities import Project, RenderedVideo, Scene
from backend.providers.registry import ProviderRegistry
from backend.providers.render.base import AssemblyItem, AssemblySpec, ClipSpec, OverlaySpec
from backend.services.music.service import MusicLibrary, mix_audio
from backend.services.renderer import text_render as tr
from backend.services.renderer.styles import (AUTO_MOTION_CYCLE, get_style, output_size,
                                              resolve_caption_style)
from backend.services.renderer.timeline import TimelineInput, TimelineItem, compute_timeline
from backend.services.subtitles.service import write_srt
from backend.utils.errors import RenderError
from backend.utils.ffmpeg import available_encoders, extract_frame, probe, verify_integrity
from backend.utils.text import slugify, stable_hash

log = logging.getLogger(__name__)
RENDER_VERSION = 5  # 5: headline moves to the lower third when captions are at the top
ANIMATION_VERSION = 2  # bump when the compositor output changes for the same spec
KEEP_RENDERS = 3

Progress = Callable[[float, str], None]


def project_dir(project_id: str) -> Path:
    return get_settings().projects_dir / project_id


class RenderService:
    def __init__(self, session: Session, registry: ProviderRegistry):
        self.session = session
        self.registry = registry
        self.renderer = registry.renderer()

    # ------------------------------------------------------------------ settings
    def output_settings(self, project: Project) -> dict[str, Any]:
        cfg = self.registry.config
        rs = project.render_settings or {}
        short = int(rs.get("resolution") or cfg.render_resolution)
        fps = int(rs.get("fps") or cfg.render_fps)
        width, height = output_size(project.aspect_ratio, short)
        encoder = rs.get("encoder") or cfg.video_encoder
        if encoder == "h264_videotoolbox" and "h264_videotoolbox" not in available_encoders():
            encoder = "libx264"
        return {"width": width, "height": height, "fps": fps, "encoder": encoder,
                "preset": rs.get("preset") or cfg.x264_preset, "crf": int(rs.get("crf") or cfg.x264_crf)}

    def timeline(self, project: Project, scenes: list[Scene]) -> tuple[list[TimelineItem], float]:
        style = get_style(project.style)
        extra_hold = float((project.render_settings or {}).get("extra_hold") or 0.0)
        inputs: list[TimelineInput] = []
        if project.include_intro:
            inputs.append(TimelineInput("intro"))
        for s in scenes:
            narr = s.audio_asset.duration if s.audio_asset else 0.0
            inputs.append(TimelineInput("scene", s.id, narr, s.transition, s.transition_duration,
                                        s.duration_override, extra_hold))
        if project.include_outro:
            out_tr = style["transition"] if style["transition"] not in ("cut",) else "fade"
            inputs.append(TimelineInput("outro", transition=out_tr, transition_duration=0.6))
        return compute_timeline(inputs)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _media_fingerprint(path: Path) -> dict[str, Any]:
        st = path.stat()
        return {"p": str(path), "s": st.st_size, "m": int(st.st_mtime)}

    @staticmethod
    def _still_for(scene: Scene | None, out: Path, width: int) -> Path | None:
        if scene is None or scene.media_asset is None:
            return None
        media = Path(scene.media_asset.local_path)
        if not media.exists():
            return None
        if scene.media_asset.media_type == "image":
            return media
        try:
            return extract_frame(media, out, at=min(1.0, (scene.media_asset.duration or 2) / 2), width=width)
        except RenderError:
            return None

    def _animation_spec(self, project: Project, scene: Scene, item: TimelineItem,
                        out: dict[str, Any]) -> dict[str, Any] | None:
        """The compositor spec for an animated scene, or None to use the Ken Burns renderer
        (Traditional mode, a scene without a direction, or a video background)."""
        if not project.is_animated or not scene.animation or scene.media_asset is None:
            return None
        if scene.media_asset.media_type != "image":
            return None  # footage already moves; it is rendered as in Traditional mode
        from backend.services.animation.depth import depth_for
        from backend.services.animation.presets import normalize_settings
        from backend.services.animation.spec import build_spec

        background = Path(scene.media_asset.local_path)
        cutouts = {a.key: a.cutout_path for a in project.art_assets
                   if a.kind == "character" and a.status == "ready" and a.cutout_path and Path(a.cutout_path).exists()}
        try:
            depth = str(depth_for(background))
        except (ValueError, OSError) as exc:
            log.warning("depth map failed for %s: %s", background.name, exc)
            depth = None
        sentences = scene.audio_asset.segments if scene.audio_asset else []
        return build_spec(direction=scene.animation, duration=item.duration, narration_offset=item.narration_offset,
                          sentences=sentences or [], size=(out["width"], out["height"]), fps=out["fps"],
                          intensity=normalize_settings(project.animation)["intensity"], background=str(background),
                          depth=depth, cutouts=cutouts, seed=int(stable_hash(scene.id)[:6], 16))

    def _motion(self, scene: Scene, position: int) -> str:
        return scene.motion if scene.motion and scene.motion != "auto" else AUTO_MOTION_CYCLE[position % len(AUTO_MOTION_CYCLE)]

    # ------------------------------------------------------------------ clips
    def _render_scene_clip(self, project: Project, scene: Scene, item: TimelineItem, position: int,
                           out: dict[str, Any], clips_dir: Path) -> bool:
        """Render one scene clip if its inputs changed. Returns True when a render happened."""
        if scene.media_asset is None or not Path(scene.media_asset.local_path).exists():
            raise RenderError(f"Scene {position + 1} has no media. Pick an image or video for it first.")
        style = get_style(project.style)
        cap_style = resolve_caption_style(project.style, project.caption_style)
        media = Path(scene.media_asset.local_path)
        cues = scene.caption_cues if project.captions_enabled else []
        motion = self._motion(scene, position)
        W, H, fps = out["width"], out["height"], out["fps"]
        overlay_start = max(0.3, item.transition_duration * 0.8)
        overlay_end = min(item.duration - 0.3, overlay_start + 4.0)
        anim = self._animation_spec(project, scene, item, out)
        anim_fp = None
        if anim is not None:
            files = [anim["background"]["image"], anim["background"]["depth"]] + [c["image"] for c in anim["characters"]]
            anim_fp = {"v": ANIMATION_VERSION, "spec": anim,
                       "files": [self._media_fingerprint(Path(f)) for f in files if f and Path(f).exists()]}
        key_data = {
            "v": RENDER_VERSION, "media": self._media_fingerprint(media), "type": scene.media_asset.media_type,
            "dur": item.duration, "offset": item.narration_offset, "motion": motion,
            "strength": style["motion_strength"], "grade": style["grade"], "overlay": scene.text_overlay.strip(),
            "ov": [overlay_start, overlay_end], "cues": cues, "cap": cap_style, "W": W, "H": H, "fps": fps,
            "lang": project.language, "style": project.style,
        }
        if anim_fp is not None:  # only animated scenes: Traditional clips keep their cached hashes
            key_data["anim"] = anim_fp
        key = stable_hash(key_data)
        clip = clips_dir / f"scene_{scene.id}.mp4"
        if scene.clip_hash == key and clip.exists():
            return False
        work = clips_dir / f"work_{scene.id}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        overlays = []
        if scene.text_overlay.strip() and overlay_end - overlay_start > 1.0:
            # keep the headline clear of captions that are burned in at the top
            where = "lower" if cues and cap_style.get("position") == "top" else "top"
            png = tr.render_text_overlay(scene.text_overlay.strip(), W, H, style, project.language, work / "overlay.png",
                                         position=where)
            overlays.append(OverlaySpec(png, overlay_start, overlay_end))
        track = None
        if cues:
            track = tr.build_caption_track(cues, W, H, cap_style, project.language, item.narration_offset,
                                           item.duration, work / "captions")
        media_type, source_duration = scene.media_asset.media_type, scene.media_asset.duration
        if anim is not None:
            from backend.services.animation.compositor import render_scene
            settings = get_settings()
            media = render_scene(anim, work / "animated.mp4", settings.ffmpeg, settings.ffmpeg_threads)
            media_type, source_duration = "video", item.duration
        self.renderer.render_clip(ClipSpec(
            out_path=clip, width=W, height=H, fps=fps, duration=item.duration, media_path=media,
            media_type=media_type, motion=motion, motion_strength=style["motion_strength"],
            grade=style["grade"], overlays=overlays, caption_track=track,
            source_duration=source_duration))
        shutil.rmtree(work, ignore_errors=True)
        scene.clip_path, scene.clip_hash, scene.clip_duration = str(clip), key, item.duration
        scene.status = "rendered"
        return True

    def _render_card(self, project: Project, kind: str, item: TimelineItem, source_scene: Scene | None,
                     out: dict[str, Any], clips_dir: Path, credits_line: str) -> Path:
        style = get_style(project.style)
        W, H, fps = out["width"], out["height"], out["fps"]
        script = project.script or {}
        if kind == "intro":
            title = project.title or "Untitled"
            topic = project.topic.strip()
            subtitle = topic if topic and topic.lower() != title.lower() and len(topic) <= 70 else ""
            footer = ""
        else:
            title = "Thanks for watching"
            subtitle = (script.get("call_to_action") or project.call_to_action or "").strip()
            footer = credits_line
        media_fp = None
        if source_scene and source_scene.media_asset and Path(source_scene.media_asset.local_path).exists():
            media_fp = self._media_fingerprint(Path(source_scene.media_asset.local_path))
        key = stable_hash({"v": RENDER_VERSION, "kind": kind, "title": title, "sub": subtitle, "footer": footer,
                           "media": media_fp, "dur": item.duration, "W": W, "H": H, "fps": fps,
                           "style": project.style, "lang": project.language})
        clip = clips_dir / f"{kind}.mp4"
        marker = clips_dir / f"{kind}.hash"
        if clip.exists() and marker.exists() and marker.read_text() == key:
            return clip
        work = clips_dir / f"work_{kind}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        still = self._still_for(source_scene, work / "still.jpg", W)
        bg = tr.make_card_background(W, H, style, still, work / "bg.jpg")
        overlay = tr.render_title_overlay(title, subtitle, W, H, style, project.language, work / "title.png", footer)
        start = 0.25 if kind == "intro" else max(0.3, item.transition_duration * 0.7)
        self.renderer.render_clip(ClipSpec(
            out_path=clip, width=W, height=H, fps=fps, duration=item.duration, media_path=bg, media_type="image",
            motion="zoom_in", motion_strength=0.06, grade="",
            overlays=[OverlaySpec(overlay, start, item.duration + 1.0, fade=0.5)]))
        marker.write_text(key)
        shutil.rmtree(work, ignore_errors=True)
        return clip

    # ------------------------------------------------------------------ main entry
    def render(self, project: Project, job_id: str | None = None, progress: Progress | None = None) -> RenderedVideo:
        report = progress or (lambda f, m: None)
        t0 = time.time()
        scenes = list(project.scenes)
        if not scenes:
            raise RenderError("The project has no scenes to render")
        for i, s in enumerate(scenes):
            if s.audio_asset is None or not Path(s.audio_asset.local_path).exists():
                raise RenderError(f"Scene {i + 1} has no narration audio yet")
        out = self.output_settings(project)
        pdir = project_dir(project.id)
        clips_dir, exports_dir = pdir / "clips", pdir / "exports"
        clips_dir.mkdir(parents=True, exist_ok=True)
        exports_dir.mkdir(parents=True, exist_ok=True)
        items, total = self.timeline(project, scenes)
        by_id = {s.id: s for s in scenes}

        providers = sorted({s.media_asset.provider for s in scenes if s.media_asset})
        provider_names = {"pixabay": "Pixabay", "pexels": "Pexels", "openverse": "Openverse contributors",
                          "upload": "own media", "generated": "generated graphics", "mock": "test media",
                          "ai_art": "art drawn locally (SDXL-Lightning)"}
        credits_line = "Visuals: " + ", ".join(provider_names.get(p, p) for p in providers) + \
                       " · Narration: local AI voice · Full credits in description"

        # 1) clips — 0..60%
        rendered = 0
        n_items = len(items)
        for k, item in enumerate(items):
            report(0.6 * k / n_items, f"Rendering {'scene ' + str(scenes.index(by_id[item.scene_id]) + 1) if item.scene_id else item.kind}")
            if item.kind == "scene":
                scene = by_id[item.scene_id]
                if self._render_scene_clip(project, scene, item, scenes.index(scene), out, clips_dir):
                    rendered += 1
                    self.session.commit()  # keep finished clips even if a later step fails
            else:
                src = scenes[0] if item.kind == "intro" else scenes[-1]
                self._render_card(project, item.kind, item, src, out, clips_dir, credits_line)

        # 2) audio — 60..65%
        report(0.6, "Mixing narration and music")
        music = MusicLibrary(get_settings().music_dir).resolve(project.music_track, project.style)
        placements = [(Path(by_id[i.scene_id].audio_asset.local_path), i.start + i.narration_offset)
                      for i in items if i.kind == "scene"]
        mix_path = pdir / "audio" / "mix.wav"
        mix_info = mix_audio(total, placements, music, project.music_volume, mix_path)

        # 3) subtitles (sidecar SRT + soft track)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base_name = f"{slugify(project.title)}_{stamp}"
        srt_entries = []
        for item in items:
            if item.kind != "scene":
                continue
            scene = by_id[item.scene_id]
            for cue in scene.caption_cues or []:
                start = item.start + item.narration_offset + cue["start"]
                end = min(item.start + item.narration_offset + cue["end"], item.end)
                if end > start:
                    srt_entries.append((start, end, cue["text"]))
        srt_path = write_srt(srt_entries, exports_dir / f"{base_name}.srt") if srt_entries else None

        # 4) assemble — 65..95%
        report(0.65, "Assembling final video")
        assembly = AssemblySpec(
            items=[AssemblyItem(clip=(Path(by_id[i.scene_id].clip_path) if i.kind == "scene" else clips_dir / f"{i.kind}.mp4"),
                                duration=i.duration, transition_in=i.transition_in,
                                transition_duration=i.transition_duration) for i in items],
            audio_path=mix_path, out_path=exports_dir / f"{base_name}.mp4", width=out["width"], height=out["height"],
            fps=out["fps"], total_duration=total, srt_path=srt_path,
            subtitle_language={"en": "eng", "es": "spa", "fr": "fra", "de": "deu", "hi": "hin", "it": "ita",
                               "pt": "por"}.get(project.language.split("_")[0], "und"),
            encoder=out["encoder"], preset=out["preset"], crf=out["crf"], title=project.title)
        final = self.renderer.assemble(assembly, on_progress=lambda s: report(0.65 + 0.3 * min(s / total, 1.0),
                                                                              "Encoding final video"))

        # 5) verify — 95..100%
        report(0.95, "Verifying output file")
        info = probe(final)
        if abs(info.duration - total) > 1.0:
            raise RenderError(f"Rendered duration {info.duration:.1f}s does not match timeline {total:.1f}s")
        if not info.has_video or not info.has_audio:
            raise RenderError("Rendered file is missing its video or audio stream")
        errors = verify_integrity(final)
        if errors:
            raise RenderError("Rendered file failed the integrity check", detail="\n".join(errors[:5]))
        thumb = exports_dir / f"{base_name}.jpg"
        try:
            extract_frame(final, thumb, at=min(total * 0.3, 5.0), width=640)
        except RenderError:
            thumb = None  # type: ignore[assignment]
        credits = exports_dir / f"{base_name}_credits.txt"
        credits.write_text(self.credits_text(project, scenes, music), encoding="utf-8")

        video = RenderedVideo(
            project_id=project.id, job_id=job_id, path=str(final), srt_path=str(srt_path) if srt_path else None,
            credits_path=str(credits), thumbnail_path=str(thumb) if thumb else None, duration=info.duration,
            width=info.width, height=info.height, fps=info.fps, file_size=final.stat().st_size,
            has_audio=info.has_audio, has_subtitles=info.has_subtitles,
            timeline=[{**i.to_dict(), "scene_number": (scenes.index(by_id[i.scene_id]) + 1) if i.scene_id else None}
                      for i in items],
            render_seconds=round(time.time() - t0, 2))
        self.session.add(video)
        self.session.flush()
        self._prune_old_renders(project, keep_id=video.id)
        log.info("rendered %s (%s scene clips re-rendered, %.1fs total, mix=%s)", final.name, rendered, total, mix_info)
        report(1.0, "Done")
        return video

    def _prune_old_renders(self, project: Project, keep_id: str) -> None:
        renders = sorted(project.renders, key=lambda r: r.created_at, reverse=True)
        for old in renders[KEEP_RENDERS:]:
            if old.id == keep_id:
                continue
            for p in (old.path, old.srt_path, old.credits_path, old.thumbnail_path):
                if p:
                    Path(p).unlink(missing_ok=True)
            self.session.delete(old)

    @staticmethod
    def credits_text(project: Project, scenes: list[Scene], music: Path | None) -> str:
        lines = [f"{project.title}", "", "MEDIA CREDITS"]
        for i, s in enumerate(scenes, start=1):
            m = s.media_asset
            if m is None:
                continue
            if m.provider in ("upload",):
                lines.append(f"Scene {i}: own media")
            elif m.provider == "generated":
                lines.append(f"Scene {i}: generated title card")
            elif m.provider == "ai_art":
                lines.append(f"Scene {i}: {m.attribution} — License: {m.license}")
            else:
                lic = f" — License: {m.license}" + (f" ({m.license_url})" if m.license_url else "")
                lines.append(f"Scene {i}: {m.attribution or m.author}{lic}")
        if music is not None:
            meta = music.with_suffix(".json")
            lic = ""
            if meta.exists():
                import json
                try:
                    lic = json.loads(meta.read_text()).get("license", "")
                except ValueError:
                    lic = ""
            lines += ["", f"Music: {music.stem.replace('_', ' ').title()}" + (f" — {lic}" if lic else "")]
        lines += ["", "Narration: synthesised locally with Piper TTS."]
        return "\n".join(lines) + "\n"
