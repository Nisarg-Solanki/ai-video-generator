"""Script generation, JSON validation and scene planning."""
from __future__ import annotations

import pytest

from backend.providers.llm.base import LLMProvider, ProviderHealth, parse_json_loose
from backend.providers.llm.mock import MockLLMProvider
from backend.services.scenes.planner import PlannedScene, ScenePlanner, segments_from_script
from backend.services.script.service import (ScriptService, VideoScript, plan_script, script_from_user_text,
                                             script_schema)
from backend.utils.errors import ProviderError
from backend.utils.text import clean_narration, split_sentences


class ScriptedLLM(LLMProvider):
    """Returns queued responses in order (to test validation and retry paths)."""
    name = "scripted"

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def generate_json(self, system, prompt, schema, *, temperature=0.7, max_tokens=2048):
        self.prompts.append(prompt)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def health(self):
        return ProviderHealth(True, "ok")


def _script(words_per_section: int, sections: int = 4) -> dict:
    body = " ".join(["word"] * (words_per_section - 1)) + "."
    return {"title": "Bees", "hook": "Why do bees dance so much?",
            "sections": [{"heading": f"S{i}", "narration": "Bees " + body} for i in range(sections)],
            "conclusion": "And that is how honey is made by the hive.", "call_to_action": "Follow for more."}


def test_plan_script_scales_with_duration():
    one = plan_script(60, 3.0)
    two = plan_script(120, 3.0)
    assert one.n_scenes == 6 and two.n_scenes == 10
    assert 120 <= one.total_words <= 170
    assert two.total_words > one.total_words * 1.9
    assert one.hook_words + one.section_words * one.n_sections + one.conclusion_words == pytest.approx(one.total_words, rel=0.1)


def test_mock_script_generation_hits_word_budget():
    plan = plan_script(60, 2.8)
    script, warnings = ScriptService(MockLLMProvider()).generate(topic="how bees make honey", plan=plan)
    assert len(script.sections) == plan.n_sections
    assert script.title and script.hook and script.conclusion
    assert 0.75 * plan.total_words <= script.total_words() <= 1.4 * plan.total_words
    assert warnings == []


def test_script_length_correction_retry_used():
    plan = plan_script(60, 3.0)
    llm = ScriptedLLM([_script(5), _script(plan.section_words)])
    script, warnings = ScriptService(llm).generate(topic="bees", plan=plan)
    assert len(llm.prompts) == 2 and "too short" in llm.prompts[1]
    assert script.total_words() > 60


def test_still_short_script_is_expanded_part_by_part():
    plan = plan_script(60, 3.0)
    long_text = " ".join(["Bees carry nectar home in a special honey stomach."] * 3)  # 27 words
    expansions = [{"narration": long_text} for _ in range(plan.n_sections + 2)]
    llm = ScriptedLLM([_script(5), _script(6), *expansions])
    script, warnings = ScriptService(llm).generate(topic="bees", plan=plan)
    expand_prompts = [p for p in llm.prompts if "Rewrite the" in p]
    assert len(expand_prompts) >= plan.n_sections  # every short section was expanded separately
    assert all(sec.narration == long_text for sec in script.sections)
    assert script.total_words() >= 0.8 * plan.total_words and not warnings


def test_expansion_that_does_not_help_keeps_the_original():
    plan = plan_script(60, 3.0)
    llm = ScriptedLLM([_script(5), _script(5), *[{"narration": "Too short."} for _ in range(plan.n_sections + 2)]])
    script, warnings = ScriptService(llm).generate(topic="bees", plan=plan)
    assert script.sections[0].narration.startswith("Bees word")
    assert any("adjusted to fit" in w for w in warnings)  # honest warning instead of silent success


