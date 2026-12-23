"""Cut a character out of its picture, giving a transparent PNG the compositor can move around.

Characters are generated on a plain background, which makes this reliable. Two methods:
1. Apple Vision's foreground mask (macOS 14+, built into the OS, runs on the Neural Engine).
2. A colour key from the border colour, used when Vision is unavailable or returns nothing.

The image model sometimes adds a second object anyway (a whale drawn next to a lighthouse), so
only the main subject is kept: the largest, most central shape plus anything touching it.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)


def vision_available() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        import Vision
        return hasattr(Vision, "VNGenerateForegroundInstanceMaskRequest")
    except ImportError:
        return False


def _vision_mask(path: Path) -> np.ndarray | None:
    """Foreground mask in 0..1 from Apple Vision, or None."""
    import Quartz
    import Vision
    from Foundation import NSURL

    url = NSURL.fileURLWithPath_(str(path))
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, None)
    request = Vision.VNGenerateForegroundInstanceMaskRequest.alloc().init()
    ok, err = handler.performRequests_error_([request], None)
    if not ok or not request.results():
        return None
    obs = request.results()[0]
    buf, err = obs.generateScaledMaskForImageForInstances_fromRequestHandler_error_(obs.allInstances(), handler, None)
    if buf is None:
        return None
    Quartz.CVPixelBufferLockBaseAddress(buf, 0)
    try:
        w, h = Quartz.CVPixelBufferGetWidth(buf), Quartz.CVPixelBufferGetHeight(buf)
        bpr = Quartz.CVPixelBufferGetBytesPerRow(buf)
        base = Quartz.CVPixelBufferGetBaseAddress(buf)
        raw = np.frombuffer(base.as_buffer(h * bpr), dtype=np.float32)
        mask = raw.reshape(h, bpr // 4)[:, :w].copy()
    finally:
        Quartz.CVPixelBufferUnlockBaseAddress(buf, 0)
    return np.clip(mask, 0, 1)


def _key_mask(img: np.ndarray) -> np.ndarray:
    """Foreground mask by removing the border-connected region close to the border colour."""
    h, w = img.shape[:2]
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    border = np.concatenate([lab[:4].reshape(-1, 3), lab[-4:].reshape(-1, 3),
                             lab[:, :4].reshape(-1, 3), lab[:, -4:].reshape(-1, 3)])
    bgc = np.median(border, axis=0)
    dist = np.linalg.norm(lab - bgc, axis=2)
    spread = float(np.percentile(np.linalg.norm(border - bgc, axis=1), 95))
    bgish = (dist < max(12.0, spread * 1.6)).astype(np.uint8)
    # keep only background that touches the border (holes inside the character stay opaque)
    n, labels = cv2.connectedComponents(bgish, connectivity=4)
    edge_labels = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])))
    edge_labels.discard(0)
    bg = np.isin(labels, list(edge_labels))
    fg = (~bg).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return cv2.GaussianBlur(fg.astype(np.float32), (0, 0), 1.0)


def main_subject(mask: np.ndarray) -> np.ndarray:
    """Keep the largest, most central shape and anything touching it or lying inside its box;
    drop separate objects and specks. Soft edges of kept shapes are preserved."""
    h, w = mask.shape[:2]
    n, labels, stats, centroids = cv2.connectedComponentsWithStats((mask > 0.5).astype(np.uint8), connectivity=8)
    if n <= 2:
        return mask
    half_diag = float(np.hypot(w / 2, h / 2))
    scores = [stats[i, cv2.CC_STAT_AREA] * (1.0 - 0.5 * np.hypot(*(centroids[i] - (w / 2, h / 2))) / half_diag)
              for i in range(1, n)]
    best = 1 + int(np.argmax(scores))
    reach = max(3, int(0.015 * max(h, w)))
    near = cv2.dilate((labels == best).astype(np.uint8), np.ones((2 * reach + 1, 2 * reach + 1), np.uint8)) > 0
    bx, by, bw, bh = stats[best, :4]
    keep = np.zeros(n, bool)
    keep[best] = True
    touching = np.unique(labels[near])
    keep[touching[touching > 0]] = True
    for i in range(1, n):
        cx, cy = centroids[i]
        if bx <= cx <= bx + bw and by <= cy <= by + bh and stats[i, cv2.CC_STAT_AREA] < stats[best, cv2.CC_STAT_AREA]:
            keep[i] = True
    kept = cv2.dilate(keep[labels].astype(np.uint8), np.ones((5, 5), np.uint8))
    return mask * kept.astype(mask.dtype)


def cut_out(src: Path, dest: Path) -> tuple[Path, str, float]:
    """Write a trimmed RGBA PNG of the main subject. Returns (path, method, coverage), where
    coverage is the share of the trimmed box that is opaque (a sanity check for the caller)."""
    img = cv2.imread(str(src), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read {src.name}")
    mask, method = None, "key"
    if vision_available():
        try:
            mask = _vision_mask(src)
            method = "vision"
        except Exception as exc:  # Vision errors are rare; fall back rather than fail the video
            log.warning("Vision cut-out failed for %s: %s", src.name, exc)
            mask = None
        if mask is not None and float((mask > 0.5).mean()) < 0.01:
            mask = None
    if mask is None:
        mask, method = _key_mask(img), "key"
    if mask.shape[:2] != img.shape[:2]:
        mask = cv2.resize(mask, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)
    mask = main_subject(mask.astype(np.float32))
    alpha = (np.clip(mask, 0, 1) * 255).astype(np.uint8)
    ys, xs = np.where(alpha > 16)
    if len(xs) == 0:
        raise ValueError("no subject found in the picture")
    pad = int(0.02 * max(img.shape[:2]))
    x0, x1 = max(0, xs.min() - pad), min(img.shape[1], xs.max() + pad + 1)
    y0, y1 = max(0, ys.min() - pad), ys.max() + 1  # feet sit exactly on the bottom edge
    rgba = np.dstack([img, alpha])[y0:y1, x0:x1]
    coverage = float((rgba[:, :, 3] > 128).mean())
    dest.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(dest), rgba)
    return dest, method, coverage
