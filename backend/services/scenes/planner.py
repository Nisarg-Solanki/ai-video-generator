"""Scene planning: narration segments -> validated scene metadata (visuals, keywords, overlay, transition)."""
from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from backend.providers.llm.base import LLMProvider
from backend.services.renderer.styles import TRANSITIONS, get_style
from backend.services.script.service import VideoScript, aspect_phrase
from backend.utils.errors import AppError
from backend.utils.text import STOPWORDS, extract_keywords, truncate_words, word_count

log = logging.getLogger(__name__)


class PlannedScene(BaseModel):
    scene_number: int = 0
    title: str = ""
    visual_description: str = ""
    keywords: list[str] = Field(default_factory=list)
    media_type: Literal["image", "video"] = "video"
    text_overlay: str = ""
    transition: str = "fade"

    @field_validator("keywords", mode="before")
    @classmethod
    def _kw(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = v.split(",")
        out: list[str] = []
        for k in v or []:
            k = " ".join(str(k).lower().replace("#", "").split())[:40]
            if k and k not in out and not all(w in STOPWORDS for w in k.split()):
                out.append(k)
        return out[:5]

    @field_validator("media_type", mode="before")
    @classmethod
    def _mt(cls, v: Any) -> str:
        return "image" if str(v).lower().startswith(("image", "photo", "picture")) else "video"


class ScenePlan(BaseModel):
    scenes: list[PlannedScene]


def scene_plan_schema(n: int, transitions: list[str]) -> dict[str, Any]:
    return {
        "title": "ScenePlan",
        "type": "object",
        "properties": {"scenes": {
            "type": "array", "minItems": n, "maxItems": n,
            "items": {
                "type": "object",
                "properties": {
                    "scene_number": {"type": "integer"},
                    "title": {"type": "string"},
                    "visual_description": {"type": "string"},
                    "keywords": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 5},
                    "media_type": {"type": "string", "enum": ["video", "image"]},
                    "text_overlay": {"type": "string", "minLength": 3, "maxLength": 40},
                    "transition": {"type": "string", "enum": transitions},
                },
                "required": ["scene_number", "title", "visual_description", "keywords", "media_type",
                             "text_overlay", "transition"],
            },
        }},
        "required": ["scenes"],
    }


def regeneration_schema(transitions: list[str]) -> dict[str, Any]:
    item = scene_plan_schema(1, transitions)["properties"]["scenes"]["items"]
    props = {k: v for k, v in item["properties"].items() if k != "scene_number"}
    return {"title": "SceneRegeneration", "type": "object",
            "properties": {"narration": {"type": "string"}, **props},
            "required": ["narration", *[k for k in item["required"] if k != "scene_number"]]}


PLANNER_SYSTEM = (
    "You are a video director who plans stock-footage visuals for narrated videos. For each narration "
    "segment you choose concrete, filmable visuals and short search keywords that will find matching stock "
    "photos or footage. Keywords are always in English, 1-3 words each, concrete nouns or actions "
    "(e.g. 'honey bee', 'beehive', 'flower field'), never abstract words like 'importance' or 'concept'."
)


def segments_from_script(script: VideoScript) -> list[dict[str, str]]:
    segs = [{"role": "hook", "title": "Hook", "narration": script.hook}]
    segs += [{"role": "body", "title": s.heading or f"Part {i + 1}", "narration": s.narration}
             for i, s in enumerate(script.sections)]
    ending = script.conclusion + (f" {script.call_to_action}" if script.call_to_action else "")
    segs.append({"role": "conclusion", "title": "Conclusion", "narration": ending.strip()})
    return [s for s in segs if s["narration"].strip()]


