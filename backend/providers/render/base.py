"""Render provider interface. FFmpeg is the default; a Remotion provider could implement the same API."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from backend.providers.llm.base import ProviderHealth


@dataclass
class OverlaySpec:
    png: Path
    start: float
    end: float
    fade: float = 0.35


@dataclass
class ClipSpec:
    """One visual segment (scene, intro or outro) rendered to an intermediate MP4 without audio."""
    out_path: Path
    width: int
    height: int
    fps: int
    duration: float
    media_path: Path
    media_type: str  # image | video
    motion: str = "zoom_in"
    motion_strength: float = 0.12
    grade: str = ""
    overlays: list[OverlaySpec] = field(default_factory=list)
    caption_track: Path | None = None
    source_duration: float | None = None


@dataclass
class AssemblyItem:
    clip: Path
    duration: float
    transition_in: str = "cut"  # transition from the previous item into this one
    transition_duration: float = 0.0


@dataclass
class AssemblySpec:
    items: list[AssemblyItem]
    audio_path: Path
    out_path: Path
    width: int
    height: int
    fps: int
    total_duration: float
    srt_path: Path | None = None
    subtitle_language: str = "eng"
    encoder: str = "libx264"
    preset: str = "veryfast"
    crf: int = 21
    audio_bitrate: str = "160k"
    title: str = ""


class RenderProvider(ABC):
    name = "base"

    @abstractmethod
    def render_clip(self, spec: ClipSpec) -> Path:
        ...

    @abstractmethod
    def assemble(self, spec: AssemblySpec, on_progress: Callable[[float], None] | None = None) -> Path:
        ...

    @abstractmethod
    def health(self) -> ProviderHealth:
        ...
