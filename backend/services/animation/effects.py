"""Procedural effects drawn over a scene: particles, fog, light rays, firelight, lightning, and the
time-of-day / mood colour grade.

Every effect is a pure function of (seed, time): particle positions are computed analytically,
not simulated, so any frame can be rendered on its own and the same spec always gives the same
video. Frames are BGR uint8 (OpenCV order).
"""
from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np

# ------------------------------------------------------------------ particles

# n: particles at density 1 on a 1280x720 frame. Speeds are fractions of the frame height per second.
PARTICLES: dict[str, dict[str, Any]] = {
    "rain": {"n": 260, "vy": (1.5, 2.2), "vx": 0.16, "size": (16, 32), "colors": [(205, 200, 195)],
             "mode": "add", "alpha": 0.5, "shape": "streak", "sway": (0, 0)},
    "snow": {"n": 170, "vy": (0.05, 0.12), "vx": 0.02, "size": (1.2, 3.4), "colors": [(250, 250, 250)],
             "mode": "add", "alpha": 0.85, "shape": "dot", "sway": (6, 18)},
    "petals": {"n": 46, "vy": (0.06, 0.13), "vx": 0.03, "size": (4, 8), "shape": "petal", "sway": (18, 40),
               "colors": [(190, 170, 250), (210, 190, 255), (175, 150, 235)], "mode": "over", "alpha": 0.92},
    "leaves": {"n": 34, "vy": (0.07, 0.15), "vx": 0.05, "size": (6, 11), "shape": "petal", "sway": (20, 45),
               "colors": [(40, 120, 210), (30, 90, 160), (60, 150, 120), (30, 70, 140)], "mode": "over", "alpha": 0.95},
    "embers": {"n": 70, "vy": (-0.2, -0.08), "vx": 0.03, "size": (1.0, 2.6), "colors": [(40, 150, 255), (30, 110, 255)],
               "mode": "add", "alpha": 1.0, "shape": "glow", "sway": (4, 14), "flicker": True},
    "sparks": {"n": 40, "vy": (-0.5, -0.25), "vx": 0.12, "size": (5, 12), "colors": [(140, 230, 255)],
               "mode": "add", "alpha": 1.0, "shape": "streak", "sway": (0, 0), "life": (0.5, 1.1)},
    "fireflies": {"n": 28, "vy": (-0.01, 0.01), "vx": 0.01, "size": (1.6, 2.8), "colors": [(80, 240, 200)],
                  "mode": "add", "alpha": 1.0, "shape": "glow", "sway": (30, 70), "flicker": True, "region": (0.3, 1.0)},
    "dust": {"n": 90, "vy": (-0.015, 0.015), "vx": 0.012, "size": (0.8, 2.0), "colors": [(200, 225, 240)],
             "mode": "add", "alpha": 0.4, "shape": "dot", "sway": (5, 20), "flicker": True},
    "stars": {"n": 120, "vy": (0.0, 0.0), "vx": 0.0, "size": (0.8, 1.7), "colors": [(255, 245, 235)],
              "mode": "add", "alpha": 0.9, "shape": "dot", "sway": (0, 0), "flicker": True, "region": (0.0, 0.5)},
    "bubbles": {"n": 40, "vy": (-0.14, -0.06), "vx": 0.0, "size": (3, 9), "colors": [(235, 225, 205)],
                "mode": "over", "alpha": 0.6, "shape": "ring", "sway": (6, 16)},
}


