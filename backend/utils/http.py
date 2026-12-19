"""HTTP helper with retries for flaky free-tier APIs, plus a small on-disk response cache."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from backend.config import get_settings
from backend.utils.errors import ProviderError, TransientError
from backend.utils.text import stable_hash

USER_AGENT = "ai-video-generator/1.0 (local application)"
# a Retry-After longer than this means a usage quota is exhausted, not a momentary hiccup: fail fast, don't wait
QUOTA_WAIT_SECONDS = 60
RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


def request_json(method: str, url: str, *, params: dict | None = None, headers: dict | None = None,
                 json_body: Any = None, timeout: float = 30, retries: int = 3, provider: str = "") -> Any:
    hdrs = {"User-Agent": USER_AGENT, **(headers or {})}
    name = provider or "API"
    blocked = quota_blocked(name)
    if blocked:
        raise TransientError(blocked)
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                resp = client.request(method, url, params=params, headers=hdrs, json=json_body)
            if resp.status_code in RETRY_STATUS:
                retry_after = _retry_after(resp)
                if retry_after is not None and retry_after > QUOTA_WAIT_SECONDS:
                    raise TransientError(_block_for_quota(name, resp, retry_after))
                wait = retry_after or (1.5 * (2 ** attempt))
                last_exc = TransientError(f"{provider or 'API'} temporarily unavailable (HTTP {resp.status_code})")
                if attempt < retries - 1:
                    time.sleep(min(wait, 20))
                    continue
                raise last_exc
            if resp.status_code in (401, 403):
                raise ProviderError(f"{provider or 'API'} rejected the request (HTTP {resp.status_code}). "
                                    "Check the API key in Settings.")
            if resp.status_code >= 400:
                raise ProviderError(f"{provider or 'API'} error HTTP {resp.status_code}: {resp.text[:200]}")
            return resp.json()
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
            last_exc = TransientError(f"{provider or 'API'} network error: {exc.__class__.__name__}")
            if attempt < retries - 1:
                time.sleep(1.5 * (2 ** attempt))
                continue
            raise last_exc from exc
        except ValueError as exc:  # invalid JSON
            raise ProviderError(f"{provider or 'API'} returned invalid JSON") from exc
    raise last_exc or TransientError("request failed")


def _quota_file(provider: str) -> Path:
    return get_settings().cache_dir / "quota" / f"{''.join(c for c in provider.lower() if c.isalnum())}.json"


def quota_blocked(provider: str) -> str | None:
    """Message if the provider's usage limit was hit and has not reset yet (shared by API and worker)."""
    path = _quota_file(provider)
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if time.time() >= float(info.get("until", 0)):
        path.unlink(missing_ok=True)
        return None
    return _quota_message(provider, info.get("limit", ""), float(info["until"]) - time.time())


def _quota_message(provider: str, limit: str, seconds: float) -> str:
    hours = seconds / 3600
    when = f"about {hours:.0f} h" if hours >= 1.5 else f"about {max(1, round(seconds / 60))} min"
    return (f"{provider} usage limit reached{f' ({limit})' if limit else ''}; it resets in {when}. "
            "Use another source meanwhile, e.g. a free Pixabay API key in Settings.")


def _block_for_quota(provider: str, resp: httpx.Response, seconds: float) -> str:
    # name the exhausted limit if the API says which one (e.g. Openverse: x-ratelimit-available-anon_search: 0)
    limit = ""
    for key, value in resp.headers.items():
        k = key.lower()
        if k.startswith("x-ratelimit-available-") and value.strip() == "0":
            limit = resp.headers.get(k.replace("available", "limit"), "")
            break
    path = _quota_file(provider)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"until": time.time() + seconds, "limit": limit}))
    return _quota_message(provider, limit, seconds)


def _retry_after(resp: httpx.Response) -> float | None:
    val = resp.headers.get("Retry-After")
    try:
        return float(val) if val else None
    except ValueError:
        return None


class ResponseCache:
    """File cache for search responses. Pixabay's API terms require caching results for 24h."""

    def __init__(self, namespace: str, ttl_seconds: int = 24 * 3600):
        self.dir: Path = get_settings().cache_dir / namespace
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ttl = ttl_seconds

    def _path(self, key_data: Any) -> Path:
        return self.dir / f"{stable_hash(key_data)}.json"

    def get(self, key_data: Any) -> Any | None:
        p = self._path(key_data)
        if p.exists() and time.time() - p.stat().st_mtime < self.ttl:
            try:
                return json.loads(p.read_text())
            except (OSError, ValueError):
                return None
        return None

    def set(self, key_data: Any, value: Any) -> None:
        p = self._path(key_data)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(value))
        tmp.replace(p)
