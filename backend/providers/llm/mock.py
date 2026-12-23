"""Deterministic offline LLM used by the automated tests. Never used unless selected explicitly."""
from __future__ import annotations

import re
from typing import Any

from backend.providers.llm.base import LLMProvider, ProviderHealth

_FACTS = [
    "It begins with a simple observation that most people overlook every single day.",
    "Scientists have studied this closely, and the results reveal a surprising pattern.",
    "The process depends on careful timing, steady energy, and many small steps working together.",
    "Over time these small steps add up, shaping the landscape and the lives around it.",
    "Nature has refined this system across millions of years of patient experimentation.",
    "People have learned to use these lessons in farming, medicine, and modern engineering.",
    "Each stage builds on the one before it, creating a chain that is remarkably reliable.",
    "When one part changes, the whole system adapts in ways that are easy to measure.",
    "Researchers continue to find new details that change how we understand the topic.",
    "Communities around the world depend on it more than they usually realize.",
    "Even the smallest participants play a role that the larger system cannot replace.",
    "Understanding it helps us make better choices about the future we share.",
]


class MockLLMProvider(LLMProvider):
    name = "mock"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any], *,
                      temperature: float = 0.7, max_tokens: int = 2048) -> dict[str, Any]:
        title = schema.get("title", "")
        self.calls.append({"schema": title, "prompt": prompt})
        topic = _extract(prompt, r"TOPIC:\s*(.+)") or "the topic"
        if title == "VideoScript":
            n_sections = int(_extract(prompt, r"SECTIONS:\s*(\d+)") or 4)
            per_section = int(_extract(prompt, r"WORDS_PER_SECTION:\s*(\d+)") or 30)
            sections = []
            for i in range(n_sections):
                body = _sentences(per_section, offset=i)
                sections.append({"heading": f"Part {i + 1}", "narration": body})
            return {
                "title": f"The Story of {topic.title()}",
                "hook": f"Have you ever wondered how {topic} really works? The answer is more surprising than you think.",
                "sections": sections,
                "conclusion": f"So the next time you think about {topic}, remember the hidden steps behind it.",
                "call_to_action": "Follow for more short explainers.",
            }
        if title == "ExpandedNarration":
            return {"narration": _sentences(int(_extract(prompt, r"WORDS:\s*(\d+)") or 30), offset=2)}
        if title == "ScenePlan":
            count = int(_extract(prompt, r"SCENE_COUNT:\s*(\d+)") or 1)
            return {"scenes": [self._scene(i + 1, topic) for i in range(count)]}
        if title == "SceneRegeneration":
            return {
                "narration": f"Here is a fresh look at {topic}. {_FACTS[3]}",
                **{k: v for k, v in self._scene(1, topic).items() if k != "scene_number"},
            }
        if title == "AnimationCast":
            return {"characters": [{"name": "Pip the Guide", "look": "a small round orange robot with big blue eyes"}],
                    "places": [{"name": "Sunny Meadow", "look": "a green meadow with hills under a blue sky"},
                               {"name": "Old Library", "look": "a cosy wooden library with tall shelves and lamps"}]}
        if title == "SceneDirections":
            items = schema["properties"]["scenes"]["items"]["properties"]
            n = schema["properties"]["scenes"]["minItems"]
            places = items["place"]["enum"]
            chars = items.get("characters", {}).get("items", {}).get("properties", {}).get("id", {}).get("enum", [])
            cams = ["push_in", "pan_left", "dolly_parallax", "pull_out"]
            return {"scenes": [{
                "characters": [{"id": chars[0], "action": ["talk", "leap", "walk_across", "bow"][i % 4]}] if chars else [],
                "place": places[i % len(places)], "time": ["day", "dusk", "night", "dawn"][i % 4],
                "mood": ["calm", "joyful", "mysterious", "epic"][i % 4], "effects": [["dust"], ["petals"], ["stars", "fog"], []][i % 4],
                "camera": cams[i % len(cams)], "shot": ["wide", "medium"][i % 2]} for i in range(n)]}
        return {}

    @staticmethod
    def _scene(n: int, topic: str) -> dict[str, Any]:
        kw = [w for w in re.findall(r"[a-zA-Z]+", topic.lower()) if len(w) > 3] or ["nature"]
        return {
            "scene_number": n,
            "title": f"Scene {n}",
            "visual_description": f"Cinematic shot illustrating {topic}, part {n}",
            "keywords": kw[:3] + ["landscape"],
            "media_type": "video" if n % 2 else "image",
            "text_overlay": f"Key idea {n}",
            "transition": ["fade", "slideleft", "dissolve", "wipeleft"][n % 4],
        }

    def health(self) -> ProviderHealth:
        return ProviderHealth(True, "Mock LLM (tests only)")


def _extract(text: str, pattern: str) -> str | None:
    m = re.search(pattern, text)
    return m.group(1).strip() if m else None


def _sentences(target_words: int, offset: int) -> str:
    out: list[str] = []
    count = 0
    i = offset
    while count < target_words:
        s = _FACTS[i % len(_FACTS)]
        n = len(s.split())
        if out and count + n - target_words > n / 2:
            break  # stop closer to the target instead of overshooting by a whole sentence
        out.append(s)
        count += n
        i += 1
    return " ".join(out)