class ParticleEffect:
    def __init__(self, kind: str, W: int, H: int, seed: int, density: float, intensity: float):
        self.kind, self.W, self.H = kind, W, H
        self.cfg = cfg = PARTICLES[kind]
        rng = np.random.default_rng(seed)
        scale = (W * H / (1280 * 720)) ** 0.5
        n = max(4, int(cfg["n"] * density * scale))
        self.n = n
        self.u = rng.random(n)  # start positions, fractions of the wrapped field
        self.v = rng.random(n)
        lo, hi = cfg["vy"]
        self.vy = (lo + (hi - lo) * rng.random(n)) * H * (0.75 + 0.25 * intensity)
        self.vx = cfg["vx"] * H * (rng.random(n) - 0.3)
        slo, shi = cfg["size"]
        self.size = (slo + (shi - slo) * rng.random(n)) * scale
        wlo, whi = cfg["sway"]
        self.sway = (wlo + (whi - wlo) * rng.random(n)) * scale
        self.freq = 0.15 + 0.35 * rng.random(n)
        self.phase = rng.random(n) * 2 * math.pi
        self.color_idx = rng.integers(0, len(cfg["colors"]), n)
        self.spin = (rng.random(n) - 0.5) * 240
        lif = cfg.get("life")
        self.life = (lif[0] + (lif[1] - lif[0]) * rng.random(n)) if lif else None
        r0, r1 = cfg.get("region", (0.0, 1.0))
        self.region = (r0 * H, r1 * H)

    def positions(self, t: float) -> tuple[np.ndarray, np.ndarray]:
        W, H, m = self.W, self.H, 60.0
        if self.life is not None:  # short-lived sparks re-spawn from the bottom
            age = (t + self.phase / (2 * math.pi) * self.life) % self.life
            x = self.u * W + self.vx * age
            y = H * (0.75 + 0.25 * self.v) + self.vy * age + 0.5 * 0.6 * H * age ** 2
            return x, y
        x = (self.u * (W + 2 * m) + self.vx * t + self.sway * np.sin(2 * math.pi * self.freq * t + self.phase)) \
            % (W + 2 * m) - m
        r0, r1 = self.region
        span = r1 - r0 + 2 * m
        y = (self.v * span + self.vy * t) % span - m + r0
        return x, y

    def apply(self, frame: np.ndarray, t: float) -> np.ndarray:
        cfg = self.cfg
        xs, ys = self.positions(t)
        shape, colors = cfg["shape"], cfg["colors"]
        layer = np.zeros_like(frame) if cfg["mode"] == "add" else frame.copy()
        for i in range(self.n):
            x, y = float(xs[i]), float(ys[i])
            if x < -40 or x > self.W + 40 or y < -40 or y > self.H + 40:
                continue
            col = colors[int(self.color_idx[i])]
            s = float(self.size[i])
            if cfg.get("flicker"):
                f = 0.55 + 0.45 * math.sin(2 * math.pi * (0.6 + self.freq[i]) * t * 2 + self.phase[i])
                col = tuple(int(c * f) for c in col)
            if shape == "streak":
                dx = float(self.vx[i]) / max(abs(float(self.vy[i])), 1e-3) * s
                dy = s if self.vy[i] > 0 else -s
                cv2.line(layer, (int(x), int(y)), (int(x - dx), int(y - dy)), col, 1, cv2.LINE_AA)
            elif shape == "dot":
                cv2.circle(layer, (int(x), int(y)), max(1, int(round(s))), col, -1, cv2.LINE_AA)
            elif shape == "glow":
                dim = tuple(int(c * 0.28) for c in col)
                cv2.circle(layer, (int(x), int(y)), max(2, int(s * 3.2)), dim, -1, cv2.LINE_AA)
                cv2.circle(layer, (int(x), int(y)), max(1, int(round(s))), col, -1, cv2.LINE_AA)
            elif shape == "petal":
                ang = float(self.spin[i]) * t + math.degrees(self.phase[i])
                axes = (max(1, int(s)), max(1, int(s * 0.5 * (0.6 + 0.4 * abs(math.sin(ang / 40))))))
                cv2.ellipse(layer, (int(x), int(y)), axes, ang, 0, 360, col, -1, cv2.LINE_AA)
            elif shape == "ring":
                cv2.circle(layer, (int(x), int(y)), max(2, int(s)), col, 1, cv2.LINE_AA)
        a = float(cfg["alpha"])
        if cfg["mode"] == "add":
            return cv2.addWeighted(frame, 1.0, layer, a, 0) if a < 1 else cv2.add(frame, layer)
        return cv2.addWeighted(layer, a, frame, 1 - a, 0)


# ------------------------------------------------------------------ full-frame effects

