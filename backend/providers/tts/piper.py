"""Piper TTS — fast local neural voices running on CPU via onnxruntime.

Voices live in models/voices/<voice>.onnx with the matching .onnx.json config.
Install more with: python scripts/install_voices.py <voice-key>
"""
from __future__ import annotations

import json
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

from backend.providers.tts.base import TTSProvider, VoiceInfo
from backend.utils.errors import ProviderError

_GENDER_HINTS = {
    "lessac": "female", "amy": "female", "alba": "female", "jenny_dioco": "female", "kristin": "female",
    "ljspeech": "female", "priyamvada": "female", "siwis": "female", "kathleen": "female", "cori": "female",
    "ryan": "male", "alan": "male", "joe": "male", "john": "male", "danny": "male", "kusal": "male",
    "davefx": "male", "thorsten": "male", "pratham": "male", "rohan": "male", "northern_english_male": "male",
}


class PiperTTSProvider(TTSProvider):
    name = "piper"
    _cache_lock = threading.Lock()

    def __init__(self, voices_dir: Path, max_loaded: int = 2):
        self.voices_dir = voices_dir
        self.max_loaded = max_loaded
        self._loaded: "OrderedDict[str, object]" = OrderedDict()

    def _catalog(self) -> dict:
        path = self.voices_dir / "voices.json"
        try:
            return json.loads(path.read_text()) if path.exists() else {}
        except (OSError, ValueError):
            return {}

    def list_voices(self) -> list[VoiceInfo]:
        catalog = self._catalog()
        voices = []
        for onnx in sorted(self.voices_dir.glob("*.onnx")):
            key = onnx.stem
            if not onnx.with_suffix(".onnx.json").exists():
                continue
            info = catalog.get(key, {})
            lang = info.get("language", {})
            parts = key.split("-")
            name = info.get("name") or (parts[1] if len(parts) > 1 else key)
            voices.append(VoiceInfo(
                id=key, name=name.replace("_", " ").title(), language=lang.get("code") or parts[0],
                language_name=(f"{lang.get('name_english')} ({lang.get('country_english')})" if lang else parts[0]),
                provider=self.name, quality=info.get("quality") or (parts[2] if len(parts) > 2 else ""),
                gender=_GENDER_HINTS.get(name, "")))
        return voices

    def installable_voices(self) -> list[VoiceInfo]:
        installed = {v.id for v in self.list_voices()}
        out = []
        for key, info in sorted(self._catalog().items()):
            lang = info.get("language", {})
            out.append(VoiceInfo(
                id=key, name=info.get("name", key).replace("_", " ").title(), language=lang.get("code", ""),
                language_name=f"{lang.get('name_english', '')} ({lang.get('country_english', '')})",
                provider=self.name, quality=info.get("quality", ""), gender=_GENDER_HINTS.get(info.get("name", ""), ""),
                installed=key in installed))
        return out

    def _voice(self, voice_id: str):
        from piper_tts import PiperVoice  # imported lazily: loads onnxruntime

        with self._cache_lock:
            if voice_id in self._loaded:
                self._loaded.move_to_end(voice_id)
                return self._loaded[voice_id]
            model = self.voices_dir / f"{voice_id}.onnx"
            if not model.exists() or not model.with_suffix(".onnx.json").exists():
                raise ProviderError(f"Piper voice '{voice_id}' is not installed. "
                                    f"Run: python scripts/install_voices.py {voice_id}")
            voice = PiperVoice.load(model)
            self._loaded[voice_id] = voice
            while len(self._loaded) > self.max_loaded:
                self._loaded.popitem(last=False)
            return voice

    def synthesize(self, text: str, voice_id: str, rate: float = 1.0) -> tuple[np.ndarray, int]:
        from piper_tts import SynthesisConfig

        voice = self._voice(voice_id)
        rate = min(max(rate, 0.5), 2.0)
        cfg = SynthesisConfig(length_scale=1.0 / rate, normalize_audio=True)
        chunks = []
        sample_rate = voice.config.sample_rate
        for chunk in voice.synthesize(text, syn_config=cfg):
            sample_rate = chunk.sample_rate
            chunks.append(np.asarray(chunk.audio_float_array, dtype=np.float32))
        if not chunks:
            raise ProviderError("Piper produced no audio for the given text")
        return np.concatenate(chunks), sample_rate
