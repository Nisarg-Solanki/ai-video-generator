"""REST API behaviour (validation, editing, media replacement, settings, SSE)."""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.tests.conftest import process_jobs


@pytest.fixture()
def client(env):
    from backend.main import create_app

    with TestClient(create_app()) as c:
        yield c


def _prepared_project(client, **kw) -> dict:
    r = client.post("/api/projects", json={"topic": "the water cycle", "voice_id": "mock-voice", "style": "minimal", **kw})
    assert r.status_code == 201, r.text
    assert process_jobs() == ["completed"]
    return client.get(f"/api/projects/{r.json()['project']['id']}").json()


def test_create_validation_errors(client):
    r = client.post("/api/projects", json={"topic": ""})
    assert r.status_code == 422 and "topic" in r.json()["detail"].lower()
    r = client.post("/api/projects", json={"topic": "x", "duration_target": 90})
    assert r.status_code == 422
    r = client.post("/api/projects", json={"input_mode": "script", "user_script": "too short"})
    assert r.status_code == 422 and "too short" in r.json()["detail"]


def test_prepare_then_edit_scenes(client):
    p = _prepared_project(client)
    assert p["status"] == "ready" and len(p["scenes"]) == 6 and not p["renders"]
    assert all(s["media"] for s in p["scenes"])
    sid = p["scenes"][1]["id"]
    r = client.patch(f"/api/scenes/{sid}", json={"narration": "A brand new line of narration.", "duration_override": 8,
                                                 "motion": "pan_up", "keywords": ["Rain Cloud", " "]})
    body = r.json()
    assert r.status_code == 200 and body["narration"].startswith("A brand new") and body["keywords"] == ["rain cloud"]
    assert client.patch(f"/api/scenes/{sid}", json={"transition": "nope"}).status_code == 422
    # voice + captions for one scene, synchronously
    r = client.post(f"/api/scenes/{sid}/voice")
    assert r.status_code == 200 and r.json()["audio"]["duration"] > 0 and r.json()["caption_cues"]
    # add, reorder, delete
    detail = client.post(f"/api/projects/{p['id']}/scenes", json={"narration": "An extra scene.", "after_scene_id": sid}).json()
    assert len(detail["scenes"]) == 7 and detail["scenes"][2]["narration"] == "An extra scene."
    ids = [s["id"] for s in detail["scenes"]][::-1]
    detail = client.post(f"/api/projects/{p['id']}/scenes/reorder", json={"scene_ids": ids}).json()
    assert [s["id"] for s in detail["scenes"]] == ids
    detail = client.delete(f"/api/scenes/{ids[0]}").json()
    assert len(detail["scenes"]) == 6 and [s["index"] for s in detail["scenes"]] == list(range(6))
    # script editor bulk update
    edits = [{"id": s["id"], "narration": s["narration"] + " Extra."} for s in detail["scenes"][:2]]
    r = client.put(f"/api/projects/{p['id']}/script", json={"title": "Water!", "scenes": edits})
    assert r.json()["title"] == "Water!" and r.json()["scenes"][0]["narration"].endswith("Extra.")


