"""Script generation: topic -> hook / sections / conclusion / CTA, sized for the target duration."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

from backend.providers.llm.base import LLMProvider
from backend.services.renderer.styles import get_style
from backend.utils.errors import ProviderError
from backend.utils.text import clean_narration, split_sentences, word_count

log = logging.getLogger(__name__)

LANGUAGES: dict[str, str] = {
    "en": "English", "es": "Spanish", "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese",
    "nl": "Dutch", "hi": "Hindi", "ru": "Russian", "pl": "Polish", "tr": "Turkish", "uk": "Ukrainian",
    "vi": "Vietnamese", "zh": "Chinese", "ar": "Arabic", "sv": "Swedish",
}

INTRO_SECONDS = 3.0
# Small local models write ~15-20% fewer words than asked; request a little more so the
# narration lands near the target (the duration fit then only needs a gentle tempo nudge).
LENGTH_BIAS = 1.15
OUTRO_SECONDS = 3.5


class ScriptSection(BaseModel):
    heading: str = ""
    narration: str = Field(min_length=8)

    @field_validator("narration")
    @classmethod
    def _clean(cls, v: str) -> str:
        return clean_narration(v)


class VideoScript(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    hook: str = Field(min_length=4)
    sections: list[ScriptSection] = Field(min_length=1)
    conclusion: str = Field(min_length=4)
    call_to_action: str = ""

    @field_validator("hook", "conclusion", "call_to_action")
    @classmethod
    def _clean(cls, v: str) -> str:
        return clean_narration(v)

    @field_validator("title")
    @classmethod
    def _title(cls, v: str) -> str:
        return clean_narration(v).strip("\"' ")

    def total_words(self) -> int:
        return (word_count(self.hook) + sum(word_count(s.narration) for s in self.sections)
                + word_count(self.conclusion) + word_count(self.call_to_action))


def script_schema(n_sections: int) -> dict[str, Any]:
    return {
        "title": "VideoScript",
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "hook": {"type": "string"},
            "sections": {
                "type": "array", "minItems": n_sections, "maxItems": n_sections,
                "items": {"type": "object", "properties": {"heading": {"type": "string"},
                                                           "narration": {"type": "string"}},
                          "required": ["heading", "narration"]},
            },
            "conclusion": {"type": "string"},
            "call_to_action": {"type": "string"},
        },
        "required": ["title", "hook", "sections", "conclusion", "call_to_action"],
    }


@dataclass
class ScriptPlan:
    duration: int
    n_scenes: int
    n_sections: int
    narration_seconds: float
    total_words: int
    hook_words: int
    section_words: int
    conclusion_words: int


def plan_script(duration: int, words_per_second: float) -> ScriptPlan:
    """Word budget so the narrated video lands near the target duration."""
    n_scenes = 6 if duration <= 75 else 10
    n_sections = n_scenes - 2
    # intro/outro cards plus ~0.8s of lead-in/tail padding per scene (net of transition overlaps)
    narration_seconds = max(20.0, duration - (INTRO_SECONDS + OUTRO_SECONDS) - n_scenes * 0.8 - 0.3)
    total = int(narration_seconds * words_per_second)
    hook = max(10, int(total * 0.09))
    conclusion = max(14, int(total * 0.12))
    section = max(15, int((total - hook - conclusion) / n_sections))
    return ScriptPlan(duration, n_scenes, n_sections, narration_seconds, total, hook, section, conclusion)


def aspect_phrase(aspect_ratio: str) -> str:
    return {"9:16": "vertical 9:16 short for mobile viewers", "1:1": "square 1:1 social video"}.get(
        aspect_ratio, "landscape 16:9 video")


SYSTEM_PROMPT = (
    "You are an expert scriptwriter for short educational and storytelling videos. You write spoken "
    "narration that is vivid, factually careful, conversational and easy to read aloud. Never include stage "
    "directions, emojis, markdown, speaker labels, URLs or scene numbers inside the narration."
)


EXPAND_SCHEMA: dict[str, Any] = {
    "title": "ExpandedNarration", "type": "object",
    "properties": {"narration": {"type": "string"}}, "required": ["narration"],
}


class ScriptService:
    def __init__(self, llm: LLMProvider):
        self.llm = llm

    def build_prompt(self, *, topic: str, description: str, reference: str, language: str, style: str,
                     aspect_ratio: str, plan: ScriptPlan, cta: str = "") -> str:
        b = LENGTH_BIAS
        plan = ScriptPlan(plan.duration, plan.n_scenes, plan.n_sections, plan.narration_seconds,
                          int(plan.total_words * b), int(plan.hook_words * b), int(plan.section_words * b),
                          int(plan.conclusion_words * b))
        lang_name = LANGUAGES.get(language.split("_")[0], "English")
        parts = [
            f"Write the narration script for a {plan.duration}-second {get_style(style)['label'].lower()} "
            f"{aspect_phrase(aspect_ratio)}.",
            f"TOPIC: {topic.strip()}",
        ]
        if description.strip():
            parts.append(f"DETAILS FROM THE CREATOR: {description.strip()[:1500]}")
        if reference.strip():
            parts.append("REFERENCE MATERIAL (base facts on this; do not contradict it):\n" + reference.strip()[:4000])
        parts += [
            f"LANGUAGE: write every field in {lang_name}.",
            f"SECTIONS: {plan.n_sections}",
            f"WORDS_PER_SECTION: {plan.section_words}",
            "Structure:",
            f"- title: a catchy video title, at most 8 words.",
            f"- hook: 1-2 punchy sentences (about {plan.hook_words} words) that make viewers keep watching.",
            f"- sections: exactly {plan.n_sections} sections in a logical story order. Each covers ONE idea in "
            f"2-3 short sentences (about {plan.section_words} words). heading = 2-5 word label.",
            f"- conclusion: about {plan.conclusion_words} words that wrap up the key insight.",
            "- call_to_action: one short line (max 12 words)" + (f" based on: {cta}" if cta else
                                                                  " inviting viewers to follow for more."),
            f"The TOTAL narration must be about {plan.total_words} words so the video lasts {plan.duration} "
            "seconds. Use short, concrete sentences. Avoid lists, abbreviations and numbers written as digits "
            "when they are hard to say.",
        ]
        return "\n".join(parts)

    def generate(self, *, topic: str, description: str = "", reference: str = "", language: str = "en",
                 style: str = "cinematic", aspect_ratio: str = "16:9", plan: ScriptPlan, cta: str = "") -> tuple[VideoScript, list[str]]:
        warnings: list[str] = []
        prompt = self.build_prompt(topic=topic, description=description, reference=reference, language=language,
                                   style=style, aspect_ratio=aspect_ratio, plan=plan, cta=cta)
        schema = script_schema(plan.n_sections)
        script = self._ask(prompt, schema)
        words = script.total_words()
        if words < plan.total_words * 0.8 or words > plan.total_words * 1.2:
            direction = "longer" if words < plan.total_words else "shorter"
            log.info("script has %s words, target %s: asking for a %s rewrite", words, plan.total_words, direction)
            retry_prompt = (prompt + f"\n\nA previous draft had {words} words, which is too {('short' if direction == 'longer' else 'long')}. "
                            f"Rewrite it {direction}: about {plan.total_words} words in total, "
                            f"about {plan.section_words} words per section.\nPrevious draft:\n{script.model_dump_json()}")
            try:
                second = self._ask(retry_prompt, schema)
                if abs(second.total_words() - plan.total_words) < abs(words - plan.total_words):
                    script = second
            except ProviderError as exc:
                warnings.append(f"Length correction failed: {exc.message}")
            words = script.total_words()
            if words < plan.total_words * 0.8:
                # small models reliably expand one paragraph at a time even when they miss a whole-script total
                script = self._expand_short_parts(script, plan, topic=topic, language=language, warnings=warnings)
                words = script.total_words()
            elif words > plan.total_words * 1.2:
                script = trim_long_parts(script, plan)
                words = script.total_words()
            if words < plan.total_words * 0.8 or words > plan.total_words * 1.2:
                warnings.append(f"Script has {words} words (target ≈{plan.total_words}); "
                                "speech rate and scene timing will be adjusted to fit the duration.")
        return script, warnings

    def _expand_short_parts(self, script: VideoScript, plan: ScriptPlan, *, topic: str, language: str,
                            warnings: list[str], rounds: int = 2) -> VideoScript:
        lang = LANGUAGES.get(language, language)
        data = script.model_dump()
        for round_no in range(rounds):
            outline = "\n".join(f"- {s['heading']}: {s['narration']}" for s in data["sections"])
            parts: list[tuple[str, int | None, int]] = [("opening hook", None, plan.hook_words)]
            parts += [(f"section '{sec['heading']}'", i, plan.section_words) for i, sec in enumerate(data["sections"])]
            parts.append(("closing line", -1, plan.conclusion_words))
            expanded = 0
            for label, index, target in parts:
                text = data["hook"] if index is None else data["conclusion"] if index == -1 else data["sections"][index]["narration"]
                have = word_count(text)
                if have >= target * 0.8:
                    continue
                ask = round(target * LENGTH_BIAS)  # small models undershoot word counts
                prompt = (f"TOPIC: {topic}\nLANGUAGE: {lang}\nThe video's sections:\n{outline}\n\n"
                          f"Rewrite the {label} below so it is about {ask} words ({max(2, round(ask / 14))} sentences) "
                          f"of spoken {lang} narration. Keep its meaning and tone, add one concrete and accurate detail "
                          "or example, and do not repeat what the other sections say.\n"
                          f"WORDS: {ask}\nCURRENT TEXT ({have} words): {text}")
                try:
                    out = self.llm.generate_json(SYSTEM_PROMPT, prompt, EXPAND_SCHEMA, temperature=0.6, max_tokens=600)
                except ProviderError as exc:
                    warnings.append(f"Could not lengthen the script: {exc.message}")
                    return self._validated(data, script)
                new_text = clean_narration(str(out.get("narration", "")))
                if not (have < word_count(new_text) <= target * 1.6):
                    continue  # not an improvement: keep the original wording
                if index is None:
                    data["hook"] = new_text
                elif index == -1:
                    data["conclusion"] = new_text
                else:
                    data["sections"][index]["narration"] = new_text
                expanded += 1
            log.info("expansion round %s: lengthened %s part(s)", round_no + 1, expanded)
            current = self._validated(data, script)
            if not expanded or current.total_words() >= plan.total_words * 0.9:
                break
        return self._validated(data, script)

    @staticmethod
    def _validated(data: dict[str, Any], fallback: VideoScript) -> VideoScript:
        try:
            return VideoScript.model_validate(data)
        except ValidationError:
            return fallback

    def _ask(self, prompt: str, schema: dict[str, Any], attempts: int = 2) -> VideoScript:
        last: Exception | None = None
        for _ in range(attempts):
            data = self.llm.generate_json(SYSTEM_PROMPT, prompt, schema, temperature=0.7, max_tokens=2500)
            try:
                return VideoScript.model_validate(data)
            except ValidationError as exc:
                last = exc
                prompt += "\n\nYour previous answer was invalid JSON for the schema. Fill every field with real text."
        raise ProviderError("The language model did not return a valid script", detail=str(last)[:500])


def trim_long_parts(script: VideoScript, plan: ScriptPlan, limit: float = 1.1) -> VideoScript:
    """Deterministic fallback for an LLM script that is still too long: repeatedly drop the last sentence
    of the part that is furthest over its budget (every part keeps at least one sentence)."""
    data = script.model_dump()
    slots: list[tuple[list[Any], Any, int]] = [([data], "hook", plan.hook_words), ([data], "conclusion", plan.conclusion_words)]
    slots += [([sec], "narration", plan.section_words) for sec in data["sections"]]

    def total() -> int:
        return (word_count(data["hook"]) + sum(word_count(x["narration"]) for x in data["sections"])
                + word_count(data["conclusion"]) + word_count(data.get("call_to_action", "")))

    dropped = 0
    while total() > plan.total_words * limit:
        candidates = [(word_count(holder[0][key]) / max(budget, 1), holder, key) for holder, key, budget in slots
                      if len(split_sentences(holder[0][key])) > 1]
        if not candidates:
            break
        _, holder, key = max(candidates, key=lambda c: c[0])
        holder[0][key] = " ".join(split_sentences(holder[0][key])[:-1])
        dropped += 1
    if dropped:
        log.info("trimmed %s sentence(s) from an overlong script (%s words, target %s)", dropped, total(), plan.total_words)
    try:
        return VideoScript.model_validate(data)
    except ValidationError:
        return script


def script_from_user_text(text: str, n_scenes: int, title: str = "") -> VideoScript:
    """Turn a user-written script into the same structure without using the LLM."""
    text = clean_narration(text.replace("\r", ""))
    paragraphs = [clean_narration(p) for p in re.split(r"\n\s*\n", text) if clean_narration(p)]
    sentences = split_sentences(" ".join(paragraphs))
    if not sentences:
        raise ProviderError("The provided script is empty")
    if len(paragraphs) >= 3:
        chunks = paragraphs
    else:
        n = max(3, min(n_scenes, len(sentences)))
        total = sum(word_count(s) for s in sentences)
        per = total / n
        chunks, cur, acc = [], [], 0
        for s in sentences:
            cur.append(s)
            acc += word_count(s)
            if acc >= per * (len(chunks) + 1) and len(chunks) < n - 1:
                chunks.append(" ".join(cur))
                cur = []
        if cur:
            chunks.append(" ".join(cur))
    if len(chunks) < 3:
        chunks = chunks + [""] * (3 - len(chunks))
    hook, *middle, conclusion = chunks
    middle = [m for m in middle if m] or [hook]
    return VideoScript(
        title=title or " ".join(hook.split()[:7]).rstrip(".,!?") or "My video",
        hook=hook, sections=[ScriptSection(heading=f"Part {i + 1}", narration=m) for i, m in enumerate(middle)],
        conclusion=conclusion or middle[-1], call_to_action="")
