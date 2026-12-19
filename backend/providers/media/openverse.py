"""Openverse (https://openverse.org) — openly licensed images, no API key required.

Used as the keyless fallback when Pixabay/Pexels are not configured. Only licenses that allow
commercial use and modification are requested (CC0, PDM, CC BY, CC BY-SA), because the renderer
crops and animates the images. Anonymous access is rate limited; results are cached for 24h.
"""
from __future__ import annotations

from backend.providers.media.base import MediaCandidate, MediaProvider
from backend.utils.http import ResponseCache, request_json

ASPECT = {"horizontal": "wide", "vertical": "tall", "square": "square"}


class OpenverseProvider(MediaProvider):
    name = "openverse"
    supports_images = True
    supports_videos = False
    requires_key = False

    def __init__(self) -> None:
        self.cache = ResponseCache("openverse")

    def search(self, query: str, media_type: str, orientation: str, per_page: int = 15) -> list[MediaCandidate]:
        if media_type != "image":
            return []
        params = {"q": query.strip()[:200], "page_size": max(1, min(per_page, 20)),
                  "license_type": "commercial,modification", "mature": "false",
                  "aspect_ratio": ASPECT.get(orientation, "wide")}
        data = self.cache.get(params)
        if data is None:
            data = request_json("GET", "https://api.openverse.org/v1/images/", params=params,
                                provider="Openverse", retries=2)
            self.cache.set(params, data)
        out = []
        for r in data.get("results", []):
            url = r.get("url")
            if not url:
                continue
            width, height = int(r.get("width") or 0), int(r.get("height") or 0)
            if width and height and max(width, height) < 640:
                continue  # too small to look good at 720p
            lic = f"CC {r.get('license', '').upper()} {r.get('license_version') or ''}".strip()
            if r.get("license") in ("cc0", "pdm"):
                lic = r["license"].upper()
            out.append(MediaCandidate(
                provider=self.name, provider_id=str(r.get("id")), media_type="image", download_url=url,
                preview_url=r.get("thumbnail") or url, page_url=r.get("foreign_landing_url", ""),
                title=r.get("title") or "", tags=[t.get("name", "") for t in r.get("tags") or [] if t.get("name")],
                width=width, height=height, author=r.get("creator") or "", license=lic,
                license_url=r.get("license_url") or "", attribution=r.get("attribution") or "", query=query,
                extra={"source": r.get("source")}))
        return out
