#!/usr/bin/env python3
"""Download Piper TTS voice models from the official rhasspy/piper-voices repository.

Usage:
    python scripts/install_voices.py                    # install the default voice set
    python scripts/install_voices.py en_US-amy-medium   # install specific voices
    python scripts/install_voices.py --list             # list every voice in the catalog
    python scripts/install_voices.py --list hi_         # list voices whose key starts with "hi_"

Voices are stored in models/voices/<voice>.onnx (+ .onnx.json). The catalog is cached in
models/voices/voices.json so the app can show installable voices offline.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
ROOT = Path(__file__).resolve().parent.parent
VOICES_DIR = ROOT / "models" / "voices"
CATALOG = VOICES_DIR / "voices.json"

DEFAULT_VOICES = [
    "en_US-lessac-medium",
    "en_US-ryan-medium",
    "en_GB-alba-medium",
    "es_ES-davefx-medium",
    "hi_IN-priyamvada-medium",
]


def _download(url: str, dest: Path) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "ai-video-generator/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {dest.name}: {done * 100 // total}%", end="", flush=True)
    tmp.replace(dest)
    print(f"\r  {dest.name}: done        ")


def load_catalog(refresh: bool = False) -> dict:
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    if refresh or not CATALOG.exists():
        print("Fetching voice catalog...")
        _download(f"{BASE_URL}/voices.json", CATALOG)
    return json.loads(CATALOG.read_text())


def install(voice_key: str, catalog: dict) -> bool:
    info = catalog.get(voice_key)
    if not info:
        print(f"Unknown voice '{voice_key}'. Use --list to see available voices.")
        return False
    onnx = VOICES_DIR / f"{voice_key}.onnx"
    cfg = VOICES_DIR / f"{voice_key}.onnx.json"
    if onnx.exists() and cfg.exists():
        print(f"{voice_key}: already installed")
        return True
    print(f"Installing {voice_key}...")
    for rel in info["files"]:
        if rel.endswith(".onnx"):
            _download(f"{BASE_URL}/{rel}", onnx)
        elif rel.endswith(".onnx.json"):
            _download(f"{BASE_URL}/{rel}", cfg)
    return onnx.exists() and cfg.exists()


def main(argv: list[str]) -> int:
    if argv and argv[0] == "--list":
        catalog = load_catalog()
        prefix = argv[1] if len(argv) > 1 else ""
        for key, info in sorted(catalog.items()):
            if key.startswith(prefix):
                lang = info["language"]
                print(f"{key:40s} {lang['name_english']} ({lang['country_english']})")
        return 0
    catalog = load_catalog(refresh="--refresh" in argv)
    voices = [a for a in argv if not a.startswith("--")] or DEFAULT_VOICES
    ok = all([install(v, catalog) for v in voices])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
