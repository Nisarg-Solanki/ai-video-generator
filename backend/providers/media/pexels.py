"""Pexels API (free key from https://www.pexels.com/api/). Optional provider for images and videos."""
from __future__ import annotations

from backend.providers.media.base import MediaCandidate, MediaProvider
from backend.utils.http import ResponseCache, request_json

LICENSE = "Pexels License"
LICENSE_URL = "https://www.pexels.com/license/"
ORIENTATION = {"horizontal": "landscape", "vertical": "portrait", "square": "square"}


class PexelsProvider(MediaProvider):
    name = "pexels"
    supports_images = True
    supports_videos = True
    requires_key = True

    def __init__(self, api_key: str, target_short_side: int = 720):
        self.api_key = api_key.strip()
        self.target_short_side = target_short_side
        self.cache = ResponseCache("pexels")

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _get(self, url: str, params: dict) -> dict:
        key = {"url": url, **params}
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        data = request_json("GET", url, params=params, headers={"Authorization": self.api_key}, provider="Pexels")
        self.cache.set(key, data)
        return data

    def search(self, query: str, media_type: str, orientation: str, per_page: int = 15) -> list[MediaCandidate]:
        params = {"query": query.strip()[:100], "per_page": max(1, min(per_page, 80)),
                  "orientation": ORIENTATION.get(orientation, "landscape")}
        if media_type == "video":
            data = self._get("https://api.pexels.com/videos/search", params)
            return [c for c in (self._video(v, query) for v in data.get("videos", [])) if c]
        data = self._get("https://api.pexels.com/v1/search", params)
        out = []
        for p in data.get("photos", []):
            src = p.get("src", {})
            url = src.get("large2x") or src.get("original")
            if not url:
                continue
            name = p.get("photographer", "")
            out.append(MediaCandidate(
                provider=self.name, provider_id=str(p.get("id")), media_type="image", download_url=url,
                preview_url=src.get("medium", ""), page_url=p.get("url", ""), title=p.get("alt", ""),
                tags=[w for w in (p.get("alt") or "").lower().split() if len(w) > 2],
                width=int(p.get("width") or 0), height=int(p.get("height") or 0), author=name,
                license=LICENSE, license_url=LICENSE_URL,
                attribution=f"Photo by {name} on Pexels ({p.get('url', '')})", query=query))
        return out

    def _video(self, v: dict, query: str) -> MediaCandidate | None:
        files = [f for f in v.get("video_files", []) if f.get("link") and f.get("width") and f.get("file_type") == "video/mp4"]
        if not files:
            return None
        files.sort(key=lambda f: f["width"] * f["height"])
        chosen = next((f for f in files if min(f["width"], f["height"]) >= self.target_short_side), files[-1])
        name = (v.get("user") or {}).get("name", "")
        page = v.get("url", "")
        slug_words = [w for w in page.rstrip("/").split("/")[-1].split("-") if w.isalpha() and len(w) > 2]
        return MediaCandidate(
            provider=self.name, provider_id=str(v.get("id")), media_type="video", download_url=chosen["link"],
            preview_url=v.get("image", ""), page_url=page, title=" ".join(slug_words), tags=slug_words,
            width=int(chosen["width"]), height=int(chosen["height"]), duration=float(v.get("duration") or 0),
            author=name, license=LICENSE, license_url=LICENSE_URL,
            attribution=f"Video by {name} on Pexels ({page})", query=query)
