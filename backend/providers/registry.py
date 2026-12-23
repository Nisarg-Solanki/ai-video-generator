"""Builds provider instances from the runtime configuration.

Tests (or a future plugin system) can inject instances with ``set_overrides``.
"""
from __future__ import annotations

import threading
from typing import Any

from backend.config import get_settings
from backend.providers.image.base import ImageGenProvider
from backend.providers.llm.base import LLMProvider
from backend.providers.media.base import MediaProvider
from backend.providers.render.base import RenderProvider
from backend.providers.subtitles.base import ScriptSubtitleProvider, SubtitleProvider
from backend.providers.tts.base import TTSProvider
from backend.services.settings_service import RuntimeConfig
from backend.utils.errors import ProviderError

_overrides: dict[str, Any] = {}
_singletons: dict[str, Any] = {}
_lock = threading.Lock()


def set_overrides(**kwargs: Any) -> None:
    """Inject provider instances, e.g. set_overrides(llm=MockLLMProvider(), media=[MockMediaProvider()])."""
    _overrides.update(kwargs)


def clear_overrides() -> None:
    _overrides.clear()


def _singleton(key: str, factory):
    with _lock:
        if key not in _singletons:
            _singletons[key] = factory()
        return _singletons[key]


class ProviderRegistry:
    def __init__(self, config: RuntimeConfig):
        self.config = config

    # ---------------------------------------------------------------- LLM
    def llm(self) -> LLMProvider:
        if "llm" in _overrides:
            return _overrides["llm"]
        name = self.config.llm_provider
        if name == "ollama":
            from backend.providers.llm.ollama import OllamaProvider
            return OllamaProvider(self.config.ollama_url, self.config.ollama_model, self.config.llm_timeout_seconds)
        if name == "openai_compatible":
            from backend.providers.llm.openai_compatible import OpenAICompatibleProvider
            return OpenAICompatibleProvider(self.config.openai_compatible_base_url, self.config.openai_compatible_model,
                                            self.config.openai_compatible_api_key, self.config.llm_timeout_seconds)
        if name == "mock":
            from backend.providers.llm.mock import MockLLMProvider
            return MockLLMProvider()
        raise ProviderError(f"Unknown LLM provider '{name}'")

    # ---------------------------------------------------------------- media
    def all_media_providers(self) -> dict[str, MediaProvider]:
        if "media" in _overrides:
            return {p.name: p for p in _overrides["media"]}
        from backend.providers.media.openverse import OpenverseProvider
        from backend.providers.media.pexels import PexelsProvider
        from backend.providers.media.pixabay import PixabayProvider

        short = int(self.config.render_resolution)
        return {
            "pixabay": PixabayProvider(self.config.pixabay_api_key, short),
            "pexels": PexelsProvider(self.config.pexels_api_key, short),
            "openverse": OpenverseProvider(),
        }

    def media_enabled(self, name: str) -> bool:
        return bool(getattr(self.config, f"{name}_enabled", True))

    def media_providers(self) -> list[MediaProvider]:
        """Enabled and configured providers in priority order."""
        providers = self.all_media_providers()
        if "media" in _overrides:
            return list(providers.values())
        order = self.config.media_order() + [n for n in providers if n not in self.config.media_order()]
        return [providers[n] for n in order
                if n in providers and self.media_enabled(n) and providers[n].is_configured()]

    # ---------------------------------------------------------------- TTS
    def tts_for_voice(self, voice_id: str) -> TTSProvider:
        if "tts" in _overrides:
            return _overrides["tts"]
        if voice_id.startswith("say:"):
            from backend.providers.tts.macos_say import MacOSSayProvider
            return MacOSSayProvider()
        if voice_id == "mock-voice" or self.config.tts_provider == "mock":
            from backend.providers.tts.mock import MockTTSProvider
            return MockTTSProvider()
        from backend.providers.tts.piper import PiperTTSProvider
        return _singleton("piper", lambda: PiperTTSProvider(get_settings().voices_dir))

    def tts_providers(self) -> list[TTSProvider]:
        if "tts" in _overrides:
            return [_overrides["tts"]]
        from backend.providers.tts.macos_say import MacOSSayProvider
        from backend.providers.tts.piper import PiperTTSProvider

        out: list[TTSProvider] = [_singleton("piper", lambda: PiperTTSProvider(get_settings().voices_dir))]
        if MacOSSayProvider.available():
            out.append(MacOSSayProvider())
        return out

    # ---------------------------------------------------------------- subtitles
    def subtitles(self) -> SubtitleProvider:
        if "subtitles" in _overrides:
            return _overrides["subtitles"]
        if self.config.subtitle_provider == "faster_whisper":
            from backend.providers.subtitles.whisper import FasterWhisperSubtitleProvider
            if FasterWhisperSubtitleProvider.installed():
                return FasterWhisperSubtitleProvider(self.config.whisper_model, get_settings().models_dir / "whisper")
        return ScriptSubtitleProvider()

    # ---------------------------------------------------------------- images (Animated mode)
    def image(self) -> ImageGenProvider | None:
        """The image generator, or None when image generation is switched off."""
        if "image" in _overrides:
            return _overrides["image"]
        name = self.config.image_provider
        if name == "sdxl_lightning":
            from backend.providers.image.sdxl import SDXLLightningProvider
            return SDXLLightningProvider(get_settings().models_dir / "sdxl", self.config.image_device)
        if name == "mock":
            from backend.providers.image.mock import MockImageProvider
            return MockImageProvider()
        return None

    # ---------------------------------------------------------------- render
    def renderer(self) -> RenderProvider:
        if "renderer" in _overrides:
            return _overrides["renderer"]
        from backend.providers.render.ffmpeg import FFmpegRenderProvider
        return FFmpegRenderProvider()