def _smooth_noise(w: int, h: int, rng: np.random.Generator, octaves: int = 4) -> np.ndarray:
    out = np.zeros((h, w), np.float32)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        cw, ch = max(2, w // (32 >> o)), max(2, h // (32 >> o))
        out += amp * cv2.resize(rng.random((ch, cw)).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
        total += amp
        amp *= 0.5
    out /= total
    return np.clip((out - out.min()) / max(float(out.max() - out.min()), 1e-6), 0, 1)


class FogEffect:
    def __init__(self, W: int, H: int, seed: int, density: float, intensity: float):
        rng = np.random.default_rng(seed)
        self.W, self.H = W, H
        self.small = (max(8, W // 4), max(8, H // 4))
        self.tex = _smooth_noise(self.small[0] * 2, self.small[1], rng)
        grad = np.linspace(0.35, 1.0, self.small[1], dtype=np.float32)[:, None]
        self.grad = grad
        self.amount = 0.42 * density
        self.speed = 0.012 * intensity  # texture widths per second

    def apply(self, frame: np.ndarray, t: float) -> np.ndarray:
        sw, sh = self.small
        off = int((t * self.speed * sw * 2) % sw)
        a = self.tex[:, off:off + sw] * self.grad * self.amount
        a = cv2.resize(a, (self.W, self.H), interpolation=cv2.INTER_LINEAR)[:, :, None]
        fog = np.array([215, 212, 205], np.float32)
        return (frame.astype(np.float32) * (1 - a) + fog * a).astype(np.uint8)


class LightRaysEffect:
    def __init__(self, W: int, H: int, seed: int, density: float, intensity: float):
        rng = np.random.default_rng(seed)
        self.W, self.H = W, H
        src = (W * (0.15 + 0.7 * rng.random()), -0.25 * H)
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        ang = np.arctan2(yy - src[1], xx - src[0])
        rays = np.zeros_like(ang)
        for _ in range(7):
            c, w = rng.uniform(0.3, 2.8), rng.uniform(0.02, 0.07)
            rays += np.exp(-((ang - c) / w) ** 2) * rng.uniform(0.4, 1.0)
        dist = np.sqrt((xx - src[0]) ** 2 + (yy - src[1]) ** 2) / (1.3 * max(W, H))
        rays *= np.clip(1.0 - dist, 0, 1)
        rays = cv2.GaussianBlur(rays, (0, 0), max(W, H) / 150)
        self.mask = (rays / max(float(rays.max()), 1e-6))[:, :, None]
        self.color = np.array([170, 225, 255], np.float32)  # warm light, BGR
        self.amount = 0.33 * density * (0.7 + 0.3 * intensity)

    def apply(self, frame: np.ndarray, t: float) -> np.ndarray:
        k = self.amount * (0.85 + 0.15 * math.sin(2 * math.pi * 0.17 * t))
        add = (self.mask * self.color * k).astype(np.uint8)
        return cv2.add(frame, add)


class FireGlowEffect:
    def __init__(self, W: int, H: int, seed: int, density: float, intensity: float):
        self.seed = seed
        grad = np.linspace(0.0, 1.0, H, dtype=np.float32) ** 1.8
        self.mask = np.repeat(grad[:, None], W, axis=1)[:, :, None]
        self.color = np.array([30, 110, 255], np.float32)
        self.amount = 0.35 * density

    def apply(self, frame: np.ndarray, t: float) -> np.ndarray:
        s = self.seed * 0.1
        flick = 0.72 + 0.16 * math.sin(2 * math.pi * 3.1 * t + s) + 0.12 * math.sin(2 * math.pi * 7.3 * t + 2 * s)
        add = (self.mask * self.color * self.amount * flick).astype(np.uint8)
        return cv2.add(frame, add)


class LightningEffect:
    def __init__(self, duration: float, seed: int):
        rng = np.random.default_rng(seed)
        n = 1 if duration < 6 else 2
        self.times = sorted(float(rng.uniform(0.15, 0.85) * duration) for _ in range(n))

    def flash(self, t: float) -> float:
        f = 0.0
        for t0 in self.times:
            d = t - t0
            if 0 <= d < 0.45:
                f = max(f, math.exp(-d * 14) + (0.6 * math.exp(-(d - 0.16) * 18) if d >= 0.16 else 0.0))
        return min(1.0, f)

    def apply(self, frame: np.ndarray, t: float) -> np.ndarray:
        f = self.flash(t)
        if f < 0.01:
            return frame
        white = np.full_like(frame, (255, 240, 225))
        return cv2.addWeighted(frame, 1 - 0.62 * f, white, 0.62 * f, 0)


def build_effect(kind: str, W: int, H: int, duration: float, seed: int, density: float, intensity: float):
    if kind in PARTICLES:
        return ParticleEffect(kind, W, H, seed, density, intensity)
    if kind == "fog":
        return FogEffect(W, H, seed, density, intensity)
    if kind == "light_rays":
        return LightRaysEffect(W, H, seed, density, intensity)
    if kind == "fire_glow":
        return FireGlowEffect(W, H, seed, density, intensity)
    if kind == "lightning":
        return LightningEffect(duration, seed)
    raise ValueError(f"unknown effect {kind}")


# ------------------------------------------------------------------ grade

# (B, G, R gains), gamma (>1 darkens), saturation, vignette strength
TIME_GRADE = {
    "day": ((1.0, 1.0, 1.0), 1.0, 1.0, 0.0),
    "dawn": ((0.92, 0.98, 1.07), 0.97, 1.02, 0.1),
    "dusk": ((0.80, 0.90, 1.08), 1.05, 1.0, 0.2),
    "night": ((0.98, 0.72, 0.58), 1.22, 0.72, 0.35),
}
MOOD_GRADE = {
    "calm": ((1.0, 1.0, 1.0), 1.0, 1.0, 0.0),
    "joyful": ((0.97, 1.0, 1.04), 0.96, 1.12, 0.0),
    "tense": ((1.0, 0.98, 0.98), 1.06, 0.9, 0.3),
    "sad": ((1.06, 0.98, 0.92), 1.05, 0.72, 0.2),
    "mysterious": ((1.05, 1.0, 0.9), 1.1, 0.85, 0.35),
    "epic": ((0.95, 1.0, 1.06), 1.0, 1.08, 0.2),
    "romantic": ((0.98, 0.96, 1.06), 0.97, 1.05, 0.1),
    "scary": ((1.0, 1.02, 0.9), 1.18, 0.6, 0.45),
}


class Grade:
    """Colour grade for a time of day and a mood. ``brightness`` is the background's mean (0-255):
    a place already painted dark is darkened less, so night art does not turn black."""

    def __init__(self, W: int, H: int, time_of_day: str, mood: str, brightness: float = 130.0):
        tg = TIME_GRADE.get(time_of_day, TIME_GRADE["day"])
        mg = MOOD_GRADE.get(mood, MOOD_GRADE["calm"])
        gains = [tg[0][c] * mg[0][c] for c in range(3)]
        gamma = tg[1] * mg[1]
        if gamma > 1.0:
            room = float(np.clip((brightness - 60.0) / 70.0, 0.0, 1.0))  # 0: already dark, 1: bright daylight
            gamma = 1.0 + (gamma - 1.0) * room
            gains = [1.0 + (g - 1.0) * (0.5 + 0.5 * room) for g in gains]
        self.sat = tg[2] * mg[2]
        vig = min(0.6, tg[3] + mg[3])
        x = np.arange(256, dtype=np.float32) / 255.0
        self.luts = [np.clip(255.0 * (x ** gamma) * g, 0, 255).astype(np.uint8) for g in gains]
        self.identity = all(abs(g - 1) < 1e-3 for g in gains) and abs(gamma - 1) < 1e-3
        self.vignette = None
        if vig > 0.01:
            yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
            r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / math.sqrt(2)
            v = 1.0 - vig * np.clip((r - 0.35) / 0.65, 0, 1) ** 1.6
            self.vignette = (np.repeat(v[:, :, None], 3, axis=2) * 255).astype(np.uint8)

    def apply(self, frame: np.ndarray) -> np.ndarray:
        if not self.identity:
            frame = cv2.merge([cv2.LUT(ch, lut) for ch, lut in zip(cv2.split(frame), self.luts)])
        if abs(self.sat - 1.0) > 0.01:
            gray = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
            frame = cv2.addWeighted(frame, self.sat, gray, 1 - self.sat, 0)
        if self.vignette is not None:
            frame = cv2.multiply(frame, self.vignette, scale=1 / 255)
        return frame