def test_media_search_select_upload_and_history(client):
    p = _prepared_project(client, aspect_ratio="9:16")
    scene = p["scenes"][0]
    r = client.get("/api/media/search", params={"q": "rain clouds", "media_type": "image", "project_id": p["id"]})
    data = r.json()
    assert r.status_code == 200 and data["results"] and not data["errors"]
    cand = data["results"][0]
    assert cand["width"] == 720 and cand["height"] == 1280  # orientation from the project's aspect ratio
    r = client.post(f"/api/scenes/{scene['id']}/media/select", json={"candidate": cand})
    assert r.status_code == 200 and r.json()["media"]["provider_id"] == cand["provider_id"]
    buf = io.BytesIO()
    Image.new("RGB", (1000, 1600), (1, 2, 3)).save(buf, "PNG")
    r = client.post(f"/api/scenes/{scene['id']}/media/upload", files={"file": ("mine.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200 and r.json()["media"]["provider"] == "upload"
    bad = client.post(f"/api/scenes/{scene['id']}/media/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 400
    history = client.get(f"/api/scenes/{scene['id']}/media/history").json()
    assert len(history) >= 3
    r = client.post(f"/api/scenes/{scene['id']}/media/use/{history[-1]['id']}")
    assert r.json()["media"]["id"] == history[-1]["id"]


def test_jobs_api_conflict_cancel_and_sse(client):
    r = client.post("/api/projects", json={"topic": "glaciers", "voice_id": "mock-voice"})
    pid, job = r.json()["project"]["id"], r.json()["job"]
    assert job["status"] == "pending"
    again = client.post(f"/api/projects/{pid}/script/generate", json={"force_script": False})
    assert again.status_code == 200 and again.json()["created"] is False  # duplicate request returns same job
    assert client.post(f"/api/projects/{pid}/voice").status_code == 400  # no scenes yet
    cancelled = client.post(f"/api/jobs/{job['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    with client.stream("GET", f"/api/jobs/{job['id']}/events") as resp:
        assert resp.headers["content-type"].startswith("text/event-stream")
        first = next(line for line in resp.iter_lines() if line.startswith("data:"))
        assert '"status": "cancelled"' in first
    assert client.post(f"/api/jobs/{job['id']}/retry").json()["status"] == "pending"


def test_settings_roundtrip_masks_secrets(client):
    r = client.put("/api/settings", json={"values": {"pixabay_api_key": "abcd1234efgh5678", "render_fps": 25,
                                                     "media_provider_order": "openverse,pixabay"}})
    vals = r.json()["values"]
    assert vals["pixabay_api_key_set"] and "abcd1234" not in vals["pixabay_api_key"] and vals["render_fps"] == 25
    # echoing the masked value back must not overwrite the stored key
    client.put("/api/settings", json={"values": {"pixabay_api_key": vals["pixabay_api_key"]}})
    from backend.database.session import session_scope
    from backend.services.settings_service import load_runtime_config
    with session_scope() as s:
        cfg = load_runtime_config(s)
        assert cfg.pixabay_api_key == "abcd1234efgh5678" and cfg.media_order() == ["openverse", "pixabay"]


def test_health_options_and_delete(client):
    h = client.get("/api/health").json()
    assert h["renderer"]["ok"] and "media" in h and "worker" in h
    o = client.get("/api/options").json()
    assert {s["id"] for s in o["styles"]} >= {"cinematic", "vibrant", "minimal"}
    assert any(v["id"] == "mock-voice" for v in o["voices"])
    p = _prepared_project(client)
    assert client.delete(f"/api/projects/{p['id']}").status_code == 204
    assert client.get(f"/api/projects/{p['id']}").status_code == 404


def test_call_to_action_stays_in_sync_and_edits_are_stamped(client):
    p = _prepared_project(client)
    assert p["render_stale"] is False and p["edited_at"] is None  # generation alone is not a user edit
    body = client.patch(f"/api/projects/{p['id']}", json={"call_to_action": " Follow for more "}).json()
    assert body["call_to_action"] == "Follow for more" == body["script"]["call_to_action"]
    assert body["edited_at"]
    body = client.put(f"/api/projects/{p['id']}/script", json={"call_to_action": "Subscribe", "scenes": []}).json()
    assert body["call_to_action"] == "Subscribe" == body["script"]["call_to_action"]


def test_render_is_stale_only_after_a_later_edit():
    from datetime import timedelta

    from backend.api.serializers import _render_stale
    from backend.models.entities import Project, RenderedVideo, utcnow

    now = utcnow()
    project = Project(edited_at=now - timedelta(minutes=5))
    assert _render_stale(project) is False  # nothing rendered yet
    project.renders.append(RenderedVideo(created_at=now))
    assert _render_stale(project) is False
    project.edited_at = now + timedelta(seconds=1)
    assert _render_stale(project) is True


def test_init_db_adds_new_nullable_columns_to_an_old_database(env, tmp_path):
    import sqlite3

    from backend.database.session import init_db

    old = tmp_path / "old.db"
    con = sqlite3.connect(old)
    con.execute("CREATE TABLE projects (id VARCHAR(32) PRIMARY KEY, title VARCHAR(300) NOT NULL)")
    con.commit()
    con.close()
    init_db(f"sqlite:///{old}")
    columns = {row[1] for row in sqlite3.connect(old).execute("PRAGMA table_info(projects)")}
    assert {"edited_at", "error", "music_track"} <= columns