class ScenePlanner:
    def __init__(self, llm: LLMProvider | None):
        self.llm = llm

    def plan(self, *, topic: str, segments: list[dict[str, str]], style: str, aspect_ratio: str,
             words_per_second: float) -> tuple[list[dict[str, Any]], list[str]]:
        style_preset = get_style(style)
        transitions = style_preset["transitions"]
        warnings: list[str] = []
        planned: list[PlannedScene] | None = None
        if self.llm is not None:
            try:
                planned = self._plan_llm(topic, segments, style, aspect_ratio, transitions)
            except (AppError, ValidationError) as exc:
                msg = getattr(exc, "message", str(exc))
                log.warning("LLM scene planning failed, using heuristic planner: %s", msg)
                warnings.append(f"Scene planner fell back to keyword extraction: {msg[:160]}")
        scenes = []
        for i, seg in enumerate(segments):
            p = planned[i] if planned and i < len(planned) else None
            scenes.append(self._finalize(i, seg, p, topic, style_preset, words_per_second, aspect_ratio))
        return scenes, warnings

    def _plan_llm(self, topic: str, segments: list[dict[str, str]], style: str, aspect_ratio: str,
                  transitions: list[str]) -> list[PlannedScene]:
        assert self.llm is not None
        n = len(segments)
        lines = [f"Plan visuals for a {aspect_phrase(aspect_ratio)} in a {get_style(style)['label']} style.",
                 f"TOPIC: {topic}", f"SCENE_COUNT: {n}",
                 "For each numbered narration segment return: title (2-5 words), visual_description (one sentence "
                 "describing what is on screen" + (", framed for a vertical phone screen" if aspect_ratio == "9:16" else "")
                 + "), keywords (2-4 English stock-search terms, most specific first), media_type ('video' for motion "
                 "or action, 'image' for objects, places or concepts), text_overlay (a punchy 2-5 word on-screen headline "
                 "summarising the segment's key fact, never empty), transition (one of: " + ", ".join(transitions) + ").", "", "NARRATION SEGMENTS:"]
        for i, seg in enumerate(segments, start=1):
            lines.append(f"{i}. {seg['narration']}")
        prompt = "\n".join(lines)
        data = self.llm.generate_json(PLANNER_SYSTEM, prompt, scene_plan_schema(n, transitions),
                                      temperature=0.4, max_tokens=300 * n + 200)
        plan = ScenePlan.model_validate(data)
        if len(plan.scenes) < n:
            log.warning("planner returned %s scenes for %s segments", len(plan.scenes), n)
        return plan.scenes

    @staticmethod
    def _finalize(i: int, seg: dict[str, str], p: PlannedScene | None, topic: str, style_preset: dict[str, Any],
                  wps: float, aspect_ratio: str) -> dict[str, Any]:
        narration = seg["narration"].strip()
        topic_kw = extract_keywords(topic, 2)
        keywords = list(p.keywords) if p else []
        if len(keywords) < 2:
            for k in extract_keywords(narration, 4, extra_stop=()) + topic_kw:
                if k not in keywords:
                    keywords.append(k)
                if len(keywords) >= 3:
                    break
        transition = p.transition if p and p.transition in TRANSITIONS else style_preset["transition"]
        overlay = truncate_words(p.text_overlay.strip().strip('"'), 6) if p else ""
        if i == 0 and seg.get("role") == "hook":
            overlay = ""  # the intro card already shows the title
        title = (p.title.strip() if p and p.title.strip() else seg.get("title", f"Scene {i + 1}"))[:120]
        return {
            "index": i,
            "role": seg.get("role", "body"),
            "title": title,
            "narration": narration,
            "visual_description": (p.visual_description.strip() if p else "") or
                                  f"Footage of {', '.join(keywords[:2]) or topic}",
            "keywords": keywords[:5],
            "media_type": p.media_type if p else ("video" if i % 2 == 0 else "image"),
            "text_overlay": overlay,
            "transition": transition,
            "estimated_duration": round(word_count(narration) / max(wps, 0.5), 2),
            "planner": "llm" if p else "heuristic",
        }

    def regenerate(self, *, topic: str, narration: str, prev_narration: str, next_narration: str, style: str,
                   aspect_ratio: str, rewrite_narration: bool) -> dict[str, Any]:
        if self.llm is None:
            raise AppError("Scene regeneration needs a language model")
        transitions = get_style(style)["transitions"]
        target = max(12, word_count(narration))
        prompt = "\n".join([
            f"Re-plan one scene of a {aspect_phrase(aspect_ratio)} about: {topic}",
            f"TOPIC: {topic}",
            f"PREVIOUS SCENE NARRATION: {prev_narration or '(none, this is the first scene)'}",
            f"CURRENT SCENE NARRATION: {narration}",
            f"NEXT SCENE NARRATION: {next_narration or '(none, this is the last scene)'}",
            ("Write a NEW, more engaging narration for the current scene that flows from the previous scene into "
             f"the next one, about {target} words." if rewrite_narration else
             "Keep the narration exactly as it is (copy it into the narration field)."),
            "Propose different visuals than before: new title, visual_description, keywords (2-4 English stock "
            "search terms), media_type, text_overlay (2-5 words) and transition (one of: " + ", ".join(transitions) + ").",
        ])
        data = self.llm.generate_json(PLANNER_SYSTEM, prompt, regeneration_schema(transitions), temperature=0.8,
                                      max_tokens=700)
        planned = PlannedScene.model_validate({**data, "scene_number": 1})
        new_narration = str(data.get("narration") or "").strip() if rewrite_narration else narration
        return {"planned": planned, "narration": new_narration or narration}
