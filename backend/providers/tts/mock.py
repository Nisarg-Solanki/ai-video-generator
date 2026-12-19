"""Mock TTS for tests: a quiet tone whose length follows the word count (~2.6 words/second)."""
from __future__ import annotations

import numpy as np

from backend.providers.tts.base import TTSProvider, VoiceInfo


class MockTTSProvider(TTSProvider):
    name = "mock"
    words_per_second = 2.6
    sample_rate = 22050

    def list_voices(self) -> list[VoiceInfo]:
        return [VoiceInfo(id="mock-voice", name="Mock", language="en_US", language_name="English", provider=self.name)]

    def synthesize(self, text: str, voice_id: str, rate: float = 1.0) -> tuple[np.ndarray, int]:
        n_words = max(1, len(text.split()))
        seconds = n_words / (self.words_per_second * rate)
        t = np.arange(int(seconds * self.sample_rate), dtype=np.float32) / self.sample_rate
        tone = 0.2 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))
        return tone.astype(np.float32), self.sample_rate
