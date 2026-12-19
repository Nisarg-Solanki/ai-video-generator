"""Stock media provider interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from backend.providers.llm.base import ProviderHealth


@dataclass
class MediaCandidate:
    provider: str
    provider_id: str
    media_type: str  # image | video
    download_url: str
    preview_url: str = ""
    page_url: str = ""
    title: str = ""
    tags: list[str] = field(default_factory=list)
    width: int = 0
    height: int = 0
    duration: float | None = None
    file_size: int = 0
    author: str = ""
    license: str = ""
    license_url: str = ""
    attribution: str = ""
    query: str = ""
    score: float = 0.0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MediaCandidate":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


class MediaProvider(ABC):
    name: str = "base"
    supports_images: bool = True
    supports_videos: bool = False
    requires_key: bool = False

    @abstractmethod
    def search(self, query: str, media_type: str, orientation: str, per_page: int = 15) -> list[MediaCandidate]:
        """orientation: horizontal | vertical | square"""

    def is_configured(self) -> bool:
        return True

    def materialize(self, candidate: MediaCandidate, dest: Path) -> Path | None:
        """Providers that create media locally (mock/generated) override this; others return None
        and the download service fetches ``candidate.download_url`` over HTTP."""
        return None

    def health(self) -> ProviderHealth:
        if not self.is_configured():
            return ProviderHealth(False, "API key not configured")
        try:
            self.search("nature", "image", "horizontal", per_page=3)
            return ProviderHealth(True, "Search OK")
        except Exception as exc:  # noqa: BLE001
            return ProviderHealth(False, getattr(exc, "message", str(exc)))
