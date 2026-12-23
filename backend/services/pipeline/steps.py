"""Idempotent pipeline steps. Each step skips work whose output already exists, which is what
lets an interrupted job resume after a restart without redoing finished scenes."""
from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models.entities import AudioAsset, MediaAsset, Project, Scene
from backend.providers.media.base import MediaCandidate
from backend.providers.registry import ProviderRegistry
from backend.services.media.download import MediaDownloadService, StoredMedia
from backend.services.media.search import MediaSearchService
from backend.services.renderer import text_render as tr
from backend.services.renderer.service import RenderService, project_dir
from backend.services.renderer.styles import get_style, orientation_for, output_size
from backend.services.scenes.planner import ScenePlanner, segments_from_script
from backend.services.script.service import ScriptService, plan_script, script_from_user_text
from backend.services.settings_service import get_app_value, set_app_value
from backend.services.subtitles.service import scene_cues
from backend.services.voice.service import VoiceService, narration_hash
from backend.utils.errors import AppError, ProviderError
from backend.utils.text import extract_keywords, word_count

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]
_noop: Progress = lambda f, m: None  # noqa: E731


def add_warning(project: Project, message: str) -> None:
    if message not in (project.warnings or []):
        project.warnings = [*(project.warnings or []), message][-20:]


# --------------------------------------------------------------------------- voice calibration

def words_per_second(session: Session, registry: ProviderRegistry, voice_id: str, rate: float) -> float:
    key = f"wps2:{voice_id}:{round(rate, 2)}"
    cached = get_app_value(session, key)
    if cached:
        return float(cached)
    try:
        wps = VoiceService(registry.tts_for_voice(voice_id)).measure_words_per_second(voice_id, rate)
    except AppError as exc:
        log.warning("voice calibration failed (%s); assuming 2.6 words/s", exc.message)
        return 2.6 * rate
    set_app_value(session, key, wps)
    return wps


# --------------------------------------------------------------------------- script & scenes

def generate_script(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop) -> None:
    wps = words_per_second(session, registry, project.voice_id, project.speech_rate)
    plan = plan_script(project.duration_target, wps)
    if project.input_mode == "script" and project.user_script.strip():
        progress(0.2, "Splitting your script into scenes")
        script = script_from_user_text(project.user_script, plan.n_scenes, project.title if project.title != "Untitled video" else "")
        warnings: list[str] = []
    else:
        progress(0.05, f"Writing script with {registry.config.llm_provider} ({plan.total_words} words target)")
        script, warnings = ScriptService(registry.llm()).generate(
            topic=project.topic, description=project.description, reference=project.reference_text,
            language=project.language, style=project.style, aspect_ratio=project.aspect_ratio, plan=plan,
            cta=project.call_to_action)
    for w in warnings:
        add_warning(project, w)
    project.script = {**script.model_dump(), "words": script.total_words(), "target_words": plan.total_words,
                      "words_per_second": wps}
    if not project.title or project.title == "Untitled video" or project.input_mode == "topic":
        project.title = script.title
    session.flush()


def plan_scenes(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop) -> None:
    from backend.services.script.service import VideoScript

    script = VideoScript.model_validate({k: v for k, v in (project.script or {}).items()
                                         if k in VideoScript.model_fields})
    segments = segments_from_script(script)
    wps = float((project.script or {}).get("words_per_second") or 2.6)
    progress(0.1, f"Planning {len(segments)} scenes")
    llm = None
    try:
        llm = registry.llm()
    except AppError as exc:
        add_warning(project, f"No language model for scene planning: {exc.message}")
    planned, warnings = ScenePlanner(llm).plan(topic=project.topic or project.title, segments=segments,
                                               style=project.style, aspect_ratio=project.aspect_ratio,
                                               words_per_second=wps)
    for w in warnings:
        add_warning(project, w)
    project.scenes.clear()  # delete-orphan cascade removes the previous plan
    session.flush()
    for data in planned:
        project.scenes.append(Scene(project_id=project.id, **data))
    session.flush()


