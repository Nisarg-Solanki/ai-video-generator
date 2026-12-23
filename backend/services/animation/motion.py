"""Easing, camera keyframes and character motion presets for the 2.5D compositor.

Everything here is a pure function of time, so a scene renders identically every time and a
single frame can be computed in isolation (which the tests rely on).

Coordinates:
- World x/y are fractions of the background image (0..1, y grows downwards).
- Camera zoom 1.0 means the background just covers the frame.
- Parallax offsets (px, py) are fractions of the frame size. Near pixels shift by +offset and far
  pixels by -offset, which is what makes a still picture read as a 3D space.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

# ------------------------------------------------------------------ easing

EASINGS: dict[str, Callable[[float], float]] = {
    "linear": lambda p: p,
    "in_out_sine": lambda p: 0.5 - 0.5 * math.cos(math.pi * p),
    "out_cubic": lambda p: 1 - (1 - p) ** 3,
    "in_cubic": lambda p: p ** 3,
    "in_out_cubic": lambda p: 4 * p ** 3 if p < 0.5 else 1 - (-2 * p + 2) ** 3 / 2,
    "out_back": lambda p: 1 + 2.2 * (p - 1) ** 3 + 1.2 * (p - 1) ** 2,
}


def ease(name: str, p: float) -> float:
    p = min(1.0, max(0.0, p))
    return EASINGS.get(name, EASINGS["in_out_sine"])(p)


def lerp(a: float, b: float, p: float) -> float:
    return a + (b - a) * p


# ------------------------------------------------------------------ camera

@dataclass
class CameraState:
    cx: float
    cy: float
    zoom: float
    px: float
    py: float
    segment: int
    blur: float = 0.0


def camera_at(segments: list[dict[str, Any]], t: float, drift: float = 0.0, seed: int = 0) -> CameraState:
    """Camera at time t. Segments are played back to back; a new segment is a hard cut."""
    idx = len(segments) - 1
    for i, seg in enumerate(segments):
        if t < seg["t1"] or i == len(segments) - 1:
            idx = i
            break
    seg = segments[idx]
    span = max(seg["t1"] - seg["t0"], 1e-6)
    p = ease(seg.get("ease", "in_out_sine"), (t - seg["t0"]) / span)
    a, b = seg["a"], seg["b"]
    cx, cy, z, px, py = (lerp(a[k], b[k], p) for k in range(5))
    if drift:
        ph = (seed % 997) * 0.37
        cx += drift * (0.6 * math.sin(2 * math.pi * 0.13 * t + ph) + 0.4 * math.sin(2 * math.pi * 0.29 * t + 2 * ph)) / z
        cy += drift * (0.6 * math.sin(2 * math.pi * 0.11 * t + 3 * ph) + 0.4 * math.sin(2 * math.pi * 0.23 * t + ph)) / z
        z *= 1 + drift * 0.35 * math.sin(2 * math.pi * 0.07 * t + ph)
    return CameraState(cx, cy, z, px, py, idx, float(seg.get("blur", 0.0)))


SHOT_ZOOM = {"wide": 1.0, "medium": 1.28, "close": 1.6}


def camera_segment(preset: str, t0: float, t1: float, focus: tuple[float, float], shot: str,
                   intensity: float) -> dict[str, Any]:
    """Keyframes for one camera move. `focus` is the world point the shot is about."""
    fx, fy = focus
    zb = SHOT_ZOOM.get(shot, 1.0)
    k = 0.012 * intensity  # parallax travel, fraction of frame width
    # centre between the frame centre and the focus point; tighter shots sit on the focus
    w = {"wide": 0.25, "medium": 0.7, "close": 0.9}.get(shot, 0.4)
    cx0, cy0 = lerp(0.5, fx, w), lerp(0.5, fy, w)
    if preset == "push_in":
        a = [cx0, cy0, zb, 0.0, 0.0]
        b = [lerp(cx0, fx, 0.35), lerp(cy0, fy, 0.35), zb + 0.16 * intensity, 0.0, 0.0]
        e = "in_out_sine"
    elif preset == "pull_out":
        a = [lerp(cx0, fx, 0.35), lerp(cy0, fy, 0.35), zb + 0.2 * intensity, 0.0, 0.0]
        b = [cx0, cy0, zb, 0.0, 0.0]
        e = "out_cubic"
    elif preset in ("pan_left", "pan_right"):
        z = max(zb, 1.14)
        r = 0.085 * intensity
        sgn = 1 if preset == "pan_right" else -1
        a = [cx0 - sgn * r, cy0, z, sgn * k, 0.0]
        b = [cx0 + sgn * r, cy0, z, -sgn * k, 0.0]
        e = "in_out_sine"
    elif preset in ("tilt_up", "tilt_down"):
        z = max(zb, 1.16)
        r = 0.07 * intensity
        sgn = 1 if preset == "tilt_down" else -1
        a = [cx0, cy0 - sgn * r, z, 0.0, sgn * k]
        b = [cx0, cy0 + sgn * r, z, 0.0, -sgn * k]
        e = "in_out_sine"
    elif preset == "dolly_parallax":
        z = zb + 0.07
        a = [cx0 - 0.03 * intensity, cy0, z, 2.0 * k, 0.0]
        b = [cx0 + 0.03 * intensity, cy0, z, -2.0 * k, 0.0]
        e = "in_out_sine"
    else:  # static: a breathing camera with a whisper of parallax
        a = [cx0, cy0, zb + 0.01, -0.35 * k, 0.0]
        b = [cx0, cy0, zb + 0.04 * intensity, 0.35 * k, 0.0]
        e = "in_out_sine"
    return {"t0": t0, "t1": t1, "a": a, "b": b, "ease": e, "preset": preset, "shot": shot,
            "blur": 1.6 if shot == "close" else 0.0}


# ------------------------------------------------------------------ characters

@dataclass
class Pose:
    dx: float = 0.0       # world x offset (fraction of background width)
    dy: float = 0.0       # vertical offset, fraction of the character's height (negative = up)
    sx: float = 1.0       # horizontal scale (negative = mirrored)
    sy: float = 1.0
    rot: float = 0.0      # degrees, around the feet
    alpha: float = 1.0
    glow: float = 0.0
    facing: int = 0       # 0 = keep the default facing, ±1 = face right/left


OFFSCREEN = 0.62  # world offset that puts a character fully outside the frame


def _idle(t: float, inten: float, phase: float) -> Pose:
    return Pose(sy=1 + 0.012 * inten * math.sin(2 * math.pi * t / 3.4 + phase),
                rot=0.6 * inten * math.sin(2 * math.pi * t / 5.3 + phase))


def _walk(t: float, inten: float, speed: float) -> tuple[float, float]:
    """(dy, rot) of a walking bob."""
    f = 1.9 * speed
    return -0.02 * inten * speed * abs(math.sin(2 * math.pi * f * t)), 1.6 * inten * math.sin(2 * math.pi * f * t)


def pose_at(actions: list[dict[str, Any]], t: float, inten: float, phase: float = 0.0) -> Pose:
    """Pose of a character with a list of timed actions. Outside every action window the character
    idles, except that entrances keep it hidden before they start and exits keep it gone after."""
    first = actions[0] if actions else None
    if first and first["preset"] in ("enter_left", "enter_right", "walk_across", "run_across", "appear") \
            and t < first["t0"]:
        return Pose(alpha=0.0)
    current = None
    for act in actions:
        if act["t0"] <= t < act["t1"]:
            current = act
    if current is None:
        done = [a for a in actions if t >= a["t1"]]
        last = done[-1] if done else None
        if last and last["preset"] in ("exit_left", "exit_right", "walk_across", "run_across"):
            return Pose(alpha=0.0)
        pose = _idle(t, inten, phase)
        if last and last["preset"] == "kneel":
            pose.sy *= 0.84
        if last and last["preset"] == "appear":
            pose.glow = 0.35
        if last and last["preset"] == "fly":
            pose.dy = -0.12 - 0.02 * math.sin(1.3 * t)
        return pose

    name = current["preset"]
    span = max(current["t1"] - current["t0"], 1e-6)
    p = (t - current["t0"]) / span
    local = t - current["t0"]
    pose = _idle(t, inten, phase)
    if name == "talk":
        pose.dy = -0.008 * inten * abs(math.sin(2 * math.pi * 2.4 * t + phase))
        pose.sy *= 1 + 0.006 * inten * math.sin(2 * math.pi * 4.1 * t)
    elif name in ("enter_left", "enter_right"):
        sgn = -1 if name == "enter_left" else 1
        q = ease("out_cubic", p)
        pose.dx = sgn * OFFSCREEN * (1 - q)
        if p < 0.92:
            pose.dy, pose.rot = _walk(local, inten, 1.0)
        pose.facing = -sgn
    elif name in ("exit_left", "exit_right"):
        sgn = -1 if name == "exit_left" else 1
        q = ease("in_cubic", p)
        pose.dx = sgn * OFFSCREEN * q
        pose.dy, pose.rot = _walk(local, inten, 1.0)
        pose.facing = sgn
    elif name in ("walk_across", "run_across"):
        speed = 1.7 if name == "run_across" else 1.0
        sgn = 1 if current.get("direction", 1) >= 0 else -1
        pose.dx = sgn * lerp(-OFFSCREEN, OFFSCREEN, p)
        pose.dy, pose.rot = _walk(local, inten, speed)
        if name == "run_across":
            pose.rot += 5.0 * sgn
        pose.facing = sgn
    elif name == "bow":
        q = math.sin(math.pi * min(1.0, p / 0.7)) if p < 0.7 else 0.0
        pose.rot = -14.0 * q * inten
        pose.sy *= 1 - 0.05 * q
    elif name == "kneel":
        q = ease("out_cubic", min(1.0, p / 0.3))
        pose.sy *= 1 - 0.16 * q
    elif name == "leap":
        if p < 0.15:
            pose.sy *= 1 - 0.07 * math.sin(math.pi * p / 0.15)  # crouch
        elif p < 0.75:
            q = (p - 0.15) / 0.6
            pose.dy = -0.35 * inten * math.sin(math.pi * q)
            pose.rot = 6.0 * math.sin(2 * math.pi * q)
        else:
            pose.sy *= 1 - 0.05 * math.sin(math.pi * (p - 0.75) / 0.25)  # land
    elif name == "fly":
        rise = ease("in_out_sine", min(1.0, p / 0.25))
        pose.dy = -0.12 * rise - 0.025 * inten * math.sin(1.3 * 2 * math.pi * local / 2.5)
        pose.rot = 3.0 * math.sin(2 * math.pi * local / 3.0)
    elif name == "tremble":
        pose.dx = 0.0035 * inten * math.sin(2 * math.pi * 11 * t)
        pose.rot += 1.2 * inten * math.sin(2 * math.pi * 7 * t)
    elif name == "turn":
        if 0.35 <= p <= 0.55:
            q = (p - 0.35) / 0.2
            pose.sx = math.cos(math.pi * q)  # squash through zero, then mirrored
            if abs(pose.sx) < 0.08:
                pose.sx = 0.08 if pose.sx >= 0 else -0.08
        elif p > 0.55:
            pose.sx = -1.0
    elif name == "appear":
        q = ease("out_cubic", min(1.0, p / 0.45))
        pose.alpha = q
        pose.sx = pose.sy = 0.86 + 0.14 * q
        pose.glow = 1.0 - 0.65 * q
        pose.dy = -0.04 * (1 - q)
    elif name == "celebrate":
        hop = abs(math.sin(2 * math.pi * 1.6 * local))
        pose.dy = -0.08 * inten * hop
        pose.rot = 4.0 * inten * math.sin(2 * math.pi * 1.6 * local)
        pose.sy *= 1 + 0.03 * hop
    return pose
