"""Vocabulary of Animated mode: art styles, character actions, effects, camera moves, moods.

The language model chooses only from these lists (they become JSON-schema enums), and the UI
shows the same lists, so a scene's direction is always something the compositor can render.
"""
from __future__ import annotations

from typing import Any

# Prompt fragments for the local image model. The style is fixed per project so every character
# and place in one video is drawn the same way.
ART_STYLES: dict[str, dict[str, str]] = {
    "painterly": {
        "label": "Painterly cinematic",
        "description": "Rich painted look with dramatic light. Suits stories, history and mythology.",
        "prompt": "digital painting, painterly cinematic concept art, dramatic lighting, rich colours, "
                  "detailed brushwork, masterpiece",
    },
    "storybook": {
        "label": "Storybook watercolour",
        "description": "Soft watercolour pages, gentle colours. Suits children's stories.",
        "prompt": "storybook illustration, soft watercolour and ink, gentle pastel colours, "
                  "hand-painted children's book art",
    },
    "anime": {
        "label": "Anime",
        "description": "Cel shading, clean line art and vivid colour.",
        "prompt": "anime style illustration, cel shading, clean line art, vibrant colours, anime film still",
    },
    "cartoon3d": {
        "label": "3D cartoon look",
        "description": "Rounded, friendly 3D-animated-film characters and sets.",
        "prompt": "3d animated film still, stylized 3d cartoon, soft global illumination, friendly rounded shapes",
    },
    "flat": {
        "label": "Flat illustration",
        "description": "Clean vector shapes, like an explainer video.",
        "prompt": "flat vector illustration, clean geometric shapes, minimal shading, explainer video art",
    },
}
DEFAULT_ART_STYLE = "painterly"
NEGATIVE = ("text, watermark, signature, logo, letters, blurry, lowres, jpeg artifacts, deformed, disfigured, "
            "extra limbs, extra fingers, bad anatomy, mutated, ugly, frame, border")

# Character actions: label, and whether the action moves the character across the frame.
ACTIONS: dict[str, str] = {
    "idle": "Stands and breathes",
    "talk": "Talks (gentle bob)",
    "enter_left": "Walks in from the left",
    "enter_right": "Walks in from the right",
    "walk_across": "Walks across",
    "run_across": "Runs across",
    "exit_left": "Walks out to the left",
    "exit_right": "Walks out to the right",
    "bow": "Bows",
    "kneel": "Kneels",
    "leap": "Leaps",
    "fly": "Floats / flies",
    "tremble": "Trembles",
    "turn": "Turns around",
    "appear": "Appears in a glow",
    "celebrate": "Celebrates",
}
ENTRANCES = {"enter_left", "enter_right", "walk_across", "run_across", "appear"}

EFFECTS: dict[str, str] = {
    "rain": "Rain", "snow": "Snow", "petals": "Falling petals", "leaves": "Falling leaves",
    "embers": "Rising embers", "sparks": "Sparks", "fireflies": "Fireflies", "dust": "Floating dust",
    "stars": "Twinkling stars", "bubbles": "Bubbles", "fog": "Drifting fog", "light_rays": "Light rays",
    "fire_glow": "Firelight", "lightning": "Lightning",
}
MAX_EFFECTS = 3

CAMERAS: dict[str, str] = {
    "push_in": "Slow push in", "pull_out": "Pull out to reveal", "pan_left": "Pan left", "pan_right": "Pan right",
    "tilt_up": "Tilt up", "tilt_down": "Tilt down", "dolly_parallax": "Sideways dolly (deep parallax)",
    "track_subject": "Follow the character", "static": "Still, breathing camera",
}
SHOTS: dict[str, str] = {"wide": "Wide", "medium": "Medium", "close": "Close-up"}
MOODS: dict[str, str] = {
    "calm": "Calm", "joyful": "Joyful", "tense": "Tense", "sad": "Sad", "mysterious": "Mysterious",
    "epic": "Epic", "romantic": "Romantic", "scary": "Scary",
}
TIMES: dict[str, str] = {"day": "Day", "dawn": "Dawn", "dusk": "Dusk", "night": "Night"}

# Intensity scales camera travel, parallax, character motion and effect density.
INTENSITY: dict[str, float] = {"subtle": 0.6, "balanced": 1.0, "lively": 1.45}
DEFAULT_INTENSITY = "balanced"

MAX_CHARACTERS = 3  # per video, so generation time stays bounded
MAX_ON_SCREEN = 3


def places_limit(n_scenes: int) -> int:
    return max(2, min(8, n_scenes))


def options() -> dict[str, Any]:
    """Lists for the UI (GET /api/options)."""
    def lst(d: dict[str, str]) -> list[dict[str, str]]:
        return [{"id": k, "label": v} for k, v in d.items()]
    return {
        "art_styles": [{"id": k, "label": v["label"], "description": v["description"]} for k, v in ART_STYLES.items()],
        "actions": lst(ACTIONS), "effects": lst(EFFECTS), "cameras": lst(CAMERAS), "shots": lst(SHOTS),
        "moods": lst(MOODS), "times": lst(TIMES),
        "intensities": [{"id": k, "label": k.capitalize()} for k in INTENSITY],
        "default_art_style": DEFAULT_ART_STYLE, "default_intensity": DEFAULT_INTENSITY,
    }


def normalize_settings(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    style = raw.get("art_style") if raw.get("art_style") in ART_STYLES else DEFAULT_ART_STYLE
    intensity = raw.get("intensity") if raw.get("intensity") in INTENSITY else DEFAULT_INTENSITY
    return {"art_style": style, "intensity": intensity}
