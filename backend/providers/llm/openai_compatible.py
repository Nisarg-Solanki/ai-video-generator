"""Any OpenAI-compatible chat endpoint (LM Studio, llama.cpp server, vLLM, or a premium API later).

Disabled unless configured. Nothing in the app requires it.
"""
from __future__ import annotations

import json
from typing import Any

from backend.providers.llm.base import LLMProvider, ProviderHealth, parse_json_loose
from backend.utils.errors import ProviderError
from backend.utils.http import request_json


class OpenAICompatibleProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(self, base_url: str, model: str, api_key: str = "", timeout: float = 300):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any], *,
                      temperature: float = 0.7, max_tokens: int = 2048) -> dict[str, Any]:
        if not self.base_url or not self.model:
            raise ProviderError("OpenAI-compatible provider is not configured (base URL and model required)")
        schema_hint = json.dumps(schema)
        body = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": f"{system}\nRespond with JSON matching this schema: {schema_hint}"},
                {"role": "user", "content": prompt},
            ],
        }
        data = request_json("POST", f"{self.base_url}/chat/completions", json_body=body,
                            headers=self._headers(), timeout=self.timeout, provider="LLM API")
        try:
            content = data["choices"][0]["message"]["content"]
            return parse_json_loose(content)
        except (KeyError, IndexError, json.JSONDecodeError) as exc:
            raise ProviderError("LLM API returned an unexpected response") from exc

    def health(self) -> ProviderHealth:
        if not self.base_url or not self.model:
            return ProviderHealth(False, "Not configured")
        try:
            request_json("GET", f"{self.base_url}/models", headers=self._headers(), timeout=10, retries=1,
                         provider="LLM API")
            return ProviderHealth(True, f"Reachable ({self.model})")
        except Exception as exc:  # noqa: BLE001
            return ProviderHealth(False, str(exc))
