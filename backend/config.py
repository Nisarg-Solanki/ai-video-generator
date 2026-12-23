"""Application configuration.

Static configuration comes from environment variables / the project-level .env file.
Runtime-editable values (API keys, provider order, render defaults) are stored in SQLite
and layered on top by ``backend.services.settings_service``; see docs/CONFIGURATION.md.
"""
from __future__ import annotations

import shutil
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


def _find_binary(name: str) -> str:
    for candidate in (shutil.which(name), f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"):
        if candidate and Path(candidate).exists():
            return candidate
    return name


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    # Paths
    storage_dir: Path = ROOT_DIR / "storage"
    data_dir: Path = ROOT_DIR / "data"
    models_dir: Path = ROOT_DIR / "models"
    database_url: str = ""  # default: sqlite:///<data_dir>/app.db

    # Binaries
    ffmpeg_bin: str = ""
    ffprobe_bin: str = ""

    # LLM
    llm_provider: str = "ollama"  # ollama | openai_compatible | mock
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:3b"
    llm_timeout_seconds: int = 300
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = ""

    # Media
    pixabay_api_key: str = ""
    pexels_api_key: str = ""
    openverse_enabled: bool = True
    media_provider_order: str = "pixabay,pexels,openverse"
    max_download_mb: int = 120
    media_min_relevance: float = 0.2

    # Voice
    tts_provider: str = "piper"  # piper | macos_say | mock
    default_voice: str = "en_US-lessac-medium"

    # Subtitles
    subtitle_provider: str = "script"  # script | faster_whisper
    whisper_model: str = "base"

    # Rendering
    render_resolution: int = 720  # short side in pixels
    render_fps: int = 30
    video_encoder: str = "libx264"  # libx264 | h264_videotoolbox
    x264_preset: str = "veryfast"
    x264_crf: int = 21
    ffmpeg_threads: int = 4  # cap so rendering never saturates every core

    # Animated mode: local image generation (models from scripts/install_animation.py)
    image_provider: str = "sdxl_lightning"  # sdxl_lightning | mock | none
    image_device: str = "auto"  # auto | mps | cpu

    # Worker
    worker_concurrency: int = 1
    worker_poll_interval: float = 1.0
    job_max_attempts: int = 3
    job_stale_seconds: int = 90

    # API
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir / 'app.db'}"

    @property
    def ffmpeg(self) -> str:
        return self.ffmpeg_bin or _find_binary("ffmpeg")

    @property
    def ffprobe(self) -> str:
        return self.ffprobe_bin or _find_binary("ffprobe")

    @property
    def voices_dir(self) -> Path:
        return self.models_dir / "voices"

    @property
    def projects_dir(self) -> Path:
        return self.storage_dir / "projects"

    @property
    def music_dir(self) -> Path:
        return self.storage_dir / "music"

    @property
    def cache_dir(self) -> Path:
        return self.storage_dir / "cache"

    @property
    def tmp_dir(self) -> Path:
        return self.storage_dir / "tmp"

    def ensure_dirs(self) -> None:
        for d in (self.storage_dir, self.data_dir, self.projects_dir, self.music_dir,
                  self.cache_dir, self.tmp_dir, self.voices_dir, self.storage_dir / "exports"):
            d.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s


def reset_settings_cache() -> None:
    get_settings.cache_clear()
