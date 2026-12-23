"""Turn a scene's direction into a renderable animation spec (rules, no language model).

The direction says *what* (who, action, camera intent, mood). This module decides *exactly how*:
where each character stands, when its action starts (timed to the narration's sentences), the
camera keyframes for each shot, where the cuts fall, effect density and the grade. The output is
plain JSON, hashed for the clip cache, so the same inputs always give the same clip.
"""
from __future__ import annotations

from typing import Any

from backend.services.animation.depth import depth_at
from backend.services.animation.motion import camera_segment, pose_at
from backend.services.animation.presets import INTENSITY

SPEC_VERSION = 1
GROUND = 0.9          # feet at 90% of the background height
CHAR_HEIGHT = {1: 0.44, 2: 0.42, 3: 0.38}  # fraction of the background height, by characters on screen
SLOTS = {1: [0.4], 2: [0.31, 0.69], 3: [0.24, 0.5, 0.76]}
FOLLOW_UP = {"push_in": "dolly_parallax", "pull_out": "push_in", "pan_left": "push_in", "pan_right": "push_in",
             "tilt_up": "push_in", "tilt_down": "pull_out", "dolly_parallax": "push_in", "track_subject": "push_in",
             "static": "pan_right"}
EFFECT_DENSITY = {"rain": 0.9, "snow": 0.8, "fog": 0.7, "light_rays": 0.9, "fire_glow": 0.8}
MIN_BEAT = 3.2


def _cut_times(duration: float, boundaries: list[float], busy_until: float) -> list[float]:
    """Hard cuts at sentence boundaries: one cut for scenes of 7.5 s+, two for 13 s+."""
    n_cuts = 2 if duration >= 13 else 1 if duration >= 7.5 else 0
    cuts: list[float] = []
    for k in range(1, n_cuts + 1):
        ideal = duration * k / (n_cuts + 1)
        options = [b for b in boundaries
                   if b >= max(MIN_BEAT, busy_until + 0.3) and duration - b >= MIN_BEAT
                   and all(abs(b - c) >= MIN_BEAT for c in cuts)]
        if options:
            cuts.append(min(options, key=lambda b: abs(b - ideal)))
    return sorted(cuts)


def _actions(action: str, duration: float, index: int, boundaries: list[float], inten: float) -> list[dict[str, Any]]:
    D = duration
    near = (lambda target: min(boundaries, key=lambda b: abs(b - target)) if boundaries else target)
    if action in ("enter_left", "enter_right"):
        t0 = 0.15 + 0.35 * index
        t1 = t0 + 1.7 / max(0.75, inten ** 0.3)
        return [{"preset": action, "t0": t0, "t1": t1}, {"preset": "talk" if index == 0 else "idle", "t0": t1, "t1": D}]
    if action in ("walk_across", "run_across"):
        span = D * (0.55 if action == "run_across" else 0.85)
        return [{"preset": action, "t0": 0.2, "t1": min(D - 0.1, 0.2 + span), "direction": 1 if index % 2 == 0 else -1}]
    if action in ("exit_left", "exit_right"):
        t0 = max(0.3, min(D - 2.0, near(D * 0.55)))
        return [{"preset": "idle", "t0": 0.0, "t1": t0}, {"preset": action, "t0": t0, "t1": min(D, t0 + 1.8)}]
    if action == "appear":
        return [{"preset": "appear", "t0": 0.2, "t1": 2.0}, {"preset": "idle", "t0": 2.0, "t1": D}]
    if action in ("fly", "tremble", "talk", "idle"):
        return [{"preset": action, "t0": 0.0, "t1": D}]
    length = {"leap": 1.4, "bow": 2.2, "kneel": 2.0, "turn": 1.6, "celebrate": 2.6}.get(action, 2.0)
    t0 = max(0.4, min(D - length - 0.2, near(D * 0.3)))
    return [{"preset": action, "t0": t0, "t1": t0 + length}]


