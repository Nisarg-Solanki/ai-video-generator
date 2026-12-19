"""Pixabay API (free key from https://pixabay.com/api/docs/). Images and videos.

API terms honoured here: results are cached for 24h, and media is downloaded to local disk
instead of hot-linked. Rate limit is 100 requests / 60s per key.
"""
from __future__ import annotations

from backend.providers.media.base import MediaCandidate, MediaProvider
from backend.utils.http import ResponseCache, request_json

LICENSE = "Pixabay Content License"
LICENSE_URL = "https://pixabay.com/service/license-summary/"


class PixabayProvider(MediaProvider):
    name = "pixabay"
    supports_images = True
    supports_videos = True
    requires_key = True

    def __init__(self, api_key: str, target_short_side: int = 720):
        self.api_key = api_key.strip()
        self.target_short_side = target_short_side
        self.cache = ResponseCache("pixabay")

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def _get(self, url: str, params: dict) -> dict:
        cache_key = {"url": url, **{k: v for k, v in params.items() if k != "key"}}
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        data = request_json("GET", url, params={"key": self.api_key, **params}, provider="Pixabay")
        self.cache.set(cache_key, data)
        return data

    def search(self, query: str, media_type: str, orientation: str, per_page: int = 15) -> list[MediaCandidate]:
        q = query.strip()[:100]
        if media_type == "video":
            return self._search_videos(q, orientation, per_page)
        return self._search_images(q, orientation, per_page)

    def _search_images(self, q: str, orientation: str, per_page: int) -> list[MediaCandidate]:
        params = {"q": q, "image_type": "photo", "safesearch": "true", "per_page": max(3, min(per_page, 200)),
                  "orientation": {"vertical": "vertical", "horizontal": "horizontal"}.get(orientation, "all")}
        data = self._get("https://pixabay.com/api/", params)
        out = []
        for hit in data.get("hits", []):
            url = hit.get("largeImageURL") or hit.get("webformatURL")
            if not url:
                continue
            user = hit.get("user", "")
            out.append(MediaCandidate(
                provider=self.name, provider_id=str(hit.get("id")), media_type="image", download_url=url,
                preview_url=hit.get("webformatURL") or hit.get("previewURL", ""), page_url=hit.get("pageURL", ""),
                tags=[t.strip() for t in hit.get("tags", "").split(",") if t.strip()],
                width=int(hit.get("imageWidth") or 0), height=int(hit.get("imageHeight") or 0),
                author=user, license=LICENSE, license_url=LICENSE_URL,
                attribution=f"Image by {user} on Pixabay ({hit.get('pageURL', '')})", query=q))
        return out

    def _pick_rendition(self, videos: dict) -> dict | None:
        options = [v for v in videos.values() if isinstance(v, dict) and v.get("url") and v.get("width")]
        if not options:
            return None
        options.sort(key=lambda v: v["width"] * v["height"])
        for v in options:
            if min(v["width"], v["height"]) >= self.target_short_side:
                return v
        return options[-1]

    def _search_videos(self, q: str, orientation: str, per_page: int) -> list[MediaCandidate]:
        params = {"q": q, "video_type": "film", "safesearch": "true", "per_page": max(3, min(per_page, 200))}
        data = self._get("https://pixabay.com/api/videos/", params)
        out = []
        for hit in data.get("hits", []):
            rendition = self._pick_rendition(hit.get("videos", {}))
            if not rendition:
                continue
            user = hit.get("user", "")
            thumb = rendition.get("thumbnail") or (hit.get("videos", {}).get("tiny", {}) or {}).get("thumbnail", "")
            out.append(MediaCandidate(
                provider=self.name, provider_id=str(hit.get("id")), media_type="video",
                download_url=rendition["url"], preview_url=thumb, page_url=hit.get("pageURL", ""),
                tags=[t.strip() for t in hit.get("tags", "").split(",") if t.strip()],
                width=int(rendition.get("width") or 0), height=int(rendition.get("height") or 0),
                duration=float(hit.get("duration") or 0), file_size=int(rendition.get("size") or 0),
                author=user, license=LICENSE, license_url=LICENSE_URL,
                attribution=f"Video by {user} on Pixabay ({hit.get('pageURL', '')})", query=q))
        return out
