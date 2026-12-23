"""Runtime configuration = environment defaults overlaid with values saved from the Settings page.

Provider-specific values (keys, URLs, enabled flags, priority) live in ``provider_configs``;
general defaults live in ``app_settings``.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models.entities import AppSetting, ProviderConfig

SECRET_KEYS = {"pixabay_api_key", "pexels_api_key", "openai_compatible_api_key"}

# flat key -> (kind, provider name, config field) for provider-scoped values
PROVIDER_FIELDS: dict[str, tuple[str, str, str]] = {
    "ollama_url": ("llm", "ollama", "url"),
    "ollama_model": ("llm", "ollama", "model"),
    "openai_compatible_base_url": ("llm", "openai_compatible", "base_url"),
    "openai_compatible_api_key": ("llm", "openai_compatible", "api_key"),
    "openai_compatible_model": ("llm", "openai_compatible", "model"),
    "pixabay_api_key": ("media", "pixabay", "api_key"),
    "pexels_api_key": ("media", "pexels", "api_key"),
    "whisper_model": ("subtitle", "faster_whisper", "model"),
}
PROVIDER_ENABLED: dict[str, tuple[str, str]] = {
    "pixabay_enabled": ("media", "pixabay"),
    "pexels_enabled": ("media", "pexels"),
    "openverse_enabled": ("media", "openverse"),
}
APP_KEYS = {"llm_provider", "tts_provider", "default_voice", "subtitle_provider", "render_resolution",
            "render_fps", "video_encoder", "x264_preset", "x264_crf", "media_provider_order", "pronunciations",
            "image_provider", "image_device"}


@dataclass
class RuntimeConfig:
    llm_provider: str
    ollama_url: str
    ollama_model: str
    openai_compatible_base_url: str
    openai_compatible_api_key: str
    openai_compatible_model: str
    pixabay_api_key: str
    pixabay_enabled: bool
    pexels_api_key: str
    pexels_enabled: bool
    openverse_enabled: bool
    media_provider_order: str
    tts_provider: str
    default_voice: str
    subtitle_provider: str
    whisper_model: str
    render_resolution: int
    render_fps: int
    video_encoder: str
    x264_preset: str
    x264_crf: int
    pronunciations: dict[str, str]
    llm_timeout_seconds: int = 300
    max_download_mb: int = 120
    media_min_relevance: float = 0.2
    image_provider: str = "sdxl_lightning"
    image_device: str = "auto"

    def to_dict(self, mask_secrets: bool = True) -> dict[str, Any]:
        data = asdict(self)
        if mask_secrets:
            for k in SECRET_KEYS:
                v = data.get(k) or ""
                data[k] = (v[:3] + "•" * 8 + v[-3:]) if len(v) > 8 else ("•" * len(v))
                data[f"{k}_set"] = bool(v)
        return data

    def media_order(self) -> list[str]:
        return [p.strip() for p in self.media_provider_order.split(",") if p.strip()]


DEFAULT_PRONUNCIATIONS = {"AI": "A.I.", "e.g.": "for example", "i.e.": "that is", "vs.": "versus", "&": "and"}


def _env_defaults() -> dict[str, Any]:
    s = get_settings()
    return {
        "llm_provider": s.llm_provider, "ollama_url": s.ollama_url, "ollama_model": s.ollama_model,
        "openai_compatible_base_url": s.openai_compatible_base_url,
        "openai_compatible_api_key": s.openai_compatible_api_key,
        "openai_compatible_model": s.openai_compatible_model,
        "pixabay_api_key": s.pixabay_api_key, "pixabay_enabled": True,
        "pexels_api_key": s.pexels_api_key, "pexels_enabled": True,
        "openverse_enabled": s.openverse_enabled, "media_provider_order": s.media_provider_order,
        "tts_provider": s.tts_provider, "default_voice": s.default_voice,
        "subtitle_provider": s.subtitle_provider, "whisper_model": s.whisper_model,
        "render_resolution": s.render_resolution, "render_fps": s.render_fps, "video_encoder": s.video_encoder,
        "x264_preset": s.x264_preset, "x264_crf": s.x264_crf, "pronunciations": dict(DEFAULT_PRONUNCIATIONS),
        "llm_timeout_seconds": s.llm_timeout_seconds, "max_download_mb": s.max_download_mb,
        "media_min_relevance": s.media_min_relevance,
        "image_provider": s.image_provider, "image_device": s.image_device,
    }


def load_runtime_config(session: Session) -> RuntimeConfig:
    values = _env_defaults()
    for row in session.scalars(select(ProviderConfig)):
        for key, (kind, name, field) in PROVIDER_FIELDS.items():
            if row.kind == kind and row.name == name and row.config.get(field) not in (None, ""):
                values[key] = row.config[field]
        for key, (kind, name) in PROVIDER_ENABLED.items():
            if row.kind == kind and row.name == name:
                values[key] = bool(row.enabled)
    for row in session.scalars(select(AppSetting).where(AppSetting.key.in_(APP_KEYS))):
        if row.value is not None:
            values[row.key] = row.value
    allowed = {f.name for f in fields(RuntimeConfig)}
    return RuntimeConfig(**{k: v for k, v in values.items() if k in allowed})


def _provider_row(session: Session, kind: str, name: str) -> ProviderConfig:
    row = session.scalar(select(ProviderConfig).where(ProviderConfig.kind == kind, ProviderConfig.name == name))
    if row is None:
        row = ProviderConfig(kind=kind, name=name, enabled=True, config={})
        session.add(row)
    return row


def save_runtime_config(session: Session, updates: dict[str, Any]) -> RuntimeConfig:
    for key, value in updates.items():
        if key in SECRET_KEYS and isinstance(value, str) and "•" in value:
            continue  # masked value echoed back from the UI: keep the stored secret
        if key in PROVIDER_FIELDS:
            kind, name, field = PROVIDER_FIELDS[key]
            row = _provider_row(session, kind, name)
            row.config = {**(row.config or {}), field: (value.strip() if isinstance(value, str) else value)}
        elif key in PROVIDER_ENABLED:
            kind, name = PROVIDER_ENABLED[key]
            _provider_row(session, kind, name).enabled = bool(value)
        elif key in APP_KEYS:
            row = session.get(AppSetting, key)
            if row is None:
                session.add(AppSetting(key=key, value=value))
            else:
                row.value = value
        if key == "media_provider_order" and isinstance(value, str):
            for prio, name in enumerate([p.strip() for p in value.split(",") if p.strip()]):
                _provider_row(session, "media", name).priority = prio
    session.flush()
    return load_runtime_config(session)


def get_app_value(session: Session, key: str, default: Any = None) -> Any:
    row = session.get(AppSetting, key)
    return row.value if row is not None else default


def set_app_value(session: Session, key: str, value: Any) -> None:
    row = session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=value))
    else:
        row.value = value
