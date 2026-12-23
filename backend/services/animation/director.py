"""The Director: decides what each animated scene shows.

Two small language-model calls, each with a tight JSON schema so a 3B model stays reliable:
1. Cast: the recurring characters and the places that must be drawn, each with a visual "look".
2. Directions: for every scene, who is on screen doing what, where, time of day, mood, effects,
   camera move and shot size, chosen only from the preset lists.

Everything the model returns is validated against the presets. When the model is missing or its
answer is unusable, keyword rules produce a direction instead, so a video is never blocked by the
language model. A small model also picks generic or odd values (a lighthouse keeper who flies in
every scene, the same mood throughout), so its answer is then grounded in the narration: characters
the narration names are the ones on screen, expressive actions need words that support them, and
time, mood and effects the narration states win. Rules finally add continuity: characters walk in
when they first appear, and camera moves and shot sizes vary from scene to scene.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from backend.providers.llm.base import LLMProvider
from backend.services.animation.presets import (ACTIONS, CAMERAS, EFFECTS, ENTRANCES, MAX_CHARACTERS,
                                                MAX_EFFECTS, MAX_ON_SCREEN, MOODS, SHOTS, TIMES, places_limit)
from backend.utils.errors import AppError
from backend.utils.text import slugify, truncate_words

log = logging.getLogger(__name__)

CAST_SYSTEM = ("You are the art director of a short animated video. You read the script and list the recurring "
               "characters and the places an illustrator must draw. Reply with JSON only.")
DIRECT_SYSTEM = ("You are the storyboard director of a short 2D animated video. For every scene you decide who is "
                 "on screen, what they do, where it happens, the mood and the camera. Use only the allowed values. "
                 "Reply with JSON only.")
CAMERA_CYCLE = ["push_in", "pan_right", "dolly_parallax", "pull_out", "pan_left", "tilt_up", "static"]


@dataclass
class CastMember:
    key: str
    name: str
    look: str


@dataclass
class Cast:
    characters: list[CastMember] = field(default_factory=list)
    places: list[CastMember] = field(default_factory=list)


def _key(name: str, taken: set[str], prefix: str) -> str:
    base = slugify(name, 24).replace("-", "_") or prefix
    key, n = base, 2
    while key in taken:
        key = f"{base}_{n}"
        n += 1
    taken.add(key)
    return key


def cast_schema(max_places: int) -> dict[str, Any]:
    member = {"type": "object", "properties": {"name": {"type": "string"}, "look": {"type": "string"}},
              "required": ["name", "look"]}
    return {"title": "AnimationCast", "type": "object", "properties": {
        "characters": {"type": "array", "maxItems": MAX_CHARACTERS, "items": member},
        "places": {"type": "array", "minItems": 1, "maxItems": max_places, "items": member},
    }, "required": ["characters", "places"]}


def directions_schema(n: int, character_keys: list[str], place_keys: list[str]) -> dict[str, Any]:
    props: dict[str, Any] = {
        "place": {"type": "string", "enum": place_keys},
        "time": {"type": "string", "enum": list(TIMES)},
        "mood": {"type": "string", "enum": list(MOODS)},
        "effects": {"type": "array", "maxItems": 2, "items": {"type": "string", "enum": list(EFFECTS)}},
        "camera": {"type": "string", "enum": [c for c in CAMERAS if c != "track_subject"]},
        "shot": {"type": "string", "enum": list(SHOTS)},
    }
    required = ["place", "time", "mood", "effects", "camera", "shot"]
    if character_keys:
        props["characters"] = {"type": "array", "maxItems": MAX_ON_SCREEN, "items": {
            "type": "object", "properties": {"id": {"type": "string", "enum": character_keys},
                                             "action": {"type": "string", "enum": list(ACTIONS)}},
            "required": ["id", "action"]}}
        required.insert(0, "characters")
    return {"title": "SceneDirections", "type": "object", "properties": {
        "scenes": {"type": "array", "minItems": n, "maxItems": n,
                   "items": {"type": "object", "properties": props, "required": required}}},
        "required": ["scenes"]}


# ------------------------------------------------------------------ keyword rules

EFFECT_WORDS = [
    (("storm", "thunder", "lightning"), ["rain", "lightning"]), (("rain", "monsoon", "drizzle"), ["rain"]),
    (("snow", "winter", "frost", "ice"), ["snow"]), (("flower", "blossom", "garden", "spring", "bloom", "petal"), ["petals"]),
    (("autumn", "forest", "leaf", "leaves", "woods"), ["leaves"]), (("fire", "flame", "burn", "lamp", "torch", "battle"), ["embers"]),
    (("magic", "divine", "god", "blessing", "miracle", "spell"), ["sparks", "light_rays"]),
    (("night", "moon", "moonlit", "moonlight", "star", "starry", "dark"), ["stars"]),
    (("underwater", "undersea", "seabed", "coral", "reef", "fish"), ["bubbles"]),
    (("mist", "fog", "mystery", "ghost", "cave"), ["fog"]), (("sun", "morning", "dawn", "light", "heaven"), ["light_rays"]),
]
MOOD_WORDS = [
    (("war", "battle", "fight", "danger", "attack", "chase"), "tense"), (("sad", "cry", "loss", "death", "alone", "tears"), "sad"),
    (("happy", "joy", "celebrate", "celebration", "festival", "fun", "laugh", "love"), "joyful"), (("mystery", "secret", "strange", "unknown"), "mysterious"),
    (("ghost", "monster", "fear", "scary", "demon"), "scary"), (("great", "mighty", "legend", "king", "hero", "victory"), "epic"),
]
TIME_WORDS = [(("night", "moon", "moonlit", "moonlight", "starlight", "midnight", "dark"), "night"), (("dawn", "sunrise", "morning"), "dawn"),
              (("dusk", "sunset", "evening"), "dusk")]
ACTION_WORDS = [(("bow", "pray", "worship", "greet", "thank"), "bow"), (("kneel", "knelt", "beg"), "kneel"),
                (("jump", "leap", "leapt", "hop"), "leap"),
                (("fly", "flies", "flew", "flying", "soar", "float", "hover", "glide"), "fly"),
                (("run", "ran", "chase", "rush", "race", "flee", "fled", "escape", "hurry"), "run_across"),
                (("walk", "travel", "journey", "went", "wander"), "walk_across"),
                (("afraid", "shiver", "tremble", "fear", "scared", "frighten", "terrified"), "tremble"),
                (("celebrate", "celebration", "dance", "cheer", "party", "hooray", "victory"), "celebrate"),
                (("leave", "left", "depart", "goodbye"), "exit_right")]
ACTION_SUPPORT = {action: words for words, action in ACTION_WORDS}
# actions that look odd without a reason in the narration; the rest (idle, talk, walk, enter, turn…) always fit
EXPRESSIVE = {"fly", "bow", "kneel", "leap", "run_across", "tremble", "celebrate"}
FLIERS = ("wing", "bird", "fairy", "angel", "dragon", "bat", "butterfly", "bee", "owl", "eagle", "ghost", "spirit",
          "superhero", "parrot", "phoenix", "balloon", "kite", "rocket", "witch", "genie", "dragonfly", "moth")
NAME_STOP = {"the", "and", "of", "mr", "mrs", "ms", "dr", "sir", "miss", "lady", "lord", "old", "young", "little",
             "big", "small", "tiny", "giant", "lost", "wise", "brave", "great", "good", "bad", "friendly"}
NEEDS_REASON = {"rain", "snow", "lightning", "bubbles"}  # shown only when the narration or the place says so
_SUFFIX = r"(?:s|es|d|ed|y|ier|iest|ing|ly|ful|ness)?"


def _has(text: str, words: tuple[str, ...]) -> bool:
    """Whole words with common endings: 'storm' matches 'stormy', 'light' does not match 'lighthouse'."""
    return any(re.search(r"\b" + re.escape(w) + _SUFFIX + r"\b", text) for w in words)


def _kind_word(look: str) -> str:
    """What a look describes: 'A curious cat with soft fur' is a cat."""
    head = re.split(r"[,.;]|\b(?:with|in|wearing|who|whose|that|of|and|holding|dressed)\b", look.lower(), maxsplit=1)[0]
    words = re.findall(r"[a-z]+", head)
    return words[-1] if words else ""


def _name_words(member: CastMember, cast: Cast) -> list[str]:
    """Words that identify a character in narration: its name, and what it is (a cat called Moonbeam is
    also 'the cat'). Words shared with a place name are left out ('The Lighthouse Cat' is the cat, not
    every mention of the lighthouse)."""
    words = [w for w in re.findall(r"[a-z]+", f"{member.name.lower()} {_kind_word(member.look)}")
             if len(w) >= 3 and w not in NAME_STOP]
    place_words = {w for p in cast.places for w in re.findall(r"[a-z]+", p.name.lower())}
    return [w for w in words if w not in place_words] or words[-1:]


def mentioned(text: str, cast: Cast) -> list[str]:
    """Keys of the characters the narration names, in the order it names them."""
    found = []
    for c in cast.characters:
        hits = [m.start() for w in _name_words(c, cast) for m in re.finditer(r"\b" + re.escape(w) + r"(?:s|es|'s)?\b", text)]
        if hits:
            found.append((min(hits), c.key))
    return [k for _, k in sorted(found)]


def _can_fly(member: CastMember | None) -> bool:
    return member is not None and _has(f"{member.name} {member.look}".lower(), FLIERS)


def _fits(action: str, text: str, member: CastMember | None, alone: bool) -> bool:
    if action not in EXPRESSIVE:
        return True
    if action == "fly":
        return _can_fly(member) or (alone and _has(text, ACTION_SUPPORT["fly"]))
    return _has(text, ACTION_SUPPORT[action])


def _narrated_action(text: str, member: CastMember | None, alone: bool) -> str | None:
    for words, action in ACTION_WORDS:
        if _has(text, words) and _fits(action, text, member, alone):
            return action
    return None


def heuristic_cast(scenes: list[dict[str, str]], n_places: int) -> Cast:
    """Without a language model: no characters, one place per scene from its visual description."""
    cast, taken = Cast(), set()
    for s in scenes[:n_places]:
        name = (s.get("title") or s.get("narration", ""))[:60] or "Scene"
        look = truncate_words(s.get("visual") or s.get("narration", ""), 25)
        cast.places.append(CastMember(_key(name, taken, "place"), name, look))
    return cast


def heuristic_direction(i: int, narration: str, cast: Cast, prev: dict[str, Any] | None) -> dict[str, Any]:
    text = narration.lower()
    members = {c.key: c for c in cast.characters}
    named = mentioned(text, cast)[:MAX_ON_SCREEN]
    on_screen = []
    for key in named:
        action = _narrated_action(text, members[key], len(named) == 1)
        on_screen.append({"id": key, "action": action or ("talk" if not on_screen else "idle")})
    if not on_screen and cast.characters and i == 0:
        on_screen.append({"id": cast.characters[0].key, "action": "talk"})
    place = None
    best = 0
    for p in cast.places:
        score = sum(1 for w in re.findall(r"[a-z]{4,}", (p.name + " " + p.look).lower()) if w in text)
        if score > best:
            best, place = score, p.key
    if place is None and cast.places:
        place = cast.places[i % len(cast.places)].key
    effects: list[str] = []
    for ws, effs in EFFECT_WORDS:
        if _has(text, ws):
            effects += [e for e in effs if e not in effects]
    mood = next((m for ws, m in MOOD_WORDS if _has(text, ws)), "calm")
    time_of_day = next((t for ws, t in TIME_WORDS if _has(text, ws)), "day")
    if not effects:
        effects = {"calm": ["dust"], "epic": ["light_rays"], "mysterious": ["fog"], "joyful": ["dust"]}.get(mood, [])
    return {"characters": on_screen[:MAX_ON_SCREEN], "place": place or "", "time": time_of_day, "mood": mood,
            "effects": effects[:2], "camera": CAMERA_CYCLE[i % len(CAMERA_CYCLE)],
            "shot": "medium" if on_screen else "wide", "source": "heuristic"}


def validate_direction(raw: dict[str, Any], cast: Cast, fallback: dict[str, Any]) -> dict[str, Any]:
    """Keep only values the compositor knows; anything invalid takes the fallback's value."""
    char_keys = {c.key for c in cast.characters}
    place_keys = {p.key for p in cast.places}
    chars, seen = [], set()
    for c in raw.get("characters") or []:
        if isinstance(c, dict) and c.get("id") in char_keys and c["id"] not in seen:
            seen.add(c["id"])
            chars.append({"id": c["id"], "action": c.get("action") if c.get("action") in ACTIONS else "idle"})
    effects = []
    for e in raw.get("effects") or []:
        if e in EFFECTS and e not in effects:
            effects.append(e)

    def pick(key: str, allowed) -> Any:
        v = raw.get(key)
        return v if v in allowed else fallback.get(key)

    return {"characters": chars[:MAX_ON_SCREEN], "place": pick("place", place_keys) or "",
            "time": pick("time", TIMES), "mood": pick("mood", MOODS), "effects": effects[:MAX_EFFECTS],
            "camera": pick("camera", CAMERAS), "shot": pick("shot", SHOTS),
            "source": raw.get("source", "llm")}


