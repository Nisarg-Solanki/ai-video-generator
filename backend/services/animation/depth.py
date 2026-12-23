"""Depth maps for parallax: Depth Anything V2 Small (ONNX, Apache-2.0) on the CPU.

The map marks which parts of a picture are near (1.0) and far (0.0); the compositor uses it to
move near parts faster than far ones when the camera moves. Maps are cached by image content,
so a background shared by several scenes is analysed once. Without the model a simple
"bottom is near" gradient is used, which still gives believable parallax for most landscapes.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path

import cv2
import numpy as np

from backend.config import get_settings

log = logging.getLogger(__name__)
_session = None
_lock = threading.Lock()
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
INPUT = 518  # the model's native resolution; sides must be multiples of 14
DEPTH_VERSION = 2  # bump when the stored maps change


def model_path() -> Path:
    return get_settings().models_dir / "depth" / "onnx" / "model.onnx"


def available() -> bool:
    if not model_path().exists():
        return False
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def _get_session():
    global _session
    with _lock:
        if _session is None:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4
            _session = ort.InferenceSession(str(model_path()), opts, providers=["CPUExecutionProvider"])
        return _session


def _multiple_of_14(x: float) -> int:
    return max(14, int(round(x / 14)) * 14)


def estimate(image_bgr: np.ndarray) -> np.ndarray:
    """Depth as float32 0..1 (1 = near), same size as the image."""
    h, w = image_bgr.shape[:2]
    if not available():
        return gradient_depth(w, h)
    scale = INPUT / min(h, w)
    nh, nw = _multiple_of_14(h * scale), _multiple_of_14(w * scale)
    rgb = cv2.cvtColor(cv2.resize(image_bgr, (nw, nh), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB)
    x = ((rgb.astype(np.float32) / 255.0 - MEAN) / STD).transpose(2, 0, 1)[None]
    sess = _get_session()
    out = sess.run(None, {sess.get_inputs()[0].name: x})[0]
    d = np.squeeze(out).astype(np.float32)
    lo, hi = np.percentile(d, 2), np.percentile(d, 98)
    d = np.clip((d - lo) / max(float(hi - lo), 1e-6), 0, 1)
    # linear, not cubic: cubic overshoots at sharp depth edges and the 16-bit PNG would wrap around
    return np.clip(cv2.resize(d, (w, h), interpolation=cv2.INTER_LINEAR), 0.0, 1.0)


def gradient_depth(w: int, h: int) -> np.ndarray:
    g = np.linspace(0.0, 1.0, h, dtype=np.float32) ** 1.5
    return np.repeat(g[:, None], w, axis=1)


def depth_for(image_path: str | Path) -> Path:
    """Path of a cached 16-bit depth PNG for an image (computed on first use)."""
    p = Path(image_path)
    digest = hashlib.sha1(p.read_bytes()).hexdigest()[:20]
    kind = "dav2s" if available() else "grad"
    out = get_settings().cache_dir / "depth" / f"{digest}_{kind}_v{DEPTH_VERSION}.png"
    if out.exists():
        return out
    img = cv2.imread(str(p), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read {p.name}")
    d = estimate(img)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part.png")
    cv2.imwrite(str(tmp), (np.clip(d, 0.0, 1.0) * 65535).round().astype(np.uint16))
    tmp.replace(out)
    return out


def depth_at(depth_png: str | Path | None, x: float, y: float, default: float = 0.8) -> float:
    """Depth at a point given as fractions of the image (used to stand characters on the ground)."""
    if not depth_png or not Path(depth_png).exists():
        return default
    d = cv2.imread(str(depth_png), cv2.IMREAD_UNCHANGED)
    if d is None:
        return default
    h, w = d.shape[:2]
    xi, yi = min(w - 1, max(0, int(x * w))), min(h - 1, max(0, int(y * h)))
    patch = d[max(0, yi - 4):yi + 5, max(0, xi - 4):xi + 5].astype(np.float32)
    return float(patch.mean() / (65535.0 if d.dtype == np.uint16 else 255.0))
