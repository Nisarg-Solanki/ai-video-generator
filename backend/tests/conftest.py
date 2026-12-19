"""Test fixtures: isolated storage + SQLite per test, mock LLM/media providers, real FFmpeg.

Tests never call external APIs. Piper (local) is used by the end-to-end tests when its voice
model is installed; otherwise a mock TTS keeps them runnable anywhere.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from backend.config import get_settings, reset_settings_cache
from backend.database.session import init_db, session_scope
from backend.providers import registry as reg
from backend.providers.llm.mock import MockLLMProvider
from backend.providers.media.mock import MockMediaProvider
from backend.providers.tts.mock import MockTTSProvider

PIPER_VOICE = "en_US-lessac-medium"


def piper_installed() -> bool:
    voices = Path(__file__).resolve().parents[2] / "models" / "voices"
    return (voices / f"{PIPER_VOICE}.onnx").exists()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("PIXABAY_API_KEY", "")
    monkeypatch.setenv("PEXELS_API_KEY", "")
    reset_settings_cache()
    settings = get_settings()
    init_db(f"sqlite:///{tmp_path / 'data' / 'test.db'}")
    mocks = {"llm": MockLLMProvider(), "media": [MockMediaProvider()], "tts": MockTTSProvider()}
    reg.set_overrides(**mocks)
    yield {"settings": settings, "tmp": tmp_path, **mocks}
    reg.clear_overrides()
    reset_settings_cache()


@pytest.fixture()
def real_voice(env):
    """Use the real local Piper voice instead of the mock TTS (skips if not installed)."""
    if not piper_installed():
        pytest.skip("Piper voice not installed (run scripts/install_voices.py)")
    reg._overrides.pop("tts", None)
    return PIPER_VOICE


@pytest.fixture()
def music_track(env):
    """A short licensed-for-testing music bed (generated sine chord) in the temp music library."""
    music_dir = env["settings"].music_dir
    path = music_dir / "test_bed.m4a"
    subprocess.run([get_settings().ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=220:duration=20", "-f", "lavfi", "-i", "sine=frequency=330:duration=20",
                    "-filter_complex", "amix=inputs=2,volume=0.6", "-ac", "2", "-c:a", "aac", str(path)], check=True)
    path.with_suffix(".json").write_text('{"title": "Test Bed", "mood": "cinematic", "license": "CC0 (test)"}')
    return path.name


@pytest.fixture()
def db(env):
    with session_scope() as s:
        yield s


def process_jobs(max_jobs: int = 10) -> list[str]:
    """Run queued jobs synchronously, like the worker would."""
    from backend.services.jobs.service import claim_next
    from backend.workers.worker import run_job

    statuses = []
    for _ in range(max_jobs):
        with session_scope() as s:
            job_id = claim_next(s, "test-worker")
        if job_id is None:
            break
        statuses.append(run_job(job_id))
    return statuses