def ground(direction: dict[str, Any], narration: str, cast: Cast) -> dict[str, Any]:
    """Correct a model's direction where the narration says otherwise; keep it where the narration is silent."""
    text = narration.lower()
    d = {**direction, "characters": [dict(c) for c in direction.get("characters", [])],
         "effects": list(direction.get("effects", []))}
    named = mentioned(text, cast)
    if named:
        picked = {c["id"]: c["action"] for c in d["characters"]}
        d["characters"] = [{"id": k, "action": picked.get(k, "idle")} for k in named][:MAX_ON_SCREEN]
    members = {c.key: c for c in cast.characters}
    alone = len(d["characters"]) == 1
    for j, c in enumerate(d["characters"]):
        if not _fits(c["action"], text, members.get(c["id"]), alone):
            c["action"] = _narrated_action(text, members.get(c["id"]), alone) or ("talk" if j == 0 else "idle")
    d["time"] = next((t for ws, t in TIME_WORDS if _has(text, ws)), d.get("time"))
    d["mood"] = next((m for ws, m in MOOD_WORDS if _has(text, ws)), d.get("mood"))
    place = next((f"{p.name} {p.look}".lower() for p in cast.places if p.key == d.get("place")), "")
    stated = [e for ws, effs in EFFECT_WORDS if _has(text, ws) for e in effs]
    in_place = {e for ws, effs in EFFECT_WORDS if _has(place, ws) for e in effs}
    kept = [e for e in d["effects"] if e not in NEEDS_REASON or e in in_place]
    d["effects"] = list(dict.fromkeys(stated + kept))[:MAX_EFFECTS]
    return d