def test_overlong_script_is_trimmed_sentence_by_sentence():
    plan = plan_script(60, 3.0)
    long_section = " ".join(f"Bees do amazing thing number {i} in the hive today." for i in range(6))  # 60 words
    long = _script(5)
    for sec in long["sections"]:
        sec["narration"] = long_section
    llm = ScriptedLLM([long, long])  # the "shorter" rewrite comes back just as long
    script, warnings = ScriptService(llm).generate(topic="bees", plan=plan)
    assert plan.total_words * 0.8 <= script.total_words() <= plan.total_words * 1.1
    assert all(sec.narration.startswith("Bees do amazing thing number 0") for sec in script.sections)  # openings kept
    assert not warnings


def test_invalid_llm_json_is_rejected_with_clear_error():
    llm = ScriptedLLM([{"title": "x"}, {"hook": ""}])
    with pytest.raises(ProviderError, match="valid script"):
        ScriptService(llm).generate(topic="bees", plan=plan_script(60, 3.0))


def test_script_schema_enforces_section_count():
    schema = script_schema(4)
    assert schema["properties"]["sections"]["minItems"] == 4 == schema["properties"]["sections"]["maxItems"]
    assert set(schema["required"]) == {"title", "hook", "sections", "conclusion", "call_to_action"}


def test_parse_json_loose_handles_fences_and_prose():
    assert parse_json_loose('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_loose('Sure! Here it is: {"a": {"b": 2}} Hope this helps') == {"a": {"b": 2}}
    with pytest.raises(Exception):
        parse_json_loose("no json here")


def test_clean_narration_strips_markup_and_directions():
    assert clean_narration("**Narrator:** [upbeat music] Bees *dance*.") == "Bees dance."
    assert split_sentences("One. Two! Three? Four") == ["One.", "Two!", "Three?", "Four"]


def test_planned_scene_validation_normalises_fields():
    s = PlannedScene.model_validate({"keywords": "Honey Bee, the, #Flowers, honey bee", "media_type": "Photo",
                                     "title": "t", "transition": "fade"})
    assert s.keywords == ["honey bee", "flowers"]
    assert s.media_type == "image"


def test_scene_planner_with_llm_matches_segments():
    script = VideoScript.model_validate(_script(25))
    segments = segments_from_script(script)
    scenes, warnings = ScenePlanner(MockLLMProvider()).plan(topic="honey bees", segments=segments,
                                                            style="cinematic", aspect_ratio="9:16",
                                                            words_per_second=2.8)
    assert len(scenes) == len(segments) == 6
    assert [s["index"] for s in scenes] == list(range(6))
    assert scenes[0]["role"] == "hook" and scenes[-1]["role"] == "conclusion"
    assert scenes[0]["text_overlay"] == ""  # intro card already shows the title
    assert all(len(s["keywords"]) >= 2 for s in scenes)
    assert all(s["planner"] == "llm" for s in scenes)
    assert "Follow for more." in scenes[-1]["narration"]
    assert warnings == []


def test_scene_planner_falls_back_to_heuristics_on_llm_failure():
    script = VideoScript.model_validate(_script(20))
    llm = ScriptedLLM([ProviderError("model offline")])
    scenes, warnings = ScenePlanner(llm).plan(topic="honey bees", segments=segments_from_script(script),
                                              style="vibrant", aspect_ratio="16:9", words_per_second=2.8)
    assert len(scenes) == 6
    assert all(s["planner"] == "heuristic" for s in scenes)
    assert all(s["keywords"] for s in scenes)
    assert warnings and "fell back" in warnings[0]


def test_user_script_is_split_into_scenes():
    text = ("Octopuses have three hearts. Two pump blood to the gills. One pumps it to the body. "
            "Their blood is blue because of copper. They can taste with their arms. "
            "Each arm has its own cluster of neurons. They are masters of camouflage. "
            "Some can even mimic other animals. That is why scientists call them alien-like.")
    script = script_from_user_text(text, n_scenes=6)
    total_text = " ".join([script.hook] + [s.narration for s in script.sections] + [script.conclusion])
    assert "three hearts" in script.hook
    assert "alien-like" in script.conclusion
    assert total_text.count("Octopuses") == 1
    assert 3 <= len(script.sections) + 2 <= 6