# --------------------------------------------------------------------------- media

def media_services(registry: ProviderRegistry, project: Project) -> tuple[MediaSearchService, MediaDownloadService]:
    cfg = registry.config
    short = int((project.render_settings or {}).get("resolution") or cfg.render_resolution)
    return (MediaSearchService(registry.media_providers(), cfg.media_min_relevance, short),
            MediaDownloadService(registry.all_media_providers(), cfg.max_download_mb))


def store_media(session: Session, project: Project, scene: Scene, stored: StoredMedia, *, provider: str,
                provider_id: str = "", candidate: MediaCandidate | None = None, needs_review: bool = False,
                note: str | None = None) -> MediaAsset:
    asset = MediaAsset(
        project_id=project.id, scene_id=scene.id, provider=provider, provider_id=provider_id,
        media_type=stored.media_type, local_path=str(stored.local_path), thumbnail_path=str(stored.thumbnail_path),
        mime_type=stored.mime_type, width=stored.width, height=stored.height, duration=stored.duration,
        file_size=stored.file_size)
    if candidate is not None:
        asset.query = candidate.query
        asset.source_page_url = candidate.page_url
        asset.download_url = candidate.download_url
        asset.author = candidate.author
        asset.license = candidate.license
        asset.license_url = candidate.license_url
        asset.attribution = candidate.attribution
        asset.relevance = candidate.score
    session.add(asset)
    session.flush()
    scene.media_asset_id = asset.id
    scene.media_asset = asset
    scene.media_needs_review = needs_review
    scene.media_note = note
    scene.clip_hash = None
    if scene.status in ("planned", "failed"):
        scene.status = "media_ready"
    return asset


def placeholder_media(session: Session, project: Project, scene: Scene, note: str) -> MediaAsset:
    W, H = output_size(project.aspect_ratio, 720)
    media_dir = project_dir(project.id) / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    path = media_dir / f"generated_{scene.id}.jpg"
    text = scene.text_overlay or scene.title or (scene.keywords[0] if scene.keywords else project.title)
    tr.render_placeholder_visual(text, W, H, get_style(project.style), project.language, path)
    thumb = path.with_name(path.stem + ".thumb.jpg")
    from PIL import Image
    with Image.open(path) as im:
        im.thumbnail((480, 480))
        im.save(thumb, quality=80)
    stored = StoredMedia(path, thumb, "image", "image/jpeg", W * 2, H * 2, None, path.stat().st_size)
    return store_media(session, project, scene, stored, provider="generated", provider_id=scene.id,
                       needs_review=True, note=note)


def used_media_keys(session: Session, project: Project, exclude_scene: Scene | None = None) -> set[tuple[str, str]]:
    keys = set()
    for s in project.scenes:
        if exclude_scene is not None and s.id == exclude_scene.id:
            continue
        if s.media_asset is not None:
            keys.add((s.media_asset.provider, s.media_asset.provider_id))
    return keys


def auto_media_for_scene(session: Session, project: Project, scene: Scene, search: MediaSearchService,
                         download: MediaDownloadService, avoid_current: bool = False) -> MediaAsset:
    exclude = used_media_keys(session, project, exclude_scene=scene)
    if avoid_current:
        exclude |= {(a.provider, a.provider_id) for a in session.scalars(
            select(MediaAsset).where(MediaAsset.scene_id == scene.id))}
    keywords = list(scene.keywords) or extract_keywords(scene.narration, 3)
    result = search.find_for_scene(keywords, scene.media_type, orientation_for(project.aspect_ratio), exclude,
                                   extract_keywords(project.topic, 2))
    media_dir = project_dir(project.id) / "media"
    tried = 0
    candidate = result.candidate
    while candidate is not None and tried < 3:
        tried += 1
        try:
            stored = download.download(candidate, media_dir)
            return store_media(session, project, scene, stored, provider=candidate.provider,
                               provider_id=candidate.provider_id, candidate=candidate)
        except ProviderError as exc:
            log.warning("download failed for %s/%s: %s", candidate.provider, candidate.provider_id, exc.message)
            result.notes.append(f"Download failed ({candidate.provider}): {exc.message}")
            exclude.add((candidate.provider, candidate.provider_id))
            candidate = search.find_for_scene(keywords, scene.media_type, orientation_for(project.aspect_ratio),
                                              exclude).candidate
    note = "No relevant stock media found automatically — a title card is used. Pick media manually. " + \
           " ".join(result.notes[:3])
    return placeholder_media(session, project, scene, note.strip())


