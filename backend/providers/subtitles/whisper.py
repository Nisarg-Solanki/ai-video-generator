"""Optional faster-whisper (CTranslate2, CPU INT8) word-level alignment.

Install with: .venv/bin/pip install -r backend/requirements-optional.txt
Whisper's timings are mapped back onto the script words, so captions always show the exact
script text even if the transcription has small recognition errors. Falls back to script
timing for any phrase it cannot match.
"""
from __future__ import annotations

import difflib
import re
import threading
from pathlib import Path
from typing import Any

from backend.providers.llm.base import ProviderHealth
from backend.providers.subtitles.base import ScriptSubtitleProvider, SubtitleProvider, WordTiming
from backend.utils.errors import ProviderError


def _norm(w: str) -> str:
    return re.sub(r"[^\w]", "", w.lower())


class FasterWhisperSubtitleProvider(SubtitleProvider):
    name = "faster_whisper"
    _model = None
    _model_name = ""
    _lock = threading.Lock()

    def __init__(self, model_size: str = "base", download_root: Path | None = None):
        self.model_size = model_size
        self.download_root = download_root
        self.fallback = ScriptSubtitleProvider()

    @staticmethod
    def installed() -> bool:
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False

    def _get_model(self):
        if not self.installed():
            raise ProviderError("faster-whisper is not installed. Run: .venv/bin/pip install faster-whisper")
        from faster_whisper import WhisperModel

        with self._lock:
            if FasterWhisperSubtitleProvider._model is None or FasterWhisperSubtitleProvider._model_name != self.model_size:
                FasterWhisperSubtitleProvider._model = WhisperModel(
                    self.model_size, device="cpu", compute_type="int8",
                    download_root=str(self.download_root) if self.download_root else None)
                FasterWhisperSubtitleProvider._model_name = self.model_size
            return FasterWhisperSubtitleProvider._model

    def align(self, segments: list[dict[str, Any]], audio_path: Path | None, language: str = "en") -> list[WordTiming]:
        script_words = self.fallback.align(segments, None)
        if audio_path is None or not script_words:
            return script_words
        model = self._get_model()
        result, _ = model.transcribe(str(audio_path), language=language.split("_")[0], word_timestamps=True,
                                     vad_filter=False, beam_size=1)
        heard = [w for seg in result for w in (seg.words or [])]
        if not heard:
            return script_words
        a = [_norm(w.text) for w in script_words]
        b = [_norm(w.word) for w in heard]
        matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
        aligned = list(script_words)
        for block in matcher.get_matching_blocks():
            for k in range(block.size):
                src, hw = aligned[block.a + k], heard[block.b + k]
                aligned[block.a + k] = WordTiming(src.text, float(hw.start), float(hw.end))
        # keep timings monotonic where unmatched words sit between matched ones
        for i in range(1, len(aligned)):
            if aligned[i].start < aligned[i - 1].end - 0.01:
                prev = aligned[i - 1]
                aligned[i] = WordTiming(aligned[i].text, prev.end, max(prev.end + 0.05, aligned[i].end))
        return aligned

    def health(self) -> ProviderHealth:
        if not self.installed():
            return ProviderHealth(False, "faster-whisper not installed (optional)")
        return ProviderHealth(True, f"faster-whisper ({self.model_size}, int8 CPU)")
