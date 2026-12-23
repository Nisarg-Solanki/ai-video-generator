"""Image generation provider interface (characters and places for Animated mode).

Services depend only on this class. A premium API (or a different local model) can be added
later by subclassing it and registering it in providers/registry.py.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from backend.providers.llm.base import ProviderHealth


@dataclass
class ImageRequest:
    key: str            # caller's id for the result (an asset id)
    prompt: str
    negative: str
    width: int
    height: int
    seed: int
    out_path: Path


@dataclass
class ImageResult:
    key: str
    path: Path | None
    error: str | None = None
    seconds: float = 0.0
    meta: dict = field(default_factory=dict)


# progress(done, total, message)
ImageProgress = Callable[[int, int, str], None]


class ImageGenProvider(ABC):
    name: str = "base"
    model_label: str = ""   # shown in credits, e.g. "SDXL-Lightning 4-step"
    license: str = ""

    @abstractmethod
    def generate(self, requests: list[ImageRequest], progress: ImageProgress | None = None,
                 check: Callable[[], None] | None = None) -> list[ImageResult]:
        """Generate every request. A failed image is reported in its result, not raised, so one bad
        prompt never loses the others. Raise only when nothing can run at all."""

    @abstractmethod
    def health(self) -> ProviderHealth:
        ...

    def available(self) -> bool:
        return self.health().ok
