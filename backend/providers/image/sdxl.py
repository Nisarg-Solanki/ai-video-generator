"""Local image generation with SDXL-Lightning (4-step) on the Apple GPU (MPS) or the CPU.

Model files come from scripts/install_animation.py (about 7 GB, OpenRAIL++-M). Each batch runs
in a child process (sdxl_runner.py) so the model's memory is released when the batch ends.
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from backend.providers.image.base import ImageGenProvider, ImageProgress, ImageRequest, ImageResult
from backend.providers.llm.base import ProviderHealth
from backend.utils.errors import ProviderError

log = logging.getLogger(__name__)

REQUIRED = [
    "base/model_index.json", "base/text_encoder/model.fp16.safetensors",
    "base/text_encoder_2/model.fp16.safetensors", "base/unet/config.json",
    "lightning/sdxl_lightning_4step_unet.safetensors", "vae/diffusion_pytorch_model.safetensors",
]
SECONDS_PER_IMAGE_TIMEOUT = 600  # one image taking longer than this means something is stuck


class SDXLLightningProvider(ImageGenProvider):
    name = "sdxl_lightning"
    model_label = "SDXL-Lightning 4-step (local)"
    license = "CreativeML OpenRAIL++-M"

    def __init__(self, models_dir: Path, device: str = "auto", steps: int = 4):
        self.models_dir = models_dir
        self.device = device
        self.steps = steps

    def missing_files(self) -> list[str]:
        return [f for f in REQUIRED if not (self.models_dir / f).exists()]

    def health(self) -> ProviderHealth:
        missing = self.missing_files()
        if missing:
            return ProviderHealth(False, "The image model is not installed. Run: "
                                         ".venv/bin/python scripts/install_animation.py (about 7 GB).",
                                  {"missing": missing})
        try:
            import diffusers  # noqa: F401
            import torch
        except ImportError:
            return ProviderHealth(False, "Image generation packages are missing. Run: "
                                         ".venv/bin/pip install -r backend/requirements-animation.txt")
        device = self.device
        if device == "auto":
            device = "mps" if torch.backends.mps.is_available() else "cpu"
        note = "" if device == "mps" else " (CPU only: expect a few minutes per image)"
        return ProviderHealth(True, f"SDXL-Lightning ready on {device.upper()}{note}", {"device": device})

    def generate(self, requests: list[ImageRequest], progress: ImageProgress | None = None,
                 check: Callable[[], None] | None = None) -> list[ImageResult]:
        if not requests:
            return []
        h = self.health()
        if not h.ok:
            raise ProviderError(h.message)
        batch = {"models_dir": str(self.models_dir), "device": self.device, "steps": self.steps,
                 "requests": [{"key": r.key, "prompt": r.prompt, "negative": r.negative, "width": r.width,
                               "height": r.height, "seed": r.seed, "out_path": str(r.out_path)} for r in requests]}
        results: dict[str, ImageResult] = {}
        report = progress or (lambda d, t, m: None)
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "batch.json"
            job.write_text(json.dumps(batch), encoding="utf-8")
            errlog = Path(tmp) / "stderr.txt"
            with open(errlog, "w", encoding="utf-8") as err:
                proc = subprocess.Popen([sys.executable, "-m", "backend.providers.image.sdxl_runner", str(job)],
                                        stdout=subprocess.PIPE, stderr=err, text=True, encoding="utf-8",
                                        cwd=str(Path(__file__).resolve().parents[3]))
                report(0, len(requests), "Loading the image model")
                fatal = None
                last = time.time()
                lines: list[str] = []
                reader = threading.Thread(target=self._read, args=(proc, lines), daemon=True)
                reader.start()
                try:
                    while True:
                        if check is not None:
                            check()
                        while lines:
                            msg = json.loads(lines.pop(0))
                            last = time.time()
                            if msg["event"] == "loaded":
                                log.info("image model loaded on %s in %ss", msg.get("device"), msg.get("seconds"))
                                report(0, len(requests), f"Image model ready ({msg.get('device')})")
                            elif msg["event"] == "image":
                                results[msg["key"]] = ImageResult(msg["key"], Path(msg["path"]),
                                                                  seconds=float(msg.get("seconds", 0)))
                                report(len(results), len(requests), f"Drew image {len(results)} of {len(requests)}")
                            elif msg["event"] == "error":
                                results[msg["key"]] = ImageResult(msg["key"], None, msg.get("message"))
                                report(len(results), len(requests), "An image failed")
                            elif msg["event"] == "fatal":
                                fatal = msg.get("message")
                        if proc.poll() is not None and not reader.is_alive() and not lines:
                            break
                        if time.time() - last > SECONDS_PER_IMAGE_TIMEOUT:
                            proc.kill()
                            fatal = "Image generation stopped responding"
                            break
                        time.sleep(0.2)
                except BaseException:
                    proc.kill()
                    proc.wait()
                    raise
                proc.wait()
            stderr = errlog.read_text(encoding="utf-8", errors="replace")[-1500:]
        if fatal and not results:
            raise ProviderError(fatal, detail=stderr)
        if proc.returncode not in (0, None) and not results:
            raise ProviderError(f"Image generation crashed (exit code {proc.returncode})", detail=stderr)
        out = []
        for r in requests:
            out.append(results.get(r.key) or ImageResult(r.key, None, fatal or "Image generation stopped early"))
        return out

    @staticmethod
    def _read(proc: subprocess.Popen, lines: list[str]) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("{"):
                lines.append(line)
