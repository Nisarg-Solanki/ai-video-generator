"""Text-to-speech provider interface."""
from __future__ import annotations

import wave
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from backend.providers.llm.base import ProviderHealth


@dataclass
class VoiceInfo:
    id: str
    name: str
    language: str  # e.g. en_US
    language_name: str
    provider: str
    quality: str = ""
    gender: str = ""
    installed: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TTSProvider(ABC):
    name: str = "base"

    @abstractmethod
    def list_voices(self) -> list[VoiceInfo]:
        ...

    @abstractmethod
    def synthesize(self, text: str, voice_id: str, rate: float = 1.0) -> tuple[np.ndarray, int]:
        """Return (mono float32 samples in [-1, 1], sample_rate). ``rate`` > 1 speaks faster."""

    def health(self) -> ProviderHealth:
        voices = self.list_voices()
        if not voices:
            return ProviderHealth(False, "No voices installed")
        return ProviderHealth(True, f"{len(voices)} voice(s) available")


def write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        width = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if width != 2:
        raise ValueError("Only 16-bit PCM WAV is supported")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr
