"""Health, options, voices, music library and settings."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from backend.api.deps import registry_for
from backend.api.schemas import SettingsUpdate, VoiceInstallIn, VoicePreviewIn
from backend.api.serializers import file_url
from backend.config import ROOT_DIR, get_settings
from backend.database.session import get_db
from backend.services.animation.presets import options as animation_options
from backend.providers.llm.base import ProviderHealth
from backend.services.jobs.service import live_workers
from backend.services.music.service import AUDIO_EXT, MusicLibrary
from backend.services.renderer.styles import (ASPECT_RATIOS, DEFAULT_CAPTION_STYLE, MOTIONS, RESOLUTIONS, STYLES,
                                              TRANSITIONS)
from backend.services.script.service import LANGUAGES
from backend.services.settings_service import load_runtime_config, save_runtime_config
from backend.services.voice.service import VoiceService
from backend.utils.errors import AppError
from backend.utils.http import quota_blocked

router = APIRouter(prefix="/api", tags=["system"])
_health_cache: dict[str, tuple[float, dict]] = {}


def _h(h: ProviderHealth) -> dict:
    return {"ok": h.ok, "message": h.message, "details": h.details or {}}


@router.get("/health")
def health(fresh: bool = False, db: Session = Depends(get_db)):
    cached = _health_cache.get("health")
    if cached and not fresh and time.time() - cached[0] < 8:
        return cached[1]
    registry = registry_for(db)
    cfg = registry.config
    try:
        llm = _h(registry.llm().health())
    except AppError as exc:
        llm = {"ok": False, "message": exc.message, "details": {}}
    media = {}
    for name, p in registry.all_media_providers().items():
        enabled = registry.media_enabled(name)
        configured = p.is_configured()
        blocked = quota_blocked(name.capitalize()) if enabled and configured else None  # free-tier quota used up
        media[name] = {"ok": enabled and configured and not blocked, "enabled": enabled, "configured": configured,
                       "requires_key": p.requires_key,
                       "message": (blocked or "Ready" if enabled and configured else
                                   "Disabled" if not enabled else "API key not set")}
    voices = []
    for tts in registry.tts_providers():
        voices += [v.to_dict() for v in tts.list_voices()]
    piper_voices = [v for v in voices if v["provider"] == "piper"]
    workers = live_workers(db)
    disk = shutil.disk_usage(get_settings().storage_dir)
    data = {
        "llm": {**llm, "provider": cfg.llm_provider, "model": cfg.ollama_model if cfg.llm_provider == "ollama" else cfg.openai_compatible_model},
        "tts": {"ok": bool(piper_voices), "message": f"{len(piper_voices)} Piper voice(s) installed" if piper_voices
                else "No Piper voices installed — run scripts/install_voices.py", "voices": len(voices)},
        "media": media,
        "media_ready": any(m["ok"] for m in media.values()),
        "renderer": _h(registry.renderer().health()),
        "subtitles": _h(registry.subtitles().health()),
        "worker": {"ok": bool(workers), "count": len(workers),
                   "message": f"{len(workers)} worker(s) running" if workers else
                   "Worker is not running — jobs will wait. Start it with ./start.sh"},
        "disk": {"free_gb": round(disk.free / 1e9, 1), "ok": disk.free > 2e9},
        "animation": _animation_health(registry),
    }
    _health_cache["health"] = (time.time(), data)
    return data


def _animation_health(registry) -> dict:
    """What Animated mode can use on this machine."""
    from backend.services.animation import cutout, depth

    provider = registry.image()
    image = _h(provider.health()) if provider is not None else {
        "ok": False, "message": "Image generation is switched off in Settings", "details": {}}
    has_depth = depth.available()
    vision = cutout.vision_available()
    return {
        "ok": image["ok"], "image": image,
        "depth": {"ok": has_depth, "message": "Depth Anything V2 Small installed" if has_depth else
                  "Depth model missing: parallax uses a simple gradient. Run scripts/install_animation.py --depth"},
        "cutout": {"ok": True, "message": "Apple Vision" if vision else "Colour-key cut-outs (Apple Vision unavailable)"},
        "message": image["message"] if not image["ok"] else "Animated mode is ready",
    }


@router.get("/options")
def options(db: Session = Depends(get_db)):
    registry = registry_for(db)
    voices = []
    for tts in registry.tts_providers():
        voices += [v.to_dict() for v in tts.list_voices()]
    music = MusicLibrary(get_settings().music_dir).list_tracks()
    return {
        "styles": [{"id": k, "label": v["label"], "description": v["description"], "palette": v["palette"],
                    "transition": v["transition"]} for k, v in STYLES.items()],
        "aspect_ratios": [{"id": k, "label": v} for k, v in ASPECT_RATIOS.items()],
        "durations": [{"id": 60, "label": "1 minute"}, {"id": 120, "label": "2 minutes"}],
        "transitions": [{"id": k, "label": v} for k, v in TRANSITIONS.items()],
        "motions": [{"id": k, "label": v} for k, v in MOTIONS.items()],
        "languages": [{"id": k, "label": v} for k, v in LANGUAGES.items()],
        "voices": voices,
        "music": [{**{k: v for k, v in t.items() if k != "path"}, "url": file_url(t["path"])} for t in music],
        "caption_defaults": DEFAULT_CAPTION_STYLE,
        "resolutions": RESOLUTIONS,
        "default_voice": registry.config.default_voice,
        "animation": animation_options(),
    }


# ------------------------------------------------------------------------- voices

@router.get("/voices")
def voices(db: Session = Depends(get_db)):
    registry = registry_for(db)
    out = []
    for tts in registry.tts_providers():
        out += [v.to_dict() for v in tts.list_voices()]
    return out


@router.get("/voices/catalog")
def voice_catalog(db: Session = Depends(get_db)):
    from backend.providers.tts.piper import PiperTTSProvider

    return [v.to_dict() for v in PiperTTSProvider(get_settings().voices_dir).installable_voices()]


@router.post("/voices/install")
def install_voice(body: VoiceInstallIn):
    proc = subprocess.run([sys.executable, str(ROOT_DIR / "scripts" / "install_voices.py"), body.voice_id],
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise AppError(f"Voice install failed: {(proc.stdout + proc.stderr).strip()[-300:]}")
    return {"installed": body.voice_id}


@router.post("/voices/preview")
def preview_voice(body: VoicePreviewIn, db: Session = Depends(get_db)):
    registry = registry_for(db)
    tts = registry.tts_for_voice(body.voice_id)
    path = VoiceService(tts, registry.config.pronunciations).preview(
        body.text, body.voice_id, body.rate, get_settings().storage_dir / "previews")
    return {"url": file_url(str(path))}


# ------------------------------------------------------------------------- music

@router.get("/music")
def music_tracks():
    tracks = MusicLibrary(get_settings().music_dir).list_tracks()
    return [{**{k: v for k, v in t.items() if k != "path"}, "url": file_url(t["path"])} for t in tracks]


@router.post("/music/upload", status_code=201)
def upload_music(file: UploadFile = File(...), title: str = Form(""), license: str = Form(...),
                 mood: str = Form(""), author: str = Form(""), confirm_rights: bool = Form(False)):
    if not confirm_rights:
        raise AppError("Please confirm you have the rights to use this track")
    if not license.strip():
        raise AppError("Enter the track's license (e.g. 'CC0', 'Pixabay Content License', 'Purchased')")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in AUDIO_EXT:
        raise AppError("Unsupported audio format; use MP3, WAV, M4A, AAC, OGG or FLAC")
    stem = "".join(c if c.isalnum() else "_" for c in Path(file.filename or "track").stem)[:60] or "track"
    dest = get_settings().music_dir / f"{stem}{suffix}"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        shutil.copyfileobj(file.file, tmp)
    from backend.utils.ffmpeg import probe
    try:
        if not probe(tmp.name).has_audio:
            raise AppError("The file has no audio stream")
    except Exception:
        Path(tmp.name).unlink(missing_ok=True)
        raise
    shutil.move(tmp.name, dest)
    dest.with_suffix(".json").write_text(json.dumps({"title": title or stem.replace("_", " ").title(),
                                                     "mood": mood, "license": license, "author": author}, indent=2))
    return {"id": dest.name}


# ------------------------------------------------------------------------- settings

@router.get("/settings")
def get_app_settings(db: Session = Depends(get_db)):
    s = get_settings()
    return {"values": load_runtime_config(db).to_dict(mask_secrets=True),
            "paths": {"storage": str(s.storage_dir), "database": s.db_url, "voices": str(s.voices_dir),
                      "music": str(s.music_dir)},
            "env": {"worker_concurrency": s.worker_concurrency, "ffmpeg_threads": s.ffmpeg_threads,
                    "ffmpeg": s.ffmpeg}}


@router.put("/settings")
def update_app_settings(body: SettingsUpdate, db: Session = Depends(get_db)):
    cfg = save_runtime_config(db, body.values)
    _health_cache.clear()
    return {"values": cfg.to_dict(mask_secrets=True)}


@router.post("/settings/test/{provider}")
def test_provider(provider: str, db: Session = Depends(get_db)):
    registry = registry_for(db)
    try:
        if provider in ("ollama", "openai_compatible", "llm"):
            from backend.providers.llm.ollama import OllamaProvider
            from backend.providers.llm.openai_compatible import OpenAICompatibleProvider
            cfg = registry.config
            llm = OllamaProvider(cfg.ollama_url, cfg.ollama_model) if provider == "ollama" else \
                OpenAICompatibleProvider(cfg.openai_compatible_base_url, cfg.openai_compatible_model,
                                         cfg.openai_compatible_api_key) if provider == "openai_compatible" else registry.llm()
            return _h(llm.health())
        media = registry.all_media_providers()
        if provider in media:
            return _h(media[provider].health())
        if provider in ("piper", "tts"):
            voice = registry.config.default_voice
            path = VoiceService(registry.tts_for_voice(voice)).preview("Testing one, two, three.", voice, 1.0,
                                                                         get_settings().storage_dir / "previews")
            return {"ok": True, "message": f"Synthesised a test phrase with {voice}", "details": {"url": file_url(str(path))}}
        if provider == "faster_whisper":
            from backend.providers.subtitles.whisper import FasterWhisperSubtitleProvider
            return _h(FasterWhisperSubtitleProvider(registry.config.whisper_model).health())
        if provider == "ffmpeg":
            return _h(registry.renderer().health())
    except AppError as exc:
        return {"ok": False, "message": exc.message, "details": {}}
    raise AppError(f"Unknown provider '{provider}'")
