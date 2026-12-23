#!/usr/bin/env python3
"""Download the local models that Animated mode uses.

Usage:
    python scripts/install_animation.py            # image model (about 7.1 GB) and depth model (about 100 MB)
    python scripts/install_animation.py --depth    # depth model only
    python scripts/install_animation.py --check    # report what is installed; download nothing

What is downloaded, where it goes and under which licence:

| Folder                  | Source on Hugging Face                                   | Size     | Licence     |
|-------------------------|----------------------------------------------------------|----------|-------------|
| models/sdxl/base        | stabilityai/stable-diffusion-xl-base-1.0                 | 1.64 GB  | OpenRAIL++-M |
|                         |   (text encoders, tokenizers and configs only)           |          |             |
| models/sdxl/lightning   | ByteDance/SDXL-Lightning (sdxl_lightning_4step_unet)     | 5.14 GB  | OpenRAIL++-M |
| models/sdxl/vae         | madebyollin/sdxl-vae-fp16-fix (stable in float16)        | 0.33 GB  | MIT         |
| models/depth            | onnx-community/depth-anything-v2-small (onnx/model.onnx) | 0.10 GB  | Apache-2.0  |

The image model generates characters and places once per project. The depth model splits a
picture into near and far layers so camera moves show parallax. Both run locally. The Python
packages they need are listed in backend/requirements-animation.txt.

Downloads resume after an interruption: run the script again.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
ATTEMPTS = 6

PARTS = [
    {
        "name": "SDXL text encoders and configs",
        "repo": "stabilityai/stable-diffusion-xl-base-1.0",
        "dest": MODELS / "sdxl" / "base",
        "patterns": [
            "model_index.json", "scheduler/scheduler_config.json", "unet/config.json",
            "tokenizer/*", "tokenizer_2/*",
            "text_encoder/config.json", "text_encoder/model.fp16.safetensors",
            "text_encoder_2/config.json", "text_encoder_2/model.fp16.safetensors",
        ],
        "check": "text_encoder_2/model.fp16.safetensors",
        "group": "image",
    },
    {
        "name": "SDXL-Lightning 4-step UNet",
        "repo": "ByteDance/SDXL-Lightning",
        "dest": MODELS / "sdxl" / "lightning",
        "patterns": ["sdxl_lightning_4step_unet.safetensors"],
        "check": "sdxl_lightning_4step_unet.safetensors",
        "group": "image",
    },
    {
        "name": "SDXL VAE (fp16 fix)",
        "repo": "madebyollin/sdxl-vae-fp16-fix",
        "dest": MODELS / "sdxl" / "vae",
        "patterns": ["config.json", "diffusion_pytorch_model.safetensors"],
        "check": "diffusion_pytorch_model.safetensors",
        "group": "image",
    },
    {
        "name": "Depth Anything V2 Small (ONNX)",
        "repo": "onnx-community/depth-anything-v2-small",
        "dest": MODELS / "depth",
        "patterns": ["onnx/model.onnx", "config.json", "preprocessor_config.json"],
        "check": "onnx/model.onnx",
        "group": "depth",
    },
]


def installed(part: dict) -> bool:
    return (part["dest"] / part["check"]).exists()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--depth", action="store_true", help="download only the depth model")
    ap.add_argument("--check", action="store_true", help="report what is installed and exit")
    args = ap.parse_args()

    parts = [p for p in PARTS if not args.depth or p["group"] == "depth"]
    if args.check:
        ok = True
        for p in parts:
            state = "installed" if installed(p) else "missing"
            ok &= state == "installed"
            print(f"{p['name']:36s} {state:10s} {p['dest'].relative_to(ROOT)}")
        return 0 if ok else 1

    # Plain HTTPS downloads resume reliably; the Xet CDN path failed mid-download on a flaky connection.
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("huggingface_hub is missing. Run: .venv/bin/pip install -r backend/requirements-animation.txt",
              file=sys.stderr)
        return 1

    for p in parts:
        if installed(p):
            print(f"✓ {p['name']} already installed")
            continue
        print(f"↓ {p['name']} from {p['repo']} …", flush=True)
        p["dest"].mkdir(parents=True, exist_ok=True)
        for attempt in range(1, ATTEMPTS + 1):
            try:
                snapshot_download(repo_id=p["repo"], allow_patterns=p["patterns"], local_dir=str(p["dest"]))
                break
            except Exception as exc:  # network errors come in many types; partial files are kept and resumed
                if attempt == ATTEMPTS:
                    print(f"✗ {p['name']}: {exc}", file=sys.stderr)
                    print("Run the script again to resume.", file=sys.stderr)
                    return 1
                wait = min(60, 5 * 2 ** (attempt - 1))
                print(f"  attempt {attempt} failed ({type(exc).__name__}); retrying in {wait}s", flush=True)
                time.sleep(wait)
        if not installed(p):
            print(f"✗ {p['name']}: download finished but {p['check']} is missing", file=sys.stderr)
            return 1
        print(f"✓ {p['name']}", flush=True)
    print("Animation models are ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
