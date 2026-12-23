"""ORM -> JSON helpers. File paths inside storage/ are exposed as /files/... URLs."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.config import get_settings
from backend.models.entities import (ArtAsset, AudioAsset, GenerationJob, MediaAsset, Project, RenderedVideo,
                                     Scene)
from backend.services.animation.presets import normalize_settings
from backend.services.jobs.service import ACTIVE, JOB_LABELS


def file_url(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    try:
        rel = p.resolve().relative_to(get_settings().storage_dir.resolve())
    except (ValueError, OSError):
        return None
    try:
        v = int(p.stat().st_mtime)
    except OSError:
        return None
    return f"/files/{rel.as_posix()}?v={v}"


def iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def media_dict(m: MediaAsset | None) -> dict[str, Any] | None:
    if m is None:
        return None
    return {
        "id": m.id, "provider": m.provider, "provider_id": m.provider_id, "media_type": m.media_type,
        "url": file_url(m.local_path), "thumbnail_url": file_url(m.thumbnail_path), "width": m.width,
        "height": m.height, "duration": m.duration, "file_size": m.file_size, "author": m.author,
        "license": m.license, "license_url": m.license_url, "attribution": m.attribution,
        "source_page_url": m.source_page_url, "query": m.query, "relevance": m.relevance,
        "created_at": iso(m.created_at),
    }


def audio_dict(a: AudioAsset | None) -> dict[str, Any] | None:
    if a is None:
        return None
    return {"id": a.id, "url": file_url(a.local_path), "duration": round(a.duration, 2), "voice_id": a.voice_id,
            "speech_rate": a.speech_rate, "provider": a.provider, "segments": a.segments}


def art_dict(a: ArtAsset) -> dict[str, Any]:
    return {
        "id": a.id, "kind": a.kind, "key": a.key, "name": a.name, "look": a.look, "status": a.status,
        "source": a.source, "error": a.error, "seed": a.seed, "width": a.width, "height": a.height,
        "image_url": file_url(a.image_path), "cutout_url": file_url(a.cutout_path), "cutout_method": a.cutout_method,
        "seconds": a.seconds, "prompt": a.prompt, "updated_at": iso(a.updated_at),
    }


def scene_dict(s: Scene, position: int | None = None) -> dict[str, Any]:
    return {
        "id": s.id, "project_id": s.project_id, "index": s.index, "number": (position + 1) if position is not None else s.index + 1,
        "role": s.role, "title": s.title, "narration": s.narration, "visual_description": s.visual_description,
        "keywords": s.keywords, "media_type": s.media_type, "text_overlay": s.text_overlay,
        "transition": s.transition, "transition_duration": s.transition_duration, "motion": s.motion,
        "estimated_duration": s.estimated_duration, "duration_override": s.duration_override,
        "clip_duration": s.clip_duration, "planner": s.planner, "status": s.status, "error": s.error,
        "media_needs_review": s.media_needs_review, "media_note": s.media_note,
        "media": media_dict(s.media_asset), "audio": audio_dict(s.audio_asset), "caption_cues": s.caption_cues,
        "animation": s.animation,
        "clip_url": file_url(s.clip_path) if s.clip_hash else None, "updated_at": iso(s.updated_at),
    }


def job_dict(j: GenerationJob | None) -> dict[str, Any] | None:
    if j is None:
        return None
    return {
        "id": j.id, "project_id": j.project_id, "scene_id": j.scene_id, "job_type": j.job_type,
        "label": JOB_LABELS.get(j.job_type, j.job_type), "status": j.status, "stage": j.stage,
        "progress": j.progress, "message": j.message, "error": j.error, "attempts": j.attempts,
        "max_attempts": j.max_attempts, "cancel_requested": j.cancel_requested, "stage_log": j.stage_log,
        "result": j.result, "created_at": iso(j.created_at), "started_at": iso(j.started_at),
        "finished_at": iso(j.finished_at), "updated_at": iso(j.updated_at),
    }


def render_dict(r: RenderedVideo) -> dict[str, Any]:
    return {
        "id": r.id, "project_id": r.project_id, "url": file_url(r.path),
        "download_url": f"/api/renders/{r.id}/download", "srt_url": file_url(r.srt_path),
        "credits_url": file_url(r.credits_path), "thumbnail_url": file_url(r.thumbnail_path),
        "duration": round(r.duration, 2), "width": r.width, "height": r.height, "fps": r.fps,
        "file_size": r.file_size, "has_audio": r.has_audio, "has_subtitles": r.has_subtitles,
        "timeline": r.timeline, "render_seconds": r.render_seconds, "created_at": iso(r.created_at),
        "exists": Path(r.path).exists(),
    }


def _latest_render(p: Project) -> RenderedVideo | None:
    return max(p.renders, key=lambda r: r.created_at) if p.renders else None


def _active_or_latest_job(p: Project) -> GenerationJob | None:
    active = [j for j in p.jobs if j.status in ACTIVE]
    if active:
        return active[0]
    return max(p.jobs, key=lambda j: j.created_at) if p.jobs else None


def project_summary(p: Project) -> dict[str, Any]:
    latest = _latest_render(p)
    thumb = file_url(latest.thumbnail_path) if latest else None
    if thumb is None:
        for s in p.scenes:
            if s.media_asset is not None:
                thumb = file_url(s.media_asset.thumbnail_path)
                break
    return {
        "id": p.id, "title": p.title, "topic": p.topic, "status": p.status, "error": p.error,
        "aspect_ratio": p.aspect_ratio, "duration_target": p.duration_target, "style": p.style,
        "language": p.language, "scene_count": len(p.scenes), "thumbnail_url": thumb,
        "video_mode": p.video_mode or "traditional",
        "latest_render": render_dict(latest) if latest else None, "job": job_dict(_active_or_latest_job(p)),
        "created_at": iso(p.created_at), "updated_at": iso(p.updated_at),
    }


def project_detail(p: Project) -> dict[str, Any]:
    data = project_summary(p)
    data.update({
        "description": p.description, "reference_text": p.reference_text, "input_mode": p.input_mode,
        "user_script": p.user_script, "voice_id": p.voice_id, "speech_rate": p.speech_rate,
        "auto_fit_duration": p.auto_fit_duration, "auto_render": p.auto_render, "music_track": p.music_track,
        "music_volume": p.music_volume, "captions_enabled": p.captions_enabled, "caption_style": p.caption_style,
        "render_settings": p.render_settings, "include_intro": p.include_intro, "include_outro": p.include_outro,
        "call_to_action": p.call_to_action, "script": p.script, "warnings": p.warnings or [],
        "scenes": [scene_dict(s, i) for i, s in enumerate(p.scenes)],
        "renders": [render_dict(r) for r in sorted(p.renders, key=lambda r: r.created_at, reverse=True)],
        "jobs": [job_dict(j) for j in sorted(p.jobs, key=lambda j: j.created_at, reverse=True)[:10]],
        "edited_at": iso(p.edited_at),
        "render_stale": _render_stale(p),
        "animation": normalize_settings(p.animation),
        "art": [art_dict(a) for a in p.art_assets],
    })
    return data


def _render_stale(p: Project) -> bool:
    """True when the user changed something after the latest render was produced."""
    latest = _latest_render(p)
    return bool(latest and p.edited_at and p.edited_at > latest.created_at)
