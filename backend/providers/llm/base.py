"""LLM provider interface. Services only depend on this; add premium providers by subclassing."""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class ProviderHealth:
    ok: bool
    message: str
    details: dict[str, Any] | None = None


class LLMProvider(ABC):
    name: str = "base"

    @abstractmethod
    def generate_json(self, system: str, prompt: str, schema: dict[str, Any], *,
                      temperature: float = 0.7, max_tokens: int = 2048) -> dict[str, Any]:
        """Return a JSON object that should conform to ``schema`` (callers still validate it)."""

    @abstractmethod
    def health(self) -> ProviderHealth:
        ...

    def release(self) -> None:
        """Free the model's memory if the provider holds it locally (called before image generation)."""


def parse_json_loose(text: str) -> dict[str, Any]:
    """Parse JSON from model output, tolerating code fences and leading/trailing prose."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        val = json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start == -1 or end <= start:
            raise
        val = json.loads(t[start:end + 1])
    if not isinstance(val, dict):
        raise json.JSONDecodeError("Expected a JSON object", t, 0)
    return val
