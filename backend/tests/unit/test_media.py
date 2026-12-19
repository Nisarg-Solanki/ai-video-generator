"""Media providers (HTTP mocked with respx), relevance/selection and downloading."""
from __future__ import annotations

import io

import httpx
import pytest
import respx
from PIL import Image

from backend.providers.media.base import MediaCandidate, MediaProvider
from backend.providers.media.mock import MockMediaProvider
from backend.providers.media.openverse import OpenverseProvider
from backend.providers.media.pexels import PexelsProvider
from backend.providers.media.pixabay import PixabayProvider
from backend.services.media.download import MediaDownloadService
from backend.services.media.search import MediaSearchService, relevance
from backend.utils import http as http_utils
from backend.utils.errors import ProviderError, TransientError

PIXABAY_IMAGES = {"total": 2, "hits": [
    {"id": 101, "pageURL": "https://pixabay.com/photos/bee-101/", "tags": "bee, honey, insect",
     "webformatURL": "https://cdn.pixabay.com/w/101.jpg", "largeImageURL": "https://cdn.pixabay.com/l/101.jpg",
     "imageWidth": 4000, "imageHeight": 2600, "user": "alice"},
    {"id": 102, "pageURL": "https://pixabay.com/photos/car-102/", "tags": "car, road", "webformatURL": "w",
     "largeImageURL": "https://cdn.pixabay.com/l/102.jpg", "imageWidth": 1920, "imageHeight": 1080, "user": "bob"},
]}
PIXABAY_VIDEOS = {"total": 1, "hits": [
    {"id": 7, "pageURL": "https://pixabay.com/videos/bees-7/", "tags": "bees, hive, honeycomb", "duration": 14,
     "user": "carol", "videos": {
        "large": {"url": "https://cdn.pixabay.com/v/7_large.mp4", "width": 3840, "height": 2160, "size": 90_000_000, "thumbnail": "t1"},
        "medium": {"url": "https://cdn.pixabay.com/v/7_medium.mp4", "width": 1920, "height": 1080, "size": 20_000_000, "thumbnail": "t2"},
        "small": {"url": "https://cdn.pixabay.com/v/7_small.mp4", "width": 1280, "height": 720, "size": 9_000_000, "thumbnail": "t3"},
        "tiny": {"url": "", "width": 0, "height": 0, "size": 0}}},
]}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(http_utils.time, "sleep", lambda s: None)


@respx.mock
def test_pixabay_parses_images_and_caches(env):
    route = respx.get("https://pixabay.com/api/").mock(return_value=httpx.Response(200, json=PIXABAY_IMAGES))
    p = PixabayProvider("KEY")
    results = p.search("honey bee", "image", "horizontal")
    assert [c.provider_id for c in results] == ["101", "102"]
    c = results[0]
    assert c.tags == ["bee", "honey", "insect"] and c.license == "Pixabay Content License"
    assert "alice" in c.attribution and c.download_url.endswith("101.jpg")
    assert route.calls[0].request.url.params["key"] == "KEY"
    p.search("honey bee", "image", "horizontal")
    assert route.call_count == 1  # second identical search served from the 24h cache


@respx.mock
def test_pixabay_video_picks_smallest_rendition_covering_720p(env):
    respx.get("https://pixabay.com/api/videos/").mock(return_value=httpx.Response(200, json=PIXABAY_VIDEOS))
    (c,) = PixabayProvider("KEY", target_short_side=720).search("bees", "video", "horizontal")
    assert c.media_type == "video" and c.width == 1280 and c.download_url.endswith("7_small.mp4")
    assert c.duration == 14


@respx.mock
def test_pixabay_bad_key_and_rate_limit(env):
    respx.get("https://pixabay.com/api/").mock(side_effect=[httpx.Response(401, text="bad key")])
    with pytest.raises(ProviderError, match="API key"):
        PixabayProvider("BAD").search("x", "image", "horizontal")
    respx.get("https://pixabay.com/api/").mock(return_value=httpx.Response(429, text="slow down"))
    with pytest.raises(TransientError):
        PixabayProvider("KEY").search("y", "image", "horizontal")


@respx.mock
def test_pexels_and_openverse_parsing(env):
    respx.get("https://api.pexels.com/v1/search").mock(return_value=httpx.Response(200, json={"photos": [
        {"id": 5, "width": 3000, "height": 2000, "url": "https://www.pexels.com/photo/bee-5/", "photographer": "Dee",
         "alt": "Honey bee on a flower", "src": {"large2x": "https://images.pexels.com/5.jpg", "medium": "m"}}]}))
    (p,) = PexelsProvider("K").search("bee", "image", "horizontal")
    assert p.provider == "pexels" and "honey" in p.tags and "Dee" in p.attribution
    respx.get("https://api.openverse.org/v1/images/").mock(return_value=httpx.Response(200, json={"results": [
        {"id": "abc", "title": "Bee", "url": "https://live.staticflickr.com/1.jpg", "thumbnail": "t",
         "foreign_landing_url": "https://flickr.com/1", "creator": "Eve", "license": "by", "license_version": "2.0",
         "license_url": "https://creativecommons.org/licenses/by/2.0/", "attribution": '"Bee" by Eve is licensed under CC BY 2.0.',
         "width": 2000, "height": 1300, "tags": [{"name": "bee"}, {"name": "macro"}]},
        {"id": "tiny", "url": "https://x/2.jpg", "width": 200, "height": 100, "license": "cc0", "tags": []}]}))
    results = OpenverseProvider().search("bee", "image", "horizontal")
    assert [r.provider_id for r in results] == ["abc"]  # too-small image filtered out
    assert results[0].license == "CC BY 2.0" and "Eve" in results[0].attribution
    assert OpenverseProvider().search("bee", "video", "horizontal") == []