def _next_camera(camera: str, avoid: list[str]) -> str:
    start = CAMERA_CYCLE.index(camera) if camera in CAMERA_CYCLE else 0
    for k in range(1, len(CAMERA_CYCLE) + 1):
        candidate = CAMERA_CYCLE[(start + k) % len(CAMERA_CYCLE)]
        if candidate not in avoid:
            return candidate
    return "push_in"


def add_continuity(directions: list[dict[str, Any]], cast: Cast) -> list[dict[str, Any]]:
    """Characters new to a scene walk in. The camera move differs from the last two scenes, and the
    shot size does not stay the same for three scenes in a row."""
    out: list[dict[str, Any]] = []
    prev_ids: set[str] = set()
    for d in directions:
        d = {**d, "characters": [dict(c) for c in d.get("characters", [])]}
        n = len(d["characters"])
        for j, c in enumerate(d["characters"]):
            if c["id"] not in prev_ids and c["action"] in ("idle", "talk"):
                c["action"] = "enter_left" if (j < n / 2 or n == 1 and len(out) % 2 == 0) else "enter_right"
        recent = [o.get("camera") for o in out[-2:]]
        if d.get("camera") in recent:
            d["camera"] = _next_camera(d["camera"], recent)
        shots = [o.get("shot") for o in out[-2:]]
        if len(shots) == 2 and shots[0] == shots[1] == d.get("shot"):
            options = [s for s in ("wide", "medium", "close") if s != d["shot"] and (s != "close" or d["characters"])]
            d["shot"] = options[0]
        if not d["characters"] and d.get("shot") == "close":
            d["shot"] = "wide"
        prev_ids = {c["id"] for c in d["characters"]}
        out.append(d)
    return out