def build_spec(*, direction: dict[str, Any], duration: float, narration_offset: float,
               sentences: list[dict[str, Any]], size: tuple[int, int], fps: int, intensity: str,
               background: str, depth: str | None, cutouts: dict[str, str], seed: int) -> dict[str, Any]:
    """Build the spec for one scene clip.

    sentences: the narration's sentence timings ({"start", "end"} relative to the narration),
    cutouts:   character key -> transparent PNG, for characters whose art is ready.
    """
    I = INTENSITY.get(intensity, 1.0)
    D = float(duration)
    boundaries = sorted({round(narration_offset + float(s["start"]), 3) for s in sentences[1:]})

    on_screen = [c for c in direction.get("characters", []) if c.get("id") in cutouts][:3]
    n = len(on_screen)
    slots = SLOTS.get(n, [])
    if n == 1 and seed % 2:
        slots = [0.6]
    chars, busy_until = [], 0.0
    for j, c in enumerate(on_screen):
        x = slots[j]
        acts = _actions(c.get("action", "idle"), D, j, boundaries, I)
        if acts[0]["preset"] in ("enter_left", "enter_right", "appear"):
            busy_until = max(busy_until, acts[0]["t1"])
        chars.append({"id": c["id"], "image": cutouts[c["id"]], "x": x, "ground": GROUND,
                      "height": CHAR_HEIGHT.get(n, 0.4),
                      "depth": min(0.95, max(0.35, depth_at(depth, x, GROUND - 0.01, 0.8))),
                      "facing": 1, "actions": acts, "glow": False})

    # focus: the characters' chests for tighter shots, the middle of the picture otherwise
    if chars:
        fx = sum(c["x"] for c in chars) / len(chars)
        fy = GROUND - chars[0]["height"] * 0.6
    else:
        fx, fy = 0.5, 0.5
    cuts = _cut_times(D, boundaries, busy_until)
    edges = [0.0, *cuts, D]
    first = direction.get("camera") or "push_in"
    shot = direction.get("shot") or ("medium" if chars else "wide")
    walker = next((c for c in chars if c["actions"][0]["preset"] in ("walk_across", "run_across")), None)
    segments = []
    for k in range(len(edges) - 1):
        t0, t1 = edges[k], edges[k + 1]
        if k == 0:
            preset, s = first, shot
        elif k == 1:
            preset = FOLLOW_UP.get(first, "push_in")
            s = ("wide" if shot != "wide" else "medium") if chars else "wide"
        else:
            preset, s = "pull_out", "wide"
        if preset == "track_subject" and walker is None:
            preset = "pan_right"
        seg = camera_segment("static" if preset == "track_subject" else preset, t0, t1, (fx, fy), s, I)
        if preset == "track_subject" and walker is not None:
            p0 = pose_at(walker["actions"], t0, I).dx
            p1 = pose_at(walker["actions"], max(t0, t1 - 1e-3), I).dx
            seg["a"][0] = walker["x"] + p0 * 0.8
            seg["b"][0] = walker["x"] + p1 * 0.8
            seg["a"][2] = seg["b"][2] = 1.22
            seg["preset"] = "track_subject"
        segments.append(seg)

    effects = [{"preset": e, "density": round(EFFECT_DENSITY.get(e, 0.7) * min(1.3, I), 3), "seed": seed + 31 * k}
               for k, e in enumerate(direction.get("effects", [])[:3])]
    return {
        "v": SPEC_VERSION, "size": [int(size[0]), int(size[1])], "fps": int(fps), "duration": round(D, 3),
        "seed": int(seed), "intensity": I, "drift": round(0.0025 * I, 5),
        "background": {"image": str(background), "depth": str(depth) if depth else None},
        "camera": segments, "characters": chars, "effects": effects,
        "grade": {"time": direction.get("time") or "day", "mood": direction.get("mood") or "calm"},
    }
