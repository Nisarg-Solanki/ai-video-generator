"""End-to-end generation through the API and worker with offline providers.

LLM and stock media are mocked (deterministic, offline); voice uses the local Piper model when
installed; FFmpeg rendering is real. Each video is validated for duration, resolution, audio,
subtitles, file integrity, scene order and absence of rendering errors.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.database.session import session_scope
from backend.models.entities import Project, Scene
from backend.tests.conftest import process_jobs
from backend.utils.ffmpeg import probe, sample_frame_rgb, verify_integrity

pytestmark = pytest.mark.e2e


@pytest.fixture()
def client(env):
    from backend.main import create_app

    with TestClient(create_app()) as c:
        yield c


def _expected_colour(media_path: str) -> np.ndarray:
    p = Path(media_path)
    if p.suffix == ".mp4":
        return sample_frame_rgb(p, 0.5).reshape(-1, 3).mean(axis=0)
    with Image.open(p) as im:
        return np.asarray(im.convert("RGB").resize((8, 8))).reshape(-1, 3).mean(axis=0)


def generate(client: TestClient, **body) -> dict:
    r = client.post("/api/projects", json={"style": "minimal", "start": True, "auto_render": True, **body})
    assert r.status_code == 201, r.text
    pid = r.json()["project"]["id"]
    assert process_jobs() == ["completed"]
    detail = client.get(f"/api/projects/{pid}").json()
    assert detail["status"] == "completed", detail.get("error")
    return detail


def validate_video(detail: dict, *, size: tuple[int, int], target: int, tolerance: float = 0.15,
                   check_order: bool = True) -> dict:
    render = detail["renders"][0]
    path = Path(_render_path(detail["id"]))
    info = probe(path)
    # duration close to the 1- or 2-minute target and to the recorded timeline
    words = sum(len(s["narration"].split()) for s in detail["scenes"])
    assert abs(info.duration - target) <= target * tolerance, (
        f"{info.duration:.1f}s vs target {target}s; {words} words; render_settings={detail['render_settings']}; "
        f"script={ {k: detail['script'].get(k) for k in ('words', 'target_words', 'words_per_second')} }; "
        f"warnings={detail['warnings']}")
    assert info.duration == pytest.approx(render["duration"], abs=0.2)
    assert (info.width, info.height) == size
    assert info.has_audio and info.audio_codec == "aac" and info.video_codec == "h264"
    assert info.has_subtitles and render["srt_url"]
    assert verify_integrity(path) == []
    srt = Path(_render_attr(detail["id"], "srt_path")).read_text()
    assert srt.startswith("1\n00:00:0") and srt.count("-->") >= len(detail["scenes"])
    kinds = [t["kind"] for t in render["timeline"]]
    assert kinds[0] == "intro" and kinds[-1] == "outro"
    if not check_order:
        return info.__dict__
    # scene order: the centre of each scene's frame matches that scene's own media colour
    with session_scope() as s:
        scenes = {sc.id: sc for sc in s.get(Project, detail["id"]).scenes}
        expected = {sid: _expected_colour(sc.media_asset.local_path) for sid, sc in scenes.items()}
    timeline = [t for t in render["timeline"] if t["kind"] == "scene"]
    assert [t["scene_number"] for t in timeline] == list(range(1, len(scenes) + 1))
    for t in timeline:
        mid = t["start"] + t["transition_duration"] + (t["duration"] - t["transition_duration"]) / 2
        seen = sample_frame_rgb(path, mid)[12:20, 12:20].reshape(-1, 3).mean(axis=0)
        nearest = min(expected, key=lambda sid: float(np.linalg.norm(expected[sid] - seen)))
        assert nearest == t["scene_id"], f"scene {t['scene_number']} out of order"
    return info.__dict__


def _render_path(project_id: str) -> str:
    return _render_attr(project_id, "path")


def _render_attr(project_id: str, attr: str) -> str:
    with session_scope() as s:
        p = s.get(Project, project_id)
        return getattr(max(p.renders, key=lambda r: r.created_at), attr)


def test_one_minute_educational_square(client, real_voice, music_track):
    detail = generate(client, topic="how honey bees make honey", description="Educational explainer for kids",
                      duration_target=60, aspect_ratio="1:1", style="documentary", voice_id=real_voice,
                      music_track=music_track)
    validate_video(detail, size=(720, 720), target=60)
    assert len(detail["scenes"]) == 6
    assert all(s["audio"]["provider"] == "piper" for s in detail["scenes"])


def test_two_minute_storytelling_landscape(client, real_voice, music_track):
    detail = generate(client, topic="the voyage of a lighthouse keeper's daughter", duration_target=120,
                      aspect_ratio="16:9", style="cinematic", voice_id=real_voice, music_track=music_track,
                      caption_style={"mode": "word"})
    validate_video(detail, size=(1280, 720), target=120)
    assert len(detail["scenes"]) == 10


def test_vertical_short(client, music_track):
    detail = generate(client, topic="three facts about octopuses", duration_target=60, aspect_ratio="9:16",
                      style="vibrant", voice_id="mock-voice", music_track=music_track)
    validate_video(detail, size=(720, 1280), target=60)


def test_animated_one_minute_landscape(client):
    """Animated mode end to end: cast, direct, draw (mock image model), composite and render for real."""
    from backend.providers import registry as reg
    from backend.providers.image.mock import MockImageProvider

    reg.set_overrides(image=MockImageProvider())
    detail = generate(client, topic="a young fox who dreams of flying", duration_target=60, aspect_ratio="16:9",
                      voice_id="mock-voice", music_track="none", video_mode="animated",
                      animation={"art_style": "painterly", "intensity": "balanced"})
    info = validate_video(detail, size=(1280, 720), target=60, check_order=False)
    assert detail["video_mode"] == "animated"
    assert all(a["status"] == "ready" for a in detail["art"])
    assert any(a["kind"] == "character" and a["cutout_url"] for a in detail["art"])
    for s in detail["scenes"]:
        assert s["media"]["provider"] == "ai_art" and not s["media_needs_review"], s["media_note"]
        assert s["animation"] and s["animation"]["place"]
    # every scene moves: its first and last moments differ clearly (a frozen scene scores about 0)
    path = Path(_render_path(detail["id"]))
    for t in [t for t in detail["renders"][0]["timeline"] if t["kind"] == "scene"]:
        a = t["start"] + t["transition_duration"] + 0.2
        b = t["end"] - 0.6
        frames = [sample_frame_rgb(path, x, size=64).astype(float) for x in (a, b)]
        diff = np.abs(frames[0] - frames[1]).mean()
        assert diff > 1.5, f"scene {t['scene_number']} looks static ({diff:.2f} between {a:.1f}s and {b:.1f}s)"
    assert info["duration"] > 50


def test_landscape_from_user_script(client):
    script = " ".join([
        "Volcanoes are openings in the Earth's crust where molten rock escapes.",
        "Deep underground, heat and pressure melt rock into magma.",
        "Because magma is lighter than solid rock, it slowly rises.",
        "When pressure builds too high, the volcano erupts.",
        "Some eruptions are gentle rivers of lava, while others explode with ash.",
        "Over thousands of years these eruptions build mountains and even islands.",
        "Hawaii was formed this way, one eruption at a time.",
        "Volcanic soil is also incredibly fertile, which is why farms often surround volcanoes.",
        "Scientists monitor earthquakes and gases to predict eruptions.",
        "Understanding volcanoes helps keep millions of people safe.",
    ])
    detail = generate(client, input_mode="script", user_script=script, title="How Volcanoes Work",
                      duration_target=60, aspect_ratio="16:9", voice_id="mock-voice", music_track="none")
    assert detail["title"] == "How Volcanoes Work"
    assert " ".join(s["narration"] for s in detail["scenes"]) == script  # the user's words are kept verbatim
    validate_video(detail, size=(1280, 720), target=60)


def test_overlong_user_script_is_kept_and_flagged(client):
    script = " ".join(["Volcanoes shape our planet in surprising ways, building mountains and islands."] * 30)
    detail = generate(client, input_mode="script", user_script=script, duration_target=60, voice_id="mock-voice",
                      music_track="none")
    assert detail["latest_render"]["duration"] > 66  # never silently drops the user's narration
    assert any("target" in w for w in detail["warnings"])


def test_scene_edit_and_regeneration_rerenders_only_that_scene(client, env):
    detail = generate(client, topic="why the sky is blue", duration_target=60, aspect_ratio="16:9",
                      voice_id="mock-voice", music_track="none")
    pid = detail["id"]
    clips_before = {s["id"]: Path(_scene_clip(s["id"])).stat().st_mtime_ns for s in detail["scenes"]}
    target = detail["scenes"][2]

    # edit a scene's overlay + transition, then regenerate its visuals with a new narration
    r = client.patch(f"/api/scenes/{target['id']}", json={"text_overlay": "Rayleigh scattering", "transition": "wipeleft"})
    assert r.status_code == 200 and r.json()["text_overlay"] == "Rayleigh scattering"
    r = client.post(f"/api/scenes/{target['id']}/regenerate", json={"rewrite_narration": True, "rerender": True})
    assert r.status_code == 200 and r.json()["created"]
    assert process_jobs() == ["completed"]
    after = client.get(f"/api/projects/{pid}").json()
    new_scene = next(s for s in after["scenes"] if s["id"] == target["id"])
    assert new_scene["narration"] != target["narration"]
    assert new_scene["media"]["id"] != target["media"]["id"]
    assert len(after["renders"]) == 2
    changed = [sid for sid, m in clips_before.items() if Path(_scene_clip(sid)).stat().st_mtime_ns != m]
    # only the regenerated scene (and possibly its neighbour whose outgoing transition changed) re-rendered
    assert target["id"] in changed and len(changed) <= 2, changed

    # plain re-render with no changes reuses every scene clip
    mtimes = {sid: Path(_scene_clip(sid)).stat().st_mtime_ns for sid in clips_before}
    assert client.post(f"/api/projects/{pid}/render").status_code == 200
    assert process_jobs() == ["completed"]
    assert {sid: Path(_scene_clip(sid)).stat().st_mtime_ns for sid in clips_before} == mtimes

    # export / download
    r = client.get(f"/api/projects/{pid}/download")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    assert "attachment" in r.headers["content-disposition"] and r.content[4:8] == b"ftyp"
    r = client.get(f"/api/projects/{pid}/subtitles.srt")
    assert r.status_code == 200 and "-->" in r.text


def _scene_clip(scene_id: str) -> str:
    with session_scope() as s:
        return s.get(Scene, scene_id).clip_path


@pytest.mark.skipif(os.environ.get("AVG_SKIP_SLOW") == "1", reason="slow")
def test_resume_after_interrupted_job(client):
    """A job interrupted mid-way (worker shutdown) resumes and keeps finished steps."""
    import threading

    from backend.services.jobs.service import claim_next
    from backend.workers.worker import run_job

    r = client.post("/api/projects", json={"topic": "coral reefs", "voice_id": "mock-voice", "music_track": "none",
                                           "auto_render": True, "style": "minimal"})
    pid = r.json()["project"]["id"]
    stop = threading.Event()
    with session_scope() as s:
        job_id = claim_next(s, "w")
    # stop as soon as the media stage begins
    from backend.services.jobs import service as jobs_mod
    original = jobs_mod.JobReporter.stage

    def stage_then_stop(self, name, *a, **k):
        original(self, name, *a, **k)
        if name == "media":
            stop.set()
            self.check()

    jobs_mod.JobReporter.stage = stage_then_stop
    try:
        assert run_job(job_id, stop) == "pending"
    finally:
        jobs_mod.JobReporter.stage = original
    mid = client.get(f"/api/projects/{pid}").json()
    assert mid["script"]["sections"] and len(mid["scenes"]) == 6  # finished steps kept
    assert process_jobs() == ["completed"]
    final = client.get(f"/api/projects/{pid}").json()
    assert final["status"] == "completed" and [s["id"] for s in final["scenes"]] == [s["id"] for s in mid["scenes"]]