class Director:
    def __init__(self, llm: LLMProvider | None):
        self.llm = llm

    # ------------------------------------------------------------------ cast
    def cast(self, *, topic: str, scenes: list[dict[str, str]]) -> tuple[Cast, list[str]]:
        n_places = places_limit(len(scenes))
        if self.llm is None:
            return heuristic_cast(scenes, n_places), ["No language model: places were taken from the scene plan, "
                                                      "and no characters were cast."]
        lines = [f"VIDEO TOPIC: {topic}", "SCENES:"]
        lines += [f"{i}. {s['narration']}" for i, s in enumerate(scenes, start=1)]
        lines += ["", "List:",
                  f"- characters: up to {MAX_CHARACTERS} recurring characters who appear on screen (people, animals, "
                  "creatures). If the video is factual with no story, invent at most one friendly guide character "
                  "that fits the topic (for example a cartoon honey bee for a video about bees), or none.",
                  f"- places: 2 to {n_places} distinct settings where the scenes happen.",
                  "For each give a short name and a 'look': a visual description for an illustrator, in English, at "
                  "most 25 words. Characters: species or age, build, clothing, colours, distinctive features; describe only "
                  "how the character looks, never where it is or what it is doing. Places: landscape or interior, "
                  "architecture, era, lighting. Never put people or characters in a place's look."]
        try:
            data = self.llm.generate_json(CAST_SYSTEM, "\n".join(lines), cast_schema(n_places),
                                          temperature=0.5, max_tokens=900)
        except AppError as exc:
            log.warning("cast call failed: %s", exc.message)
            return heuristic_cast(scenes, n_places), [f"Casting fell back to the scene plan: {exc.message[:160]}"]
        cast, taken = Cast(), set()
        for kind, items in (("character", data.get("characters") or []), ("place", data.get("places") or [])):
            for it in items:
                if not isinstance(it, dict):
                    continue
                name = str(it.get("name") or "").strip()[:60]
                look = truncate_words(str(it.get("look") or "").strip(), 30)
                if not name or not look:
                    continue
                member = CastMember(_key(name, taken, kind), name, look)
                (cast.characters if kind == "character" else cast.places).append(member)
        cast.characters = cast.characters[:MAX_CHARACTERS]
        cast.places = cast.places[:n_places]
        warnings = []
        if not cast.places:
            cast.places = heuristic_cast(scenes, n_places).places
            warnings.append("The language model named no places; places were taken from the scene plan.")
        return cast, warnings

    # ------------------------------------------------------------------ directions
    def direct(self, *, scenes: list[dict[str, str]], cast: Cast) -> tuple[list[dict[str, Any]], list[str]]:
        fallback = []
        prev = None
        for i, s in enumerate(scenes):
            prev = heuristic_direction(i, s["narration"], cast, prev)
            fallback.append(prev)
        if self.llm is None or not cast.places:
            return add_continuity(fallback, cast), []
        warnings: list[str] = []
        lines = []
        if cast.characters:
            lines.append("CHARACTERS (id = who):")
            lines += [f"- {c.key} = {c.name}: {c.look}" for c in cast.characters]
        else:
            lines.append("CHARACTERS: none")
        lines.append("PLACES (id = where):")
        lines += [f"- {p.key} = {p.name}: {p.look}" for p in cast.places]
        lines += ["", f"For each of the {len(scenes)} scenes choose: " +
                  ("characters on screen (0 to 3, each with one action that fits the narration), " if cast.characters else "") +
                  "the place id, time of day, mood, up to 2 visual effects that fit (or none), a camera move and a shot "
                  "size. Vary the camera from scene to scene.", "", "SCENES:"]
        lines += [f"{i}. {s['narration']}" for i, s in enumerate(scenes, start=1)]
        schema = directions_schema(len(scenes), [c.key for c in cast.characters], [p.key for p in cast.places])
        try:
            data = self.llm.generate_json(DIRECT_SYSTEM, "\n".join(lines), schema, temperature=0.4,
                                          max_tokens=140 * len(scenes) + 200)
            raw = data.get("scenes") or []
        except AppError as exc:
            log.warning("direction call failed: %s", exc.message)
            warnings.append(f"Scene directions fell back to keyword rules: {exc.message[:160]}")
            raw = []
        out = []
        for i, fb in enumerate(fallback):
            item = raw[i] if i < len(raw) and isinstance(raw[i], dict) else None
            out.append(ground(validate_direction({**item, "source": "llm"}, cast, fb), scenes[i]["narration"], cast)
                       if item else fb)
        if raw and len(raw) < len(scenes):
            warnings.append(f"The language model directed {len(raw)} of {len(scenes)} scenes; keyword rules did the rest.")
        return add_continuity(out, cast), warnings