def test_relevance_scoring():
    good = MediaCandidate("p", "1", "image", "u", tags=["honey", "bees", "hive"], width=1920, height=1080)
    bad = MediaCandidate("p", "2", "image", "u", tags=["car", "road"], width=1920, height=1080)
    assert relevance(good, ["honey bee", "hive"], "honey bee", "horizontal") >= 0.6
    assert relevance(bad, ["honey bee", "hive"], "honey bee", "horizontal") == 0.0


class FixedProvider(MediaProvider):
    name = "fixed"
    supports_videos = True

    def __init__(self, candidates):
        self.candidates = candidates
        self.calls = 0

    def search(self, query, media_type, orientation, per_page=15):
        self.calls += 1
        return [c for c in self.candidates if c.media_type == media_type]


def test_find_for_scene_rejects_irrelevant_and_dedupes():
    irrelevant = FixedProvider([MediaCandidate("fixed", "1", "video", "u", tags=["car"])])
    res = MediaSearchService([irrelevant]).find_for_scene(["honey bee"], "video", "horizontal", set())
    assert res.candidate is None and res.notes  # never silently picks unrelated footage

    a = MediaCandidate("fixed", "a", "video", "u", tags=["honey", "bee"])
    b = MediaCandidate("fixed", "b", "image", "u", tags=["honey", "bee"])
    svc = MediaSearchService([FixedProvider([a, b])])
    assert svc.find_for_scene(["honey bee"], "video", "horizontal", set()).candidate.provider_id == "a"
    # 'a' already used by another scene -> falls back to an image instead of duplicating
    assert svc.find_for_scene(["honey bee"], "video", "horizontal", {("fixed", "a")}).candidate.provider_id == "b"


def _jpeg_bytes(size=(1600, 900), color=(10, 200, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


@respx.mock
def test_download_validates_and_normalises_images(env, tmp_path):
    respx.get("https://cdn.example.com/a.webp").mock(
        return_value=httpx.Response(200, content=_png_rgba(), headers={"content-type": "image/png"}))
    svc = MediaDownloadService({}, max_mb=5)
    c = MediaCandidate("pixabay", "55", "image", "https://cdn.example.com/a.webp")
    stored = svc.download(c, tmp_path / "media")
    assert stored.local_path.suffix == ".jpg" and stored.thumbnail_path.exists()
    assert (stored.width, stored.height) == (800, 600)
    with Image.open(stored.local_path) as im:
        assert im.mode == "RGB"
    # second download of the same asset is served from disk
    assert svc.download(c, tmp_path / "media").local_path == stored.local_path


def _png_rgba() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (800, 600), (255, 0, 0, 128)).save(buf, "PNG")
    return buf.getvalue()


@respx.mock
def test_download_rejects_wrong_type_corrupt_and_oversize(env, tmp_path):
    svc = MediaDownloadService({}, max_mb=1)
    respx.get("https://x/page.html").mock(return_value=httpx.Response(200, text="<html>", headers={"content-type": "text/html"}))
    with pytest.raises(ProviderError, match="content type"):
        svc.download(MediaCandidate("pixabay", "1", "image", "https://x/page.html"), tmp_path)
    respx.get("https://x/bad.jpg").mock(return_value=httpx.Response(200, content=b"not an image", headers={"content-type": "image/jpeg"}))
    with pytest.raises(ProviderError, match="not a valid image"):
        svc.download(MediaCandidate("pixabay", "2", "image", "https://x/bad.jpg"), tmp_path)
    respx.get("https://x/big.mp4").mock(return_value=httpx.Response(200, content=b"0" * 10, headers={
        "content-type": "video/mp4", "content-length": str(5 * 1024 * 1024)}))
    with pytest.raises(ProviderError, match="too large"):
        svc.download(MediaCandidate("pixabay", "3", "video", "https://x/big.mp4"), tmp_path)
    assert not list(tmp_path.glob("*.part"))


def test_download_video_from_local_provider(env, tmp_path):
    mock = MockMediaProvider(video_duration=2.0)
    (c, *_) = mock.search("ocean waves", "video", "vertical")
    stored = MediaDownloadService({"mock": mock}).download(c, tmp_path)
    assert stored.media_type == "video" and stored.duration == pytest.approx(2.0, abs=0.1)
    assert (stored.width, stored.height) == (720, 1280) and stored.thumbnail_path.exists()


@respx.mock
def test_exhausted_quota_fails_fast_and_is_remembered(env):
    route = respx.get("https://api.openverse.org/v1/images/").mock(return_value=httpx.Response(
        429, headers={"Retry-After": "82732", "x-ratelimit-limit-anon_search": "10/day",
                      "x-ratelimit-available-anon_search": "0", "x-ratelimit-available-anon_burst": "98"}))
    with pytest.raises(TransientError, match=r"usage limit reached \(10/day\); it resets in about 23 h"):
        OpenverseProvider().search("cats", "image", "vertical")
    assert route.call_count == 1  # no waiting and retrying against a daily quota
    with pytest.raises(TransientError, match="usage limit"):
        OpenverseProvider().search("dogs", "image", "vertical")
    assert route.call_count == 1  # remembered: the API is not called again until the reset time
    http_utils._quota_file("Openverse").unlink()
    respx.get("https://api.openverse.org/v1/images/").mock(return_value=httpx.Response(200, json={"results": []}))
    assert OpenverseProvider().search("dogs", "image", "vertical") == []
