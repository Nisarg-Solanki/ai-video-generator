"""macOS built-in `say` voices — a zero-setup local fallback when no Piper voice is installed."""
from __future__ import annotations

import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from backend.providers.tts.base import TTSProvider, VoiceInfo
from backend.utils.errors import ProviderError
from backend.utils.ffmpeg import decode_audio

SAMPLE_RATE = 22050


class MacOSSayProvider(TTSProvider):
    name = "macos_say"

    @staticmethod
    def available() -> bool:
        return platform.system() == "Darwin" and shutil.which("say") is not None

    def list_voices(self) -> list[VoiceInfo]:
        if not self.available():
            return []
        proc = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10)
        voices = []
        for line in proc.stdout.splitlines():
            m = re.match(r"^(.+?)\s{2,}([a-z]{2}_[A-Z]{2})\s", line)
            if not m:
                continue
            name, lang = m.group(1).strip(), m.group(2)
            if "(" in name:  # skip novelty/duplicate variants like "Eddy (English (UK))"
                continue
            voices.append(VoiceInfo(id=f"say:{name}", name=name, language=lang, language_name=lang,
                                    provider=self.name, quality="system"))
        return voices

    def synthesize(self, text: str, voice_id: str, rate: float = 1.0) -> tuple[np.ndarray, int]:
        if not self.available():
            raise ProviderError("macOS `say` is not available on this system")
        name = voice_id.removeprefix("say:")
        words_per_min = int(175 * rate)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "say.aiff"
            proc = subprocess.run(["say", "-v", name, "-r", str(words_per_min), "-o", str(out), text],
                                  capture_output=True, text=True, timeout=120)
            if proc.returncode != 0 or not out.exists():
                raise ProviderError(f"macOS say failed: {proc.stderr.strip()[:200]}")
            return decode_audio(out, SAMPLE_RATE, 1), SAMPLE_RATE