def ensure_media(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop,
                 force: bool = False) -> None:
    search, download = media_services(registry, project)
    scenes = list(project.scenes)
    for i, scene in enumerate(scenes):
        has_media = scene.media_asset is not None and Path(scene.media_asset.local_path).exists()
        if has_media and not force:
            continue
        progress(i / max(len(scenes), 1), f"Finding media for scene {i + 1} of {len(scenes)}")
        auto_media_for_scene(session, project, scene, search, download)
        session.commit()
    for name, reason in search.failed.items():
        add_warning(project, f"Media provider '{name}' was skipped: {reason}")
    if not registry.media_providers():
        add_warning(project, "No stock media provider is available. Add a free Pixabay API key in Settings.")


# --------------------------------------------------------------------------- animated mode

def direct_scenes(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop,
                  force: bool = False, only: Scene | None = None) -> None:
    from backend.services.animation import service as anim
    anim.direct_scenes(session, project, registry, progress, force=force, only=only)


def ensure_art(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop,
               check: Callable[[], None] | None = None, redraw_asset_id: str | None = None) -> None:
    """Directions for every scene, art for every character and place in use, a background per scene."""
    from backend.models.entities import ArtAsset
    from backend.services.animation import service as anim

    if not project.art_assets or any(not s.animation for s in project.scenes):
        anim.direct_scenes(session, project, registry, lambda f, m: progress(0.08 * f, m))
    only = None
    if redraw_asset_id:
        asset = session.get(ArtAsset, redraw_asset_id)
        if asset is None or asset.project_id != project.id:
            from backend.utils.errors import NotFoundError
            raise NotFoundError("That character or place no longer exists")
        anim.redraw(asset)
        only = [asset]
    anim.draw_art(session, project, registry, lambda f, m: progress(0.08 + 0.84 * f, m), check, assets=only)
    anim.assign_backgrounds(session, project, registry, lambda f, m: progress(0.92 + 0.08 * f, m))
    session.flush()


def apply_candidate(session: Session, project: Project, scene: Scene, candidate: MediaCandidate,
                    registry: ProviderRegistry) -> MediaAsset:
    _, download = media_services(registry, project)
    stored = download.download(candidate, project_dir(project.id) / "media")
    return store_media(session, project, scene, stored, provider=candidate.provider,
                       provider_id=candidate.provider_id, candidate=candidate)


def apply_upload(session: Session, project: Project, scene: Scene, src: Path, filename: str,
                 registry: ProviderRegistry) -> MediaAsset:
    _, download = media_services(registry, project)
    stored = download.import_file(src, project_dir(project.id) / "media", f"{scene.id}_{Path(filename).stem}")
    asset = store_media(session, project, scene, stored, provider="upload", provider_id=stored.local_path.name)
    asset.attribution = "Provided by the user"
    asset.license = "User provided"
    return asset


# --------------------------------------------------------------------------- voice & captions

def fit_tempo(project: Project) -> float:
    return float((project.render_settings or {}).get("fit_tempo") or 1.0)


