"""Download, validate and normalise media files into the project folder."""
from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from backend.providers.media.base import MediaCandidate, MediaProvider
from backend.utils.errors import AppError, ProviderError, TransientError
from backend.utils.ffmpeg import extract_frame, probe
from backend.utils.http import USER_AGENT

log = logging.getLogger(__name__)

IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif",
               "image/bmp": ".bmp", "image/tiff": ".tif"}
VIDEO_TYPES = {"video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov", "video/x-m4v": ".m4v"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic"}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".m4v", ".mkv"}
MAX_IMAGE_SIDE = 3840


@dataclass
class StoredMedia:
    local_path: Path
    thumbnail_path: Path
    media_type: str
    mime_type: str
    width: int
    height: int
    duration: float | None
    file_size: int


def _safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text)[:48]


class MediaDownloadService:
    def __init__(self, providers: dict[str, MediaProvider], max_mb: int = 120):
        self.providers = providers
        self.max_bytes = max_mb * 1024 * 1024

    def download(self, candidate: MediaCandidate, media_dir: Path) -> StoredMedia:
        media_dir.mkdir(parents=True, exist_ok=True)
        base = media_dir / f"{_safe(candidate.provider)}_{_safe(candidate.provider_id)}_{candidate.media_type}"
        existing = [p for p in media_dir.glob(base.name + ".*") if not p.name.endswith((".part", ".thumb.jpg"))]
        if existing:
            return self.validate(existing[0], candidate.media_type)
        provider = self.providers.get(candidate.provider)
        if provider is not None:
            made = provider.materialize(candidate, base)
            if made is not None:
                return self.validate(made, candidate.media_type)
        path = self._http_download(candidate.download_url, base, candidate.media_type)
        return self.validate(path, candidate.media_type)

    def _http_download(self, url: str, base: Path, expected: str) -> Path:
        if not url.startswith(("http://", "https://")):
            raise ProviderError(f"Unsupported media URL: {url[:80]}")
        tmp = base.with_suffix(".part")
        try:
            with httpx.Client(timeout=httpx.Timeout(30, read=60), follow_redirects=True,
                              headers={"User-Agent": USER_AGENT}) as client:
                with client.stream("GET", url) as resp:
                    if resp.status_code in (429, 500, 502, 503, 504):
                        raise TransientError(f"Media download temporarily failed (HTTP {resp.status_code})")
                    if resp.status_code >= 400:
                        raise ProviderError(f"Media download failed (HTTP {resp.status_code})")
                    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    length = int(resp.headers.get("content-length") or 0)
                    if length and length > self.max_bytes:
                        raise ProviderError(f"Media file too large ({length // 1_048_576} MB > "
                                            f"{self.max_bytes // 1_048_576} MB limit)")
                    ext = IMAGE_TYPES.get(ctype) or VIDEO_TYPES.get(ctype)
                    if ext is None:
                        url_ext = Path(httpx.URL(url).path).suffix.lower()
                        if ctype in ("application/octet-stream", "binary/octet-stream", "") and \
                                url_ext in (IMAGE_EXT | VIDEO_EXT):
                            ext = url_ext
                        else:
                            raise ProviderError(f"Unexpected content type '{ctype or 'unknown'}' for {expected}")
                    received = 0
                    with open(tmp, "wb") as fh:
                        for chunk in resp.iter_bytes(1 << 16):
                            received += len(chunk)
                            if received > self.max_bytes:
                                raise ProviderError("Media file exceeds the size limit")
                            fh.write(chunk)
        except httpx.TimeoutException as exc:
            tmp.unlink(missing_ok=True)
            raise TransientError("Media download timed out") from exc
        except httpx.HTTPError as exc:
            tmp.unlink(missing_ok=True)
            raise TransientError(f"Media download failed: {exc.__class__.__name__}") from exc
        except AppError:
            tmp.unlink(missing_ok=True)
            raise
        final = base.with_suffix(ext)
        tmp.replace(final)
        return final

    def import_file(self, src: Path, media_dir: Path, name_hint: str) -> StoredMedia:
        """Validate a user upload and store it in the project media folder."""
        ext = src.suffix.lower()
        if ext in IMAGE_EXT:
            media_type = "image"
        elif ext in VIDEO_EXT:
            media_type = "video"
        else:
            raise AppError(f"Unsupported file type '{ext}'. Use JPG, PNG, WebP, MP4, MOV or WebM.")
        if src.stat().st_size > self.max_bytes:
            raise AppError("File is larger than the configured upload limit")
        media_dir.mkdir(parents=True, exist_ok=True)
        dest = media_dir / f"upload_{_safe(name_hint)}{ext}"
        shutil.copyfile(src, dest)
        return self.validate(dest, media_type)

    def validate(self, path: Path, media_type: str) -> StoredMedia:
        """Check the file really is the declared media type; normalise images to RGB JPEG."""
        thumb = path.with_name(path.stem + ".thumb.jpg")
        if media_type == "image":
            try:
                with Image.open(path) as im:
                    im.verify()
                with Image.open(path) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode not in ("RGB", "L"):
                        bg = Image.new("RGB", im.size, (0, 0, 0))
                        rgba = im.convert("RGBA")
                        bg.paste(rgba, mask=rgba.split()[-1])
                        im = bg
                    im = im.convert("RGB")
                    if max(im.size) > MAX_IMAGE_SIDE:
                        im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
                    out = path.with_suffix(".jpg") if path.suffix.lower() not in (".jpg", ".jpeg") else path
                    im.save(out, quality=93)
                    small = im.copy()
                    small.thumbnail((480, 480))
                    small.save(thumb, quality=80)
                    width, height = im.size
            except (UnidentifiedImageError, OSError, SyntaxError) as exc:
                path.unlink(missing_ok=True)
                raise ProviderError(f"Downloaded file is not a valid image ({exc.__class__.__name__})") from exc
            if out != path:
                path.unlink(missing_ok=True)
            return StoredMedia(out, thumb, "image", "image/jpeg", width, height, None, out.stat().st_size)
        info = probe(path)
        if not info.has_video or info.duration < 0.3 or not info.width:
            path.unlink(missing_ok=True)
            raise ProviderError("Downloaded file is not a playable video")
        if not thumb.exists():
            extract_frame(path, thumb, at=min(1.0, info.duration / 2))
        mime = {v: k for k, v in VIDEO_TYPES.items()}.get(path.suffix.lower(), "video/mp4")
        return StoredMedia(path, thumb, "video", mime, info.width, info.height, info.duration, path.stat().st_size)
