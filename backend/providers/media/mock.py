"""Offline media provider for tests: produces solid-colour images and clips locally.

Each search returns candidates with a distinct colour so end-to-end tests can verify that
scenes appear in the right order by sampling frames from the rendered video.
"""
from __future__ import annotations

from itertools import count
from pathlib import Path

from PIL import Image

from backend.providers.llm.base import ProviderHealth
from backend.providers.media.base import MediaCandidate, MediaProvider
from backend.utils.ffmpeg import run_ffmpeg

PALETTE = [
    (220, 40, 40), (40, 160, 60), (40, 80, 220), (230, 200, 30), (160, 40, 200), (30, 190, 200),
    (240, 120, 20), (120, 120, 120), (250, 120, 180), (90, 60, 20), (0, 120, 110), (180, 220, 90),
    (60, 20, 120), (200, 200, 230), (150, 0, 50), (20, 50, 70),
]


class MockMediaProvider(MediaProvider):
    name = "mock"
    supports_images = True
    supports_videos = True

    def __init__(self, video_duration: float = 4.0) -> None:
        self._ids = count(1)
        self.video_duration = video_duration
        self.searches: list[tuple[str, str]] = []

    def search(self, query: str, media_type: str, orientation: str, per_page: int = 15) -> list[MediaCandidate]:
        self.searches.append((query, media_type))
        out = []
        for _ in range(3):
            n = next(self._ids)
            color = PALETTE[(n - 1) % len(PALETTE)]
            w, h = (720, 1280) if orientation == "vertical" else (1280, 720)
            out.append(MediaCandidate(
                provider=self.name, provider_id=f"mock-{n}", media_type=media_type,
                download_url=f"mock://{n}", title=query, tags=query.lower().split() + ["landscape"],
                width=w, height=h, duration=self.video_duration if media_type == "video" else None,
                author="Test Generator", license="Test media", attribution="Generated test media", query=query,
                extra={"color": list(color)}))
        return out

    def materialize(self, candidate: MediaCandidate, dest: Path) -> Path:
        color = tuple(candidate.extra.get("color", (128, 128, 128)))
        w, h = candidate.width or 1280, candidate.height or 720
        if candidate.media_type == "image":
            path = dest.with_suffix(".jpg")
            Image.new("RGB", (w, h), color).save(path, quality=95)
            return path
        path = dest.with_suffix(".mp4")
        hexcolor = "0x%02X%02X%02X" % color
        run_ffmpeg(["-f", "lavfi", "-i", f"color=c={hexcolor}:s={w}x{h}:d={self.video_duration}:r=25",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)])
        return path

    def health(self) -> ProviderHealth:
        return ProviderHealth(True, "Mock media (tests only)")
