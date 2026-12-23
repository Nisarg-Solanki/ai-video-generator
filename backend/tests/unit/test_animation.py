"""Animated mode: compositor, motion, effects, spec rules, director, cut-outs and the pipeline."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from backend.services.animation import cutout
from backend.services.animation.compositor import SceneCompositor, render_scene
from backend.services.animation.director import (Cast, CastMember, Director, add_continuity, heuristic_direction,
                                                 validate_direction)
from backend.services.animation.effects import PARTICLES, build_effect
from backend.services.animation.motion import camera_segment, pose_at
from backend.services.animation.presets import ACTIONS, CAMERAS, EFFECTS
from backend.services.animation.spec import build_spec

W, H = 320, 180


@pytest.fixture()
def art(tmp_path):
    """A striped background, a top-far/bottom-near depth map and a character cut-out."""
    bw, bh = 400, 240
    bg = np.zeros((bh, bw, 3), np.uint8)
    bg[:] = (90, 140, 60)
    for x in range(0, bw, 20):
        cv2.line(bg, (x, 0), (x, bh), (250, 250, 250), 2)
    cv2.imwrite(str(tmp_path / "bg.png"), bg)
    depth = np.repeat(np.linspace(0, 65535, bh)[:, None], bw, axis=1).astype(np.uint16)
    cv2.imwrite(str(tmp_path / "depth.png"), depth)
    spr = np.zeros((200, 100, 4), np.uint8)
    cv2.ellipse(spr, (50, 120), (40, 78), 0, 0, 360, (20, 20, 230, 255), -1)
    cv2.imwrite(str(tmp_path / "char.png"), spr)
    return tmp_path


def spec_for(art: Path, **kw) -> dict:
    D = kw.pop("duration", 2.0)
    spec = {"v": 1, "size": [W, H], "fps": 12, "duration": D, "seed": 5, "intensity": 1.0, "drift": 0.0,
            "background": {"image": str(art / "bg.png"), "depth": str(art / "depth.png")},
            "camera": [camera_segment("dolly_parallax", 0, D, (0.5, 0.5), "wide", 1.0)],
            "characters": [], "effects": [], "grade": {"time": "day", "mood": "calm"}}
    spec.update(kw)
    return spec


# ------------------------------------------------------------------ compositor

def test_frames_are_deterministic_and_sized(art):
    spec = spec_for(art, effects=[{"preset": "petals", "density": 1.0}])
    a, b = SceneCompositor(spec).frame(0.7), SceneCompositor(spec).frame(0.7)
    assert a.shape == (H, W, 3) and a.dtype == np.uint8
    assert np.array_equal(a, b)


def test_near_layers_move_more_than_far_layers(art):
    comp = SceneCompositor(spec_for(art))
    f0, f1 = comp.frame(0.0).astype(np.float32), comp.frame(1.99).astype(np.float32)
    g0, g1 = cv2.cvtColor(f0, cv2.COLOR_BGR2GRAY), cv2.cvtColor(f1, cv2.COLOR_BGR2GRAY)
    top = abs(cv2.phaseCorrelate(g0[10:40], g1[10:40])[0][0])
    bottom = abs(cv2.phaseCorrelate(g0[-40:-10], g1[-40:-10])[0][0])
    assert bottom > top + 1.0, (top, bottom)


def test_character_walks_in_and_casts_a_shadow(art):
    char = {"id": "c", "image": str(art / "char.png"), "x": 0.5, "ground": 0.9, "height": 0.5, "depth": 0.8,
            "facing": 1, "actions": [{"preset": "enter_left", "t0": 0.5, "t1": 1.5},
                                     {"preset": "idle", "t0": 1.5, "t1": 3.0}]}
    comp = SceneCompositor(spec_for(art, duration=3.0, characters=[char]))

    def red_x(frame):
        mask = (frame[:, :, 2] > 180) & (frame[:, :, 1] < 80)
        return float(np.where(mask)[1].mean()) if mask.any() else None

    assert red_x(comp.frame(0.2)) is None          # not on screen before the entrance
    mid, end = red_x(comp.frame(1.0)), red_x(comp.frame(2.5))
    assert mid is not None and end is not None and mid < end  # moving in from the left
    assert abs(end - W / 2) < W * 0.12             # stands at its slot


def test_render_scene_writes_a_clip_of_the_right_length(art, env):
    from backend.utils.ffmpeg import probe
    out = render_scene(spec_for(art, duration=1.5), art / "clip.mp4", env["settings"].ffmpeg)
    info = probe(out)
    assert (info.width, info.height) == (W, H)
    assert info.duration == pytest.approx(1.5, abs=0.1)


@pytest.mark.parametrize("name", sorted(EFFECTS))
def test_every_effect_renders(name):
    frame = np.full((H, W, 3), 110, np.uint8)
    eff = build_effect(name, W, H, 4.0, 3, 1.0, 1.0)
    changed = False
    for t in np.linspace(0.0, 4.0, 9):
        out = eff.apply(frame.copy(), float(t))
        assert out.shape == frame.shape and out.dtype == np.uint8
        changed |= bool(np.any(out != frame))
    assert changed, name


def test_every_action_gives_a_finite_pose():
    for name in ACTIONS:
        acts = [{"preset": name, "t0": 0.5, "t1": 3.0}]
        for t in np.linspace(0, 4, 17):
            p = pose_at(acts, float(t), 1.0)
            assert all(np.isfinite([p.dx, p.dy, p.sx, p.sy, p.rot, p.alpha])), name
            assert 0.0 <= p.alpha <= 1.0


def test_particles_cover_their_presets():
    assert set(PARTICLES) <= set(EFFECTS)


# ------------------------------------------------------------------ spec rules

def test_spec_cuts_at_sentence_boundaries_and_times_entrances(art):
    direction = {"characters": [{"id": "hero", "action": "enter_left"}, {"id": "ghost", "action": "idle"}],
                 "place": "p", "time": "night", "mood": "tense", "effects": ["fog", "stars"],
                 "camera": "push_in", "shot": "wide"}
    sentences = [{"start": 0.0, "end": 3.0}, {"start": 3.0, "end": 6.2}, {"start": 6.2, "end": 9.0}]
    spec = build_spec(direction=direction, duration=10.0, narration_offset=0.4, sentences=sentences,
                      size=(W, H), fps=24, intensity="balanced", background=str(art / "bg.png"),
                      depth=str(art / "depth.png"), cutouts={"hero": str(art / "char.png")}, seed=4)
    # the character without art is left out instead of failing the scene
    assert [c["id"] for c in spec["characters"]] == ["hero"]
    hero = spec["characters"][0]
    assert hero["actions"][0]["preset"] == "enter_left" and hero["actions"][0]["t0"] < 1.0
    # one cut, placed on a sentence boundary and after the entrance
    cams = spec["camera"]
    assert len(cams) == 2
    assert cams[1]["t0"] in (3.4, 6.6)
    assert cams[0]["shot"] != cams[1]["shot"]
    assert spec["grade"] == {"time": "night", "mood": "tense"}
    assert [e["preset"] for e in spec["effects"]] == ["fog", "stars"]
    SceneCompositor(spec).frame(5.0)  # renders


def test_night_grade_does_not_blacken_art_that_is_already_dark():
    from backend.services.animation.effects import Grade
    dark, bright = np.full((90, 160, 3), 70, np.uint8), np.full((90, 160, 3), 170, np.uint8)
    kept = [Grade(160, 90, "night", "calm", brightness=float(f.mean())).apply(f)[45, 80].mean() / f.mean() for f in (dark, bright)]
    assert kept[0] > 0.75 and kept[1] < kept[0]  # night still darkens a daylight picture more


def test_short_scene_has_no_cut(art):
    spec = build_spec(direction={"camera": "pan_left", "shot": "wide"}, duration=5.0, narration_offset=0.3,
                      sentences=[{"start": 0, "end": 2}, {"start": 2, "end": 4.4}], size=(W, H), fps=24,
                      intensity="subtle", background=str(art / "bg.png"), depth=None, cutouts={}, seed=1)
    assert len(spec["camera"]) == 1 and spec["characters"] == []


# ------------------------------------------------------------------ director

def _cast() -> Cast:
    return Cast(characters=[CastMember("ram", "Ram", "a young prince in saffron robes")],
                places=[CastMember("forest", "Forest", "a dense green forest"),
                        CastMember("palace", "Palace", "a golden palace with marble halls")])


def test_invalid_model_values_fall_back_to_rules():
    cast = _cast()
    fb = heuristic_direction(0, "Ram walked into the forest at night.", cast, None)
    out = validate_direction({"characters": [{"id": "ram", "action": "moonwalk"}, {"id": "nobody", "action": "idle"}],
                              "place": "mars", "time": "noon", "mood": "joyful", "effects": ["confetti", "rain"],
                              "camera": "drone", "shot": "wide"}, cast, fb)
    assert out["characters"] == [{"id": "ram", "action": "idle"}]
    assert out["place"] == fb["place"] == "forest"
    assert out["time"] == fb["time"] == "night"
    assert out["mood"] == "joyful" and out["effects"] == ["rain"] and out["camera"] in CAMERAS


def test_heuristic_direction_reads_the_narration():
    d = heuristic_direction(2, "A storm broke over the palace and Ram ran to the gates.", _cast(), None)
    assert d["place"] == "palace"
    assert {"rain", "lightning"} <= set(d["effects"])
    assert d["characters"] == [{"id": "ram", "action": "run_across"}]


def test_continuity_brings_characters_in_and_varies_the_camera():
    cast = _cast()
    ds = [{"characters": [{"id": "ram", "action": "talk"}], "camera": "push_in", "shot": "medium"},
          {"characters": [{"id": "ram", "action": "talk"}], "camera": "push_in", "shot": "medium"},
          {"characters": [], "camera": "pan_left", "shot": "close"}]
    out = add_continuity(ds, cast)
    assert out[0]["characters"][0]["action"] in ("enter_left", "enter_right")
    assert out[1]["characters"][0]["action"] == "talk"  # already on screen
    assert out[1]["camera"] != out[0]["camera"]
    assert out[2]["shot"] == "wide"  # no close-up of an empty scene


def _lighthouse_cast() -> Cast:
    return Cast(characters=[CastMember("higgins", "Mr. Higgins", "a weathered lighthouse keeper in a flannel shirt"),
                            CastMember("cat", "The Lighthouse Cat", "a tabby cat in a sailor hat"),
                            CastMember("whale", "The Lost Whale", "a majestic white whale")],
                places=[CastMember("lighthouse", "Scottish Lighthouse", "a striped lighthouse on a cliff"),
                        CastMember("ocean", "Ocean Waves", "a moonlit ocean")])


def test_model_directions_are_grounded_in_the_narration():
    """From a real qwen2.5:3b run: the keeper 'flew' in every scene and the cat, named in the narration, was missing."""
    from backend.services.animation.director import ground
    cast = _lighthouse_cast()
    model = {"characters": [{"id": "whale", "action": "bow"}, {"id": "higgins", "action": "fly"}], "place": "lighthouse",
             "time": "night", "mood": "calm", "effects": ["stars"], "camera": "pan_left", "shot": "medium"}
    d = ground(model, "The whale and cat become fast friends at the lighthouse.", cast)
    assert [c["id"] for c in d["characters"]] == ["whale", "cat"]  # named, in the order named; the keeper is not
    assert all(c["action"] in ("talk", "idle") for c in d["characters"])  # nothing supports bowing here
    assert "light_rays" not in d["effects"]  # 'lighthouse' is not 'light'

    d = ground({**model, "characters": [{"id": "higgins", "action": "fly"}]},
               "One stormy evening, a small fluke washes up near Mr. Higgins' door.", cast)
    assert d["characters"] == [{"id": "higgins", "action": "talk"}]  # a lighthouse keeper does not fly
    assert d["time"] == "dusk" and {"rain", "lightning"} <= set(d["effects"]) and len(d["effects"]) <= 3

    d = ground({**model, "characters": [{"id": "whale", "action": "fly"}]}, "The lost whale floats alone in the cold sea.", cast)
    assert d["characters"] == [{"id": "whale", "action": "fly"}] and d["mood"] == "sad"  # floating is supported

    d = ground({**model, "characters": [{"id": "higgins", "action": "idle"}]}, "Nobody is named in this sentence.", cast)
    assert d["characters"] == [{"id": "higgins", "action": "idle"}]  # the narration is silent: keep the model's pick


def test_grounding_knows_what_a_character_is_and_keeps_weather_out_of_calm_scenes():
    """From the second real run: a cat named Moonbeam, 'moonlit' scenes at dusk, lightning everywhere."""
    from backend.services.animation.director import ground
    cast = Cast(characters=[CastMember("moonbeam", "Moonbeam", "A curious cat with soft fur, wearing a green scarf"),
                            CastMember("whale", "Whale", "A majestic, gentle whale with playful eyes")],
                places=[CastMember("shore", "Moonlit Sky", "a full moon above an ocean and rocky shores"),
                        CastMember("storm", "Stormy Sea", "turbulent waves with distant lightning")])
    model = {"characters": [{"id": "whale", "action": "idle"}], "place": "shore", "time": "dusk", "mood": "calm",
             "effects": ["lightning"], "camera": "pan_left", "shot": "medium"}
    d = ground(model, "Under a moonlit sky by the sea, a lighthouse cat meets a lost whale.", cast)
    assert [c["id"] for c in d["characters"]] == ["moonbeam", "whale"]
    assert d["time"] == "night" and d["effects"] == ["stars"]  # no lightning, and no bubbles above the water
    d = ground({**model, "place": "storm"}, "The whale drifts far from home.", cast)
    assert d["effects"] == ["lightning"]  # the place itself is stormy


def test_continuity_avoids_back_and_forth_cameras_and_flat_shots():
    cast = _lighthouse_cast()
    ds = [{"characters": [{"id": "higgins", "action": "talk"}], "camera": c, "shot": "medium"}
          for c in ["pan_left", "pan_right"] * 3]
    out = add_continuity(ds, cast)
    cams = [d["camera"] for d in out]
    assert all(cams[i] not in cams[max(0, i - 2):i] for i in range(len(cams))), cams
    shots = [d["shot"] for d in out]
    assert not any(shots[i] == shots[i - 1] == shots[i - 2] for i in range(2, len(shots))), shots


def test_character_prompt_keeps_appearance_and_drops_setting():
    from types import SimpleNamespace

    from backend.services.animation.service import appearance_only, build_prompt
    assert appearance_only("A majestic white whale, floating near the lighthouse entrance.") == "A majestic white whale"
    assert appearance_only("A young prince in saffron robes, standing in the palace garden, holding a bow") == \
        "A young prince in saffron robes, holding a bow"
    prompt = build_prompt(SimpleNamespace(animation=None, aspect_ratio="16:9"),
                          SimpleNamespace(kind="character", look="A white whale floating near the lighthouse"))
    assert "lighthouse" not in prompt and prompt.index("plain light grey background") < prompt.index("digital painting")


def test_director_with_mock_model(env):
    scenes = [{"title": f"S{i}", "narration": f"Sentence number {i} about libraries.", "visual": ""} for i in range(4)]
    director = Director(env["llm"])
    cast, warnings = director.cast(topic="libraries", scenes=scenes)
    assert [c.key for c in cast.characters] == ["pip_the_guide"]
    assert len(cast.places) == 2 and not warnings
    directions, warnings = director.direct(scenes=scenes, cast=cast)
    assert len(directions) == 4 and not warnings
    assert all(d["place"] in {p.key for p in cast.places} for d in directions)
    assert directions[0]["characters"][0]["action"] in ("enter_left", "enter_right")


def test_director_without_model_uses_scene_plan():
    scenes = [{"title": "Ice caves", "narration": "Deep inside the ice caves.", "visual": "blue ice cave"}]
    cast, warnings = Director(None).cast(topic="ice", scenes=scenes)
    assert cast.characters == [] and cast.places[0].look == "blue ice cave" and warnings


# ------------------------------------------------------------------ cut-out

def test_cutout_keeps_the_main_subject_only():
    """A second, separate object (the lighthouse SDXL drew next to a whale) is dropped; a touching one is kept."""
    mask = np.zeros((400, 300), np.float32)
    cv2.ellipse(mask, (160, 250), (90, 60), 0, 0, 360, 1.0, -1)       # the character, near the centre
    cv2.rectangle(mask, (20, 20), (70, 160), 1.0, -1)                 # a separate tower in a corner
    cv2.circle(mask, (160, 185), 12, 1.0, -1)                         # a hat touching the head
    kept = cutout.main_subject(mask)
    assert kept[250, 160] > 0.9 and kept[185, 160] > 0.9
    assert kept[90, 45] == 0


def test_colour_key_cutout_on_plain_background(tmp_path):
    img = np.full((300, 200, 3), 200, np.uint8)
    cv2.rectangle(img, (60, 40), (140, 280), (30, 60, 200), -1)
    cv2.imwrite(str(tmp_path / "c.png"), img)
    mask = cutout._key_mask(img)
    assert mask[150, 100] > 0.9 and mask[10, 10] < 0.1
    path, method, coverage = cutout.cut_out(tmp_path / "c.png", tmp_path / "c_cut.png")
    out = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    assert out.shape[2] == 4 and coverage > 0.5
    assert out.shape[0] == pytest.approx(240, abs=12)  # trimmed to the subject; feet on the bottom edge


# ------------------------------------------------------------------ pipeline

@pytest.fixture()
def animated(env):
    from backend.providers import registry as reg
    from backend.providers.image.mock import MockImageProvider
    image = MockImageProvider()
    reg.set_overrides(image=image)
    return image


@pytest.fixture()
def client(env):
    from fastapi.testclient import TestClient

    from backend.main import create_app
    with TestClient(create_app()) as c:
        yield c


SCRIPT = ("Pip the Guide loves the old library. Every morning Pip opens the heavy doors. The shelves reach the "
          "ceiling and the lamps glow. Pip finds a map hidden in a book. The map shows a sunny meadow far away. "
          "Pip walks out into the meadow to explore. Flowers sway in the warm wind. At night the stars come out.")


def test_animated_project_prepares_and_renders(client, animated):
    from backend.tests.conftest import process_jobs
    from backend.utils.ffmpeg import probe, verify_integrity

    r = client.post("/api/projects", json={
        "input_mode": "script", "user_script": SCRIPT, "voice_id": "mock-voice", "style": "minimal",
        "resolution": 480, "fps": 24, "video_mode": "animated",
        "animation": {"art_style": "storybook", "intensity": "lively"}})
    assert r.status_code == 201, r.text
    pid = r.json()["project"]["id"]
    assert process_jobs() == ["completed"]
    d = client.get(f"/api/projects/{pid}").json()
    assert d["video_mode"] == "animated" and d["animation"] == {"art_style": "storybook", "intensity": "lively"}
    art = {a["key"]: a for a in d["art"]}
    assert set(art) == {"pip_the_guide", "sunny_meadow", "old_library"}
    assert all(a["status"] == "ready" and a["image_url"] for a in art.values())
    assert art["pip_the_guide"]["cutout_url"] and "storybook" in art["pip_the_guide"]["prompt"]
    assert len(animated.calls) == 1  # one batch, model loaded once
    for s in d["scenes"]:
        assert s["animation"]["place"] in art
        assert s["media"]["provider"] == "ai_art" and not s["media_needs_review"]

    r = client.post(f"/api/projects/{pid}/render")
    assert r.status_code in (200, 201), r.text
    assert process_jobs() == ["completed"]
    d = client.get(f"/api/projects/{pid}").json()
    render = d["renders"][0]
    path = Path(env_path(render))
    info = probe(path)
    assert (info.width, info.height) == (854, 480) and info.has_audio
    assert verify_integrity(path) == []
    credits = Path(render_attr(pid, "credits_path")).read_text()
    assert "SDXL-Lightning" in credits or "Drawn locally" in credits
    # nothing is drawn twice: a second render reuses the art and the cached clips
    assert len(animated.calls) == 1


def env_path(render: dict) -> str:
    return render_attr(render["project_id"], "path")


def render_attr(project_id: str, attr: str) -> str:
    from backend.database.session import session_scope
    from backend.models.entities import Project
    with session_scope() as s:
        p = s.get(Project, project_id)
        return getattr(sorted(p.renders, key=lambda r: r.created_at)[-1], attr)


def test_without_image_model_scenes_fall_back_to_stock_and_are_flagged(client, env):
    from backend.providers import registry as reg
    from backend.tests.conftest import process_jobs

    reg.set_overrides(image=None)
    r = client.post("/api/projects", json={"input_mode": "script", "user_script": SCRIPT, "voice_id": "mock-voice",
                                           "video_mode": "animated"})
    pid = r.json()["project"]["id"]
    assert process_jobs() == ["completed"]
    d = client.get(f"/api/projects/{pid}").json()
    assert all(a["status"] == "failed" for a in d["art"])
    assert any("could not be drawn" in w for w in d["warnings"])
    for s in d["scenes"]:
        assert s["media"]["provider"] != "ai_art"
        assert s["media_needs_review"] and "Animated background" in s["media_note"]


def test_stock_stand_in_gives_way_once_the_place_is_drawn(client, env):
    """Stock picked because a place had no art is ours to replace; media you pick yourself is yours."""
    import io

    from PIL import Image

    from backend.providers import registry as reg
    from backend.providers.image.mock import MockImageProvider
    from backend.tests.conftest import process_jobs

    reg.set_overrides(image=None)
    pid = client.post("/api/projects", json={"input_mode": "script", "user_script": SCRIPT, "voice_id": "mock-voice",
                                             "video_mode": "animated"}).json()["project"]["id"]
    process_jobs()
    first = client.get(f"/api/projects/{pid}").json()["scenes"]
    assert all(s["media"]["provider"] != "ai_art" for s in first)

    # you choose your own picture for scene 1
    buf = io.BytesIO()
    Image.new("RGB", (1600, 900), (1, 2, 3)).save(buf, "PNG")
    mine = client.post(f"/api/scenes/{first[0]['id']}/media/upload", files={"file": ("mine.png", buf.getvalue(), "image/png")})
    assert mine.status_code == 200 and mine.json()["media"]["provider"] == "upload"
    # there is nothing drawn to go back to yet
    assert client.post(f"/api/scenes/{first[0]['id']}/media/place").status_code == 400

    # the image model comes back: drawing replaces our stand-ins, but not your picture
    reg.set_overrides(image=MockImageProvider())
    client.post(f"/api/projects/{pid}/art/draw")
    assert process_jobs() == ["completed"]
    scenes = client.get(f"/api/projects/{pid}").json()["scenes"]
    assert scenes[0]["media"]["provider"] == "upload"
    for s in scenes[1:]:
        assert s["media"]["provider"] == "ai_art" and not s["media_needs_review"], s["media_note"]

    # "Use drawn place" puts the place back on scene 1
    r = client.post(f"/api/scenes/{first[0]['id']}/media/place")
    assert r.status_code == 200 and r.json()["media"]["provider"] == "ai_art"

    # moving a scene to another place shows that place at once
    places = [a for a in client.get(f"/api/projects/{pid}").json()["art"] if a["kind"] == "place"]
    scene = client.get(f"/api/projects/{pid}").json()["scenes"][1]
    other = next(p for p in places if p["key"] != scene["animation"]["place"])
    r = client.patch(f"/api/scenes/{scene['id']}", json={"animation": {**scene["animation"], "place": other["key"]}})
    assert r.status_code == 200 and r.json()["media"]["attribution"].endswith(f"({other['name']})")


def test_art_and_direction_editing(client, animated):
    from backend.tests.conftest import process_jobs

    pid = client.post("/api/projects", json={"input_mode": "script", "user_script": SCRIPT, "voice_id": "mock-voice",
                                             "video_mode": "animated"}).json()["project"]["id"]
    process_jobs()
    d = client.get(f"/api/projects/{pid}").json()
    hero = next(a for a in d["art"] if a["kind"] == "character")
    place = next(a for a in d["art"] if a["kind"] == "place")
    scene = d["scenes"][0]

    # a direction may only use this project's characters and places
    bad = client.patch(f"/api/scenes/{scene['id']}", json={"animation": {"characters": [{"id": "zorro"}], "place": place["key"]}})
    assert bad.status_code == 400 and "zorro" in bad.json()["detail"]
    ok = client.patch(f"/api/scenes/{scene['id']}", json={"animation": {
        "characters": [{"id": hero["key"], "action": "leap"}], "place": place["key"], "time": "dusk",
        "mood": "epic", "effects": ["embers"], "camera": "tilt_up", "shot": "medium"}})
    assert ok.status_code == 200, ok.text
    assert ok.json()["animation"]["source"] == "manual" and ok.json()["animation"]["characters"][0]["action"] == "leap"

    # a new look is drawn again by the next job; nothing else is redrawn
    r = client.patch(f"/api/art/{hero['id']}", json={"look": "a tall green robot with a red scarf"})
    assert r.json()["status"] == "pending"
    client.post(f"/api/projects/{pid}/art/draw")
    process_jobs()
    assert animated.calls[-1] == [hero["id"]]

    # redraw = a new take with a new seed
    client.post(f"/api/art/{hero['id']}/redraw")
    process_jobs()
    after = next(a for a in client.get(f"/api/projects/{pid}").json()["art"] if a["id"] == hero["id"])
    assert after["seed"] == hero["seed"] + 1 and after["status"] == "ready"

    # an uploaded picture replaces the art and is cut out
    img = np.full((120, 80, 3), 210, np.uint8)
    cv2.circle(img, (40, 60), 25, (10, 10, 200), -1)
    png = cv2.imencode(".png", img)[1].tobytes()
    r = client.post(f"/api/art/{hero['id']}/upload", files={"file": ("me.png", png, "image/png")})
    assert r.status_code == 200, r.text
    up = next(a for a in r.json()["art"] if a["id"] == hero["id"])
    assert up["source"] == "upload" and up["cutout_url"]

    # removing a character takes it out of every scene
    assert client.delete(f"/api/art/{hero['id']}").status_code == 204
    d = client.get(f"/api/projects/{pid}").json()
    assert all(c["id"] != hero["key"] for s in d["scenes"] for c in (s["animation"] or {}).get("characters", []))

    # changing the art style marks drawn art for redrawing; switching back to stock clears drawn backgrounds
    client.patch(f"/api/projects/{pid}", json={"animation": {"art_style": "anime", "intensity": "subtle"}})
    d = client.get(f"/api/projects/{pid}").json()
    assert all(a["status"] == "pending" for a in d["art"] if a["source"] == "generated")
    d = client.patch(f"/api/projects/{pid}", json={"video_mode": "traditional"}).json()
    assert d["video_mode"] == "traditional"
    assert all(s["media"] is None or s["media"]["provider"] != "ai_art" for s in d["scenes"])


def test_options_and_health_describe_animated_mode(client, animated):
    opts = client.get("/api/options").json()["animation"]
    assert opts["default_art_style"] == "painterly" and {a["id"] for a in opts["actions"]} == set(ACTIONS)
    health = client.get("/api/health?fresh=true").json()["animation"]
    assert health["image"]["ok"] is True and "depth" in health