def voice_for_scene(session: Session, project: Project, scene: Scene, registry: ProviderRegistry,
                    force: bool = False) -> AudioAsset:
    rate, tempo = project.speech_rate, fit_tempo(project)
    tts = registry.tts_for_voice(project.voice_id)
    lexicon = registry.config.pronunciations or {}
    h = narration_hash(scene.narration, project.voice_id, rate, tts.name, lexicon, tempo)
    current = scene.audio_asset
    if not force and current is not None and current.text_hash == h and Path(current.local_path).exists():
        return current
    result = VoiceService(tts, lexicon).synthesize(scene.narration, project.voice_id, rate,
                                                   project_dir(project.id) / "audio", f"scene_{scene.id}", tempo)
    asset = AudioAsset(project_id=project.id, scene_id=scene.id, kind="narration", provider=tts.name,
                       voice_id=project.voice_id, speech_rate=rate, text_hash=result.text_hash,
                       local_path=str(result.path), duration=result.duration, sample_rate=result.sample_rate,
                       segments=result.segments)
    session.add(asset)
    session.flush()
    if current is not None and current.local_path != str(result.path):
        Path(current.local_path).unlink(missing_ok=True)
    scene.audio_asset_id = asset.id
    scene.audio_asset = asset
    scene.caption_cues = []
    scene.clip_hash = None
    scene.estimated_duration = round(result.duration, 2)
    if scene.status in ("planned", "media_ready", "failed"):
        scene.status = "voiced"
    return asset


def captions_for_scene(project: Project, scene: Scene, registry: ProviderRegistry) -> list[dict]:
    if scene.audio_asset is None:
        raise AppError("Generate the voice-over before captions")
    cues = scene_cues(registry.subtitles(), scene.audio_asset.segments, Path(scene.audio_asset.local_path),
                      project.aspect_ratio, project.language)
    scene.caption_cues = cues
    return cues


def ensure_voice_and_captions(session: Session, project: Project, registry: ProviderRegistry,
                              progress: Progress = _noop) -> None:
    scenes = list(project.scenes)
    for i, scene in enumerate(scenes):
        if not scene.narration.strip():
            raise AppError(f"Scene {i + 1} has no narration text")
        progress(i / max(len(scenes), 1), f"Generating voice-over for scene {i + 1} of {len(scenes)}")
        before = scene.audio_asset_id
        voice_for_scene(session, project, scene, registry)
        if scene.audio_asset_id != before or not scene.caption_cues:
            captions_for_scene(project, scene, registry)
        session.commit()


def fit_to_duration(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop) -> None:
    """Time-stretch the narration (0.85x-1.2x, pitch preserved) and add scene hold time so the video
    lands near the target length. A second pass corrects rounding."""
    if not project.auto_fit_duration:
        return
    render = RenderService(session, registry)
    target = float(project.duration_target)
    _, total = render.timeline(project, list(project.scenes))
    for attempt in range(2):
        if abs(total - target) <= target * 0.04:
            break
        narration_total = sum(s.audio_asset.duration for s in project.scenes if s.audio_asset)
        if narration_total <= 0:
            return
        rs = dict(project.render_settings or {})
        fit = float(rs.get("fit_tempo") or 1.0)
        desired = max(narration_total + (target - total), narration_total * 0.5)
        new_fit = min(max(fit * narration_total / desired, 0.85), 1.2)
        if abs(new_fit - fit) < 0.01:
            break
        progress(0.2 + 0.25 * attempt, f"Adjusting speech pace to fit {int(target)}s (pass {attempt + 1})")
        rs["fit_tempo"] = round(new_fit, 3)
        project.render_settings = rs
        session.flush()
        ensure_voice_and_captions(session, project, registry)
        _, total = render.timeline(project, list(project.scenes))
    if total < target * 0.96:
        hold = min((target - total) / max(len(project.scenes), 1), 2.5)
        rs = dict(project.render_settings or {})
        rs["extra_hold"] = round(hold, 2)
        project.render_settings = rs
        session.flush()
        _, total = render.timeline(project, list(project.scenes))
    if abs(total - target) > target * 0.1:
        add_warning(project, f"Video is {total:.0f}s for a {int(target)}s target — shorten or lengthen the "
                             "narration in the Script editor for a closer fit.")


def cleanup_project_files(project_id: str) -> None:
    shutil.rmtree(project_dir(project_id), ignore_errors=True)
