"""2.5D compositor: renders one animated scene from an animation spec into a video clip.

A frame is built in four passes, all on the CPU with NumPy/OpenCV:
1. Background: one remap of the background picture. The camera (pan, zoom, cuts, handheld drift)
   and the depth parallax are folded into the same sampling map, so near parts of the picture
   slide and grow faster than far parts.
2. Characters: transparent cut-outs placed in world space (so they move with the camera), each
   with a soft ground shadow, an optional glow and its motion preset (walk, leap, bow, ...).
3. Effects: particles, fog, light rays, firelight, lightning.
4. Grade: time of day and mood.

Frames are piped as raw BGR into FFmpeg, which writes the same intermediate format as the
Ken Burns renderer, so the rest of the pipeline (captions, timeline, assembly) is unchanged.
"""
from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from backend.services.animation.effects import Grade, build_effect
from backend.services.animation.motion import camera_at, pose_at
from backend.utils.errors import RenderError

MARGIN = 1.04          # the background covers the frame with 4% to spare at zoom 1
ZOOM_PARALLAX = 0.55   # how much faster near layers grow during a push-in
MAX_ZOOM = 2.0


def load_depth(path: str | Path | None, size: tuple[int, int]) -> np.ndarray | None:
    """Depth map as float32 in 0..1 (1 = nearest), resized to `size` (w, h) and softened."""
    if not path or not Path(path).exists():
        return None
    raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if raw is None:
        return None
    if raw.ndim == 3:
        raw = raw[:, :, 0]
    d = raw.astype(np.float32) / (65535.0 if raw.dtype == np.uint16 else 255.0)
    d = cv2.resize(d, size, interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(d, (0, 0), max(1.0, size[0] / 400))


def load_rgba(path: str | Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise RenderError(f"Cannot read character image {Path(path).name}")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    return img


class _Character:
    def __init__(self, data: dict[str, Any], bg_mean: np.ndarray, max_px_height: float, index: int):
        sprite = load_rgba(data["image"])
        h, w = sprite.shape[:2]
        # pre-shrink large art once, so per-frame warps never downsample by much (no aliasing)
        target = max(64, int(max_px_height * 1.15))
        if h > target:
            sprite = cv2.resize(sprite, (max(1, int(w * target / h)), target), interpolation=cv2.INTER_AREA)
        # nudge the character's colours toward the scene's light so it sits in the picture
        tint = 0.86 + 0.14 * bg_mean / max(float(bg_mean.mean()), 1.0)
        rgb = np.clip(sprite[:, :, :3].astype(np.float32) * tint[None, None, :], 0, 255).astype(np.uint8)
        self.sprite = np.dstack([rgb, sprite[:, :, 3]])
        a = sprite[:, :, 3].astype(np.float32) / 255.0
        glow = cv2.GaussianBlur(a, (0, 0), max(2.0, self.sprite.shape[0] / 25))
        color = np.array([140, 225, 255], np.float32)  # warm golden glow, BGR
        self.glow = np.clip(glow[:, :, None] * color * 1.6, 0, 255).astype(np.uint8)
        self.data = data
        self.phase = index * 1.7
        self.h, self.w = self.sprite.shape[:2]

    @property
    def depth(self) -> float:
        return float(self.data.get("depth", 0.8))


def _shadow_sprite() -> np.ndarray:
    s = np.zeros((60, 240), np.float32)
    cv2.ellipse(s, (120, 30), (100, 16), 0, 0, 360, 1.0, -1, cv2.LINE_AA)
    return cv2.GaussianBlur(s, (0, 0), 7)


class SceneCompositor:
    def __init__(self, spec: dict[str, Any]):
        self.spec = spec
        self.W, self.H = (int(v) for v in spec["size"])
        self.fps = int(spec["fps"])
        self.duration = float(spec["duration"])
        self.intensity = float(spec.get("intensity", 1.0))
        self.segments = spec["camera"]
        self.drift = float(spec.get("drift", 0.0))
        self.seed = int(spec.get("seed", 0))

        bg_path = spec["background"]["image"]
        bg = cv2.imread(str(bg_path), cv2.IMREAD_COLOR)
        if bg is None:
            raise RenderError(f"Cannot read the scene background {Path(bg_path).name}")
        bh, bw = bg.shape[:2]
        s0 = max(self.W / bw, self.H / bh) * MARGIN
        # work at 1 frame pixel = 1 background pixel at zoom 1, so remap samples close to 1:1
        self.bw, self.bh = max(self.W, int(round(bw * s0))), max(self.H, int(round(bh * s0)))
        interp = cv2.INTER_AREA if s0 < 1 else cv2.INTER_CUBIC
        self.bg = cv2.resize(bg, (self.bw, self.bh), interpolation=interp)
        self.bg_blur: dict[float, np.ndarray] = {}
        for seg in self.segments:
            b = float(seg.get("blur", 0.0))
            if b > 0 and b not in self.bg_blur:
                self.bg_blur[b] = cv2.GaussianBlur(self.bg, (0, 0), b * self.W / 1280)
        self.depth = load_depth(spec["background"].get("depth"), (self.bw, self.bh))
        self.U = (np.arange(self.W, dtype=np.float32) - self.W / 2)[None, :]
        self.V = (np.arange(self.H, dtype=np.float32) - self.H / 2)[:, None]

        bg_mean = self.bg.reshape(-1, 3).mean(axis=0).astype(np.float32)
        max_zoom = max(max(seg["a"][2], seg["b"][2]) for seg in self.segments)
        chars = []
        for i, c in enumerate(spec.get("characters", [])):
            px_h = float(c["height"]) * self.bh * max_zoom * (1 + ZOOM_PARALLAX * 0.3)
            chars.append(_Character(c, bg_mean, px_h, i))
        self.characters = sorted(chars, key=lambda c: c.depth)  # far first
        self.shadow = _shadow_sprite()
        self.effects = [build_effect(e["preset"], self.W, self.H, self.duration, int(e.get("seed", self.seed + i)),
                                     float(e.get("density", 1.0)), self.intensity)
                        for i, e in enumerate(spec.get("effects", []))]
        grade = spec.get("grade") or {}
        self.grade = Grade(self.W, self.H, grade.get("time", "day"), grade.get("mood", "calm"),
                           brightness=float(bg_mean.mean()))

    # ------------------------------------------------------------------ helpers
    def _view(self, t: float):
        cam = camera_at(self.segments, t, self.drift, self.seed)
        s = min(MAX_ZOOM, max(1.0, cam.zoom))
        hw, hh = self.W / (2 * s), self.H / (2 * s)
        cx = min(max(cam.cx * self.bw, hw), self.bw - hw) if self.bw > 2 * hw else self.bw / 2
        cy = min(max(cam.cy * self.bh, hh), self.bh - hh) if self.bh > 2 * hh else self.bh / 2
        z_ref = self.segments[cam.segment]["a"][2]
        return cam, s, cx, cy, z_ref

    def _background(self, cam, s: float, cx: float, cy: float, z_ref: float) -> np.ndarray:
        src = self.bg_blur.get(cam.blur, self.bg) if cam.blur > 0 else self.bg
        px_bg, py_bg = cam.px * self.W / s, cam.py * self.H / s
        if self.depth is None:
            mx = np.broadcast_to(cx + self.U / s, (self.H, self.W)).astype(np.float32)
            my = np.broadcast_to(cy + self.V / s, (self.H, self.W)).astype(np.float32)
            # without depth, parallax degrades to a plain shift
            mx = mx - px_bg * 0.3
            my = my - py_bg * 0.3
        else:
            mx0 = np.broadcast_to(cx + self.U / s, (self.H, self.W)).astype(np.float32)
            my0 = np.broadcast_to(cy + self.V / s, (self.H, self.W)).astype(np.float32)
            d = cv2.remap(self.depth, mx0, my0, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT) * 2.0 - 1.0
            zp = 1.0 + ZOOM_PARALLAX * d * (s - z_ref)
            mx = (cx + self.U / (s * zp) - d * px_bg).astype(np.float32)
            my = (cy + self.V / (s * zp) - d * py_bg).astype(np.float32)
        return cv2.remap(src, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

    def _draw_character(self, frame: np.ndarray, ch: _Character, t: float, cam, s: float, cx: float,
                        cy: float, z_ref: float) -> None:
        data = ch.data
        pose = pose_at(data.get("actions", []), t, self.intensity, ch.phase)
        if pose.alpha <= 0.01:
            return
        d = ch.depth * 2.0 - 1.0
        sc = s * (1.0 + ZOOM_PARALLAX * d * (s - z_ref))
        xw = (float(data["x"]) + pose.dx) * self.bw
        gy = float(data["ground"]) * self.bh
        u = self.W / 2 + (xw - cx) * sc + d * cam.px * self.W
        v = self.H / 2 + (gy - cy) * sc + d * cam.py * self.H
        px_h = float(data["height"]) * self.bh * sc
        k = px_h / ch.h
        facing = pose.facing or int(data.get("facing", 1)) or 1
        kx = k * pose.sx * facing
        ky = k * pose.sy
        lift = pose.dy * px_h
        # shadow on the ground, smaller and lighter while airborne
        air = min(1.0, -lift / max(px_h * 0.35, 1.0)) if lift < 0 else 0.0
        self._draw_shadow(frame, u, v, ch.w * abs(k) * 0.62 * (1 - 0.4 * air), 0.42 * pose.alpha * (1 - 0.6 * air))
        # sprite: anchor at the feet (bottom centre), rotate around it
        a = math.radians(pose.rot)
        ca, sa = math.cos(a), math.sin(a)
        ax, ay = ch.w / 2.0, float(ch.h)
        M = np.array([[kx * ca, -ky * sa, 0.0], [kx * sa, ky * ca, 0.0]], np.float32)
        M[0, 2] = u - (M[0, 0] * ax + M[0, 1] * ay)
        M[1, 2] = v + lift - (M[1, 0] * ax + M[1, 1] * ay)
        corners = np.array([[0, 0, 1], [ch.w, 0, 1], [0, ch.h, 1], [ch.w, ch.h, 1]], np.float32) @ M.T
        pad = 4 + int(ch.h * abs(k) * 0.08)
        x0 = max(0, int(math.floor(corners[:, 0].min())) - pad)
        y0 = max(0, int(math.floor(corners[:, 1].min())) - pad)
        x1 = min(self.W, int(math.ceil(corners[:, 0].max())) + pad)
        y1 = min(self.H, int(math.ceil(corners[:, 1].max())) + pad)
        if x1 <= x0 or y1 <= y0:
            return
        Mr = M.copy()
        Mr[0, 2] -= x0
        Mr[1, 2] -= y0
        size = (x1 - x0, y1 - y0)
        roi = frame[y0:y1, x0:x1]
        glow = max(pose.glow, 0.35 if data.get("glow") else 0.0)
        if glow > 0.01:
            g = cv2.warpAffine(ch.glow, Mr, size, flags=cv2.INTER_LINEAR, borderValue=0)
            roi[:] = cv2.addWeighted(roi, 1.0, g, glow * pose.alpha, 0)
        spr = cv2.warpAffine(ch.sprite, Mr, size, flags=cv2.INTER_LINEAR, borderValue=0)
        alpha = spr[:, :, 3:4].astype(np.float32) * (pose.alpha / 255.0)
        roi[:] = (roi.astype(np.float32) * (1 - alpha) + spr[:, :, :3].astype(np.float32) * alpha).astype(np.uint8)

    def _draw_shadow(self, frame: np.ndarray, u: float, v: float, width: float, opacity: float) -> None:
        if width < 4 or opacity <= 0.01:
            return
        sh = self.shadow
        k = width / sh.shape[1]
        w, h = max(2, int(sh.shape[1] * k)), max(2, int(sh.shape[0] * k))
        x0, y0 = int(u - w / 2), int(v - h / 2)
        xa, ya, xb, yb = max(0, x0), max(0, y0), min(self.W, x0 + w), min(self.H, y0 + h)
        if xb <= xa or yb <= ya:
            return
        m = cv2.resize(sh, (w, h), interpolation=cv2.INTER_LINEAR)[ya - y0:yb - y0, xa - x0:xb - x0]
        roi = frame[ya:yb, xa:xb]
        roi[:] = (roi.astype(np.float32) * (1 - opacity * m[:, :, None])).astype(np.uint8)

    # ------------------------------------------------------------------ public
    def frame(self, t: float) -> np.ndarray:
        cam, s, cx, cy, z_ref = self._view(t)
        out = self._background(cam, s, cx, cy, z_ref)
        for ch in self.characters:
            self._draw_character(out, ch, t, cam, s, cx, cy, z_ref)
        for eff in self.effects:
            out = eff.apply(out, t)
        return self.grade.apply(out)

    @property
    def n_frames(self) -> int:
        return max(1, int(round(self.duration * self.fps)))


def render_scene(spec: dict[str, Any], out_path: Path, ffmpeg_bin: str, threads: int = 4,
                 progress: Callable[[float], None] | None = None,
                 check: Callable[[], None] | None = None) -> Path:
    """Render a spec to an H.264 intermediate clip (no audio)."""
    comp = SceneCompositor(spec)
    W, H, fps = comp.W, comp.H, comp.fps
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.stem + ".part.mp4")
    cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-preset", "ultrafast",
           "-crf", "16", "-pix_fmt", "yuv420p", "-threads", str(threads), str(tmp)]
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err)
        try:
            n = comp.n_frames
            for i in range(n):
                if check is not None and i % 15 == 0:
                    check()
                assert proc.stdin is not None
                proc.stdin.write(comp.frame(i / fps).tobytes())
                if progress is not None and i % 30 == 0:
                    progress(i / n)
            assert proc.stdin is not None
            proc.stdin.close()
            rc = proc.wait(timeout=300)
        except BrokenPipeError:
            rc = proc.wait(timeout=30)
        except BaseException:
            proc.kill()
            proc.wait()
            tmp.unlink(missing_ok=True)
            raise
        if rc != 0:
            err.seek(0)
            tmp.unlink(missing_ok=True)
            raise RenderError("Animated scene encoding failed", detail=err.read().decode("utf-8", "replace")[-800:])
    tmp.replace(out_path)
    return out_path
