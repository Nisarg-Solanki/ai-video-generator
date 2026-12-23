"""Ollama provider (local, CPU/Apple-silicon inference). Uses structured outputs (JSON schema)."""
from __future__ import annotations

import json
from typing import Any

import httpx

from backend.providers.llm.base import LLMProvider, ProviderHealth, parse_json_loose
from backend.utils.errors import ProviderError, TransientError


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float = 300, num_ctx: int = 4096):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.num_ctx = num_ctx

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any], *,
                      temperature: float = 0.7, max_tokens: int = 2048) -> dict[str, Any]:
        body = {
            "model": self.model,
            "stream": False,
            "format": schema,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "options": {"temperature": temperature, "num_ctx": self.num_ctx, "num_predict": max_tokens},
            "keep_alive": "10m",
        }
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=body)
        except httpx.ConnectError as exc:
            raise TransientError(
                f"Cannot reach Ollama at {self.base_url}. Start it with `ollama serve` (start.sh does this).") from exc
        except httpx.TimeoutException as exc:
            raise TransientError(f"Ollama timed out after {self.timeout:.0f}s") from exc
        if resp.status_code == 404:
            raise ProviderError(f"Ollama model '{self.model}' is not installed. Run: ollama pull {self.model}")
        if resp.status_code >= 500:
            raise TransientError(f"Ollama error HTTP {resp.status_code}: {resp.text[:200]}")
        if resp.status_code >= 400:
            raise ProviderError(f"Ollama error HTTP {resp.status_code}: {resp.text[:200]}")
        content = resp.json().get("message", {}).get("content", "")
        try:
            return parse_json_loose(content)
        except json.JSONDecodeError as exc:
            raise ProviderError("The language model returned invalid JSON", detail=content[:500]) from exc

    def list_models(self) -> list[str]:
        with httpx.Client(timeout=5) as client:
            resp = client.get(f"{self.base_url}/api/tags")
        resp.raise_for_status()
        return [m.get("name", "") for m in resp.json().get("models", [])]

    def release(self) -> None:
        """Ask Ollama to unload the model now (it would otherwise stay in memory for 10 minutes)."""
        try:
            with httpx.Client(timeout=10) as client:
                client.post(f"{self.base_url}/api/generate", json={"model": self.model, "keep_alive": 0})
        except httpx.HTTPError:
            pass  # not running: nothing to free

    def health(self) -> ProviderHealth:
        try:
            models = self.list_models()
        except Exception as exc:  # noqa: BLE001 — report any failure as unhealthy
            return ProviderHealth(False, f"Ollama not reachable at {self.base_url} ({exc.__class__.__name__})")
        wanted = self.model if ":" in self.model else f"{self.model}:latest"
        if wanted not in models and self.model not in models:
            return ProviderHealth(False, f"Model '{self.model}' not pulled. Run: ollama pull {self.model}",
                                  {"models": models})
        return ProviderHealth(True, f"Ollama ready with {self.model}", {"models": models})
