"""Subtitle timing providers: turn narration text + audio into word timings."""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.providers.llm.base import ProviderHealth


@dataclass
class WordTiming:
    text: str
    start: float
    end: float

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "start": round(self.start, 3), "end": round(self.end, 3)}


class SubtitleProvider(ABC):
    name: str = "base"

    @abstractmethod
    def align(self, segments: list[dict[str, Any]], audio_path: Path | None, language: str = "en") -> list[WordTiming]:
        """``segments``: [{text, start, end}] phrase timings measured during voice synthesis."""

    def health(self) -> ProviderHealth:
        return ProviderHealth(True, "Ready")


def _weight(word: str) -> float:
    w = len(re.sub(r"[^\w]", "", word)) + 1.5
    if word.endswith((",", ";", ":")):
        w += 2.0
    elif word.endswith((".", "!", "?")):
        w += 3.0
    return w


class ScriptSubtitleProvider(SubtitleProvider):
    """Exact phrase timing (each sentence is synthesised separately) and proportional word timing
    inside each phrase. No model required and accurate enough for phrase-level captions."""

    name = "script"

    def align(self, segments: list[dict[str, Any]], audio_path: Path | None, language: str = "en") -> list[WordTiming]:
        out: list[WordTiming] = []
        for seg in segments:
            tokens = seg["text"].split()
            if not tokens:
                continue
            start, end = float(seg["start"]), float(seg["end"])
            total = sum(_weight(t) for t in tokens)
            t = start
            for tok in tokens:
                dur = (end - start) * _weight(tok) / total
                out.append(WordTiming(tok, t, t + dur))
                t += dur
        return out
