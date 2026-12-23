"""Deterministic offline image generator for tests: draws simple shapes, needs no model.

Characters are a figure on a plain grey background (so the cut-out path is exercised);
places are a sky-and-hills landscape whose colours depend on the seed.
"""
from __future__ import annotations

from typing import Callable

import cv2
import numpy as np

from backend.providers.image.base import ImageGenProvider, ImageProgress, ImageRequest, ImageResult
from backend.providers.llm.base import ProviderHealth


class MockImageProvider(ImageGenProvider):
    name = "mock"
    model_label = "Test images"
    license = "Generated test image"

    def __init__(self, fail_keys: set[str] | None = None):
        self.fail_keys = fail_keys or set()
        self.calls: list[list[str]] = []

    def health(self) -> ProviderHealth:
        return ProviderHealth(True, "Mock image generator")

    def generate(self, requests: list[ImageRequest], progress: ImageProgress | None = None,
                 check: Callable[[], None] | None = None) -> list[ImageResult]:
        self.calls.append([r.key for r in requests])
        out = []
        for i, r in enumerate(requests):
            if check is not None:
                check()
            if r.key in self.fail_keys:
                out.append(ImageResult(r.key, None, "mock failure"))
                continue
            rng = np.random.default_rng(r.seed)
            w, h = r.width // 4, r.height // 4  # small and fast
            if "full-body" in r.prompt or "full body" in r.prompt:  # a character
                img = np.full((h, w, 3), 200, np.uint8)
                col = tuple(int(c) for c in rng.integers(30, 220, 3))
                cv2.ellipse(img, (w // 2, int(h * 0.62)), (w // 5, int(h * 0.3)), 0, 0, 360, col, -1)
                cv2.circle(img, (w // 2, int(h * 0.22)), w // 8, (90, 170, 230), -1)
            else:
                img = np.zeros((h, w, 3), np.uint8)
                sky = rng.integers(120, 255, 3)
                for y in range(h):
                    img[y] = (sky * (1 - 0.5 * y / h)).astype(np.uint8)
                ground = tuple(int(c) for c in rng.integers(20, 140, 3))
                pts = np.array([[0, h], [0, int(h * 0.6)], [w // 3, int(h * 0.5)], [2 * w // 3, int(h * 0.62)],
                                [w, int(h * 0.55)], [w, h]], np.int32)
                cv2.fillPoly(img, [pts], ground)
            r.out_path.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(r.out_path), img)
            out.append(ImageResult(r.key, r.out_path, seconds=0.01))
            if progress:
                progress(i + 1, len(requests), f"Drew image {i + 1} of {len(requests)}")
        return out
