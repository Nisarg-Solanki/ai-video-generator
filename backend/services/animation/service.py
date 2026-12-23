"""Animated mode steps: cast the video, direct every scene, draw the art, and give each scene
its background. Called by the pipeline (services/pipeline/steps.py) and the art API.

Art is drawn once per project and reused by every scene, which is what keeps a character
looking the same from the first scene to the last. Each step is idempotent: finished art and
directions are kept, so an interrupted job resumes where it stopped.
"""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from typing import Callable

from PIL import Image
from sqlalchemy.orm import Session

from backend.models.entities import ArtAsset, MediaAsset, Project, Scene
from backend.providers.image.base import ImageRequest
from backend.providers.registry import ProviderRegistry
from backend.services.animation import cutout
from backend.services.animation.director import Cast, CastMember, Director
from backend.services.animation.presets import ART_STYLES, NEGATIVE, normalize_settings
from backend.utils.errors import AppError, ProviderError

log = logging.getLogger(__name__)
Progress = Callable[[float, str], None]
_noop: Progress = lambda f, m: None  # noqa: E731
AI_PROVIDER = "ai_art"  # MediaAsset.provider for a scene background drawn from a place
FALLBACK_NOTE = "Animated background:"  # marks stock we picked because a place had no art
CHARACTER_SIZE = (832, 1216)
PLACE_SIZE = {"16:9": (1344, 768), "9:16": (768, 1344), "1:1": (1024, 1024)}


def art_dir(project: Project) -> Path:
    from backend.services.renderer.service import project_dir
    return project_dir(project.id) / "art"


def _seed(project_id: str, key: str, bump: int = 0) -> int:
    return int(hashlib.sha1(f"{project_id}:{key}".encode()).hexdigest()[:8], 16) % 2_000_000_000 + bump


def scene_inputs(project: Project) -> list[dict[str, str]]:
    return [{"title": s.title, "narration": s.narration, "visual": s.visual_description} for s in project.scenes]


def cast_of(project: Project) -> Cast:
    cast = Cast()
    for a in project.art_assets:
        m = CastMember(a.key, a.name, a.look)
        (cast.characters if a.kind == "character" else cast.places).append(m)
    return cast


SETTING_WORDS = re.compile(
    r"\b(near|beside|next to|in front of|behind|inside|outside|at the|in the|on the|by the|under the|over the|"
    r"around the|among|surrounded by|floating|swimming|flying over|standing (?:in|on|by|at|near)|"
    r"sitting (?:in|on|by|at|near)|against (?:a|the)|background|scenery|landscape)\b", re.IGNORECASE)


def appearance_only(look: str) -> str:
    """The parts of a character's look that describe the character, not where it is. Setting words make
    the image model paint scenery around the character ("a whale floating near the lighthouse" gets a
    lighthouse), which the cut-out then has to throw away."""
    parts = [p.strip() for p in re.split(r"[,;]|\.\s", look.strip().rstrip(".")) if p.strip()]
    kept = []
    for i, part in enumerate(parts):
        m = SETTING_WORDS.search(part)
        if m is None:
            kept.append(part)
        elif i == 0 and len(part[:m.start()].split()) >= 2:
            kept.append(part[:m.start()].strip(" -"))
    return ", ".join(kept) or look


def build_prompt(project: Project, asset: ArtAsset) -> str:
    style = ART_STYLES[normalize_settings(project.animation)["art_style"]]["prompt"]
    if asset.kind == "character":
        # the most important words first: they carry the most weight with the text encoder
        return (f"full-body character design of {appearance_only(asset.look)}, isolated on a plain light grey "
                f"background, standing, facing the viewer, centered, {style}, single character, no scenery")
    framing = "tall vertical composition" if project.aspect_ratio == "9:16" else "wide establishing shot"
    return f"{asset.look}, {framing}, empty scene with no people, {style}, highly detailed environment"


def art_size(project: Project, kind: str) -> tuple[int, int]:
    return CHARACTER_SIZE if kind == "character" else PLACE_SIZE.get(project.aspect_ratio, PLACE_SIZE["16:9"])


# ------------------------------------------------------------------ cast & directions

def sync_cast(session: Session, project: Project, cast: Cast) -> None:
    """Make the project's art rows match the cast. Unchanged characters and places keep their
    finished art; removed ones are deleted with their files."""
    wanted = {("character", m.key): m for m in cast.characters} | {("place", m.key): m for m in cast.places}
    for a in list(project.art_assets):
        m = wanted.pop((a.kind, a.key), None)
        if m is None:
            _delete_files(a)
            project.art_assets.remove(a)
            continue
        if m.look != a.look or m.name != a.name:
            a.name, a.look = m.name, m.look
            if a.source != "upload":
                a.status = "pending"
    for (kind, key), m in wanted.items():
        project.art_assets.append(ArtAsset(project_id=project.id, kind=kind, key=key, name=m.name, look=m.look,
                                           seed=_seed(project.id, key), status="pending"))
    session.flush()


def direct_scenes(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop,
                  force: bool = False, only: Scene | None = None) -> list[str]:
    """Cast the video (once) and write a direction for every scene that lacks one."""
    from backend.services.pipeline.steps import add_warning

    warnings: list[str] = []
    llm = None
    try:
        llm = registry.llm()
    except AppError as exc:
        warnings.append(f"No language model for directing: {exc.message}")
    director = Director(llm)
    scenes = list(project.scenes)
    if force or not project.art_assets:
        progress(0.1, "Casting characters and places")
        cast, w = director.cast(topic=project.topic or project.title, scenes=scene_inputs(project))
        warnings += w
        sync_cast(session, project, cast)
        session.commit()
        force = True
    cast = cast_of(project)
    targets = [only] if only is not None else [s for s in scenes if force or not s.animation]
    if targets:
        progress(0.55, f"Directing {len(targets)} scene(s)")
        if only is not None:
            directions, w = director.direct(scenes=[{"title": only.title, "narration": only.narration,
                                                     "visual": only.visual_description}], cast=cast)
            directions = {only.id: directions[0]}
        else:
            ds, w = director.direct(scenes=scene_inputs(project), cast=cast)
            directions = {s.id: d for s, d in zip(scenes, ds)}
        warnings += w
        for s in targets:
            s.animation = directions[s.id]
            s.clip_hash = None
    for msg in warnings:
        add_warning(project, msg)
    session.flush()
    return warnings


# ------------------------------------------------------------------ art

def _delete_files(a: ArtAsset) -> None:
    for p in (a.image_path, a.cutout_path):
        if p and Path(p).exists() and "/art/" in p.replace("\\", "/"):
            Path(p).unlink(missing_ok=True)


def used_keys(project: Project) -> set[tuple[str, str]]:
    keys = set()
    for s in project.scenes:
        d = s.animation or {}
        if d.get("place"):
            keys.add(("place", d["place"]))
        for c in d.get("characters", []):
            keys.add(("character", c.get("id")))
    return keys


def _ready(a: ArtAsset) -> bool:
    if a.status != "ready" or not a.image_path or not Path(a.image_path).exists():
        return False
    return a.kind != "character" or bool(a.cutout_path and Path(a.cutout_path).exists())


def _finish_character(a: ArtAsset) -> None:
    src = Path(a.image_path or "")
    dest = src.with_name(src.stem + "_cut.png")
    path, method, coverage = cutout.cut_out(src, dest)
    a.cutout_path, a.cutout_method = str(path), method
    if coverage < 0.08:
        a.error = "The cut-out found very little of the character; check the picture or upload another."


def draw_art(session: Session, project: Project, registry: ProviderRegistry, progress: Progress = _noop,
             check: Callable[[], None] | None = None, assets: list[ArtAsset] | None = None) -> list[str]:
    """Generate every pending character and place that a scene uses (or `assets` if given)."""
    from backend.services.pipeline.steps import add_warning

    used = used_keys(project)
    todo = assets if assets is not None else [a for a in project.art_assets
                                              if (a.kind, a.key) in used and not _ready(a) and a.source != "upload"]
    warnings: list[str] = []
    if not todo:
        return warnings
    provider = registry.image()
    health = provider.health() if provider is not None else None
    if provider is None or not health.ok:
        reason = health.message if health else "Image generation is switched off in Settings."
        for a in todo:
            a.status, a.error = "failed", reason
        msg = f"Characters and places could not be drawn: {reason}"
        add_warning(project, msg)
        session.flush()
        return [msg]
    try:  # the language model's memory is better spent on the image model now
        registry.llm().release()
    except AppError:
        pass
    out_dir = art_dir(project)
    requests = []
    for a in todo:
        w, h = art_size(project, a.kind)
        a.prompt = build_prompt(project, a)
        a.width, a.height = w, h
        requests.append(ImageRequest(a.id, a.prompt, NEGATIVE, w, h, a.seed, out_dir / f"{a.kind}_{a.key}_{a.seed}.png"))
    by_id = {a.id: a for a in todo}
    progress(0.02, f"Drawing {len(todo)} character(s) and place(s)")
    session.commit()

    def report(done: int, total: int, message: str) -> None:
        progress(0.05 + 0.9 * done / max(total, 1), message)

    try:
        results = provider.generate(requests, report, check)
    except ProviderError as exc:
        for a in todo:
            a.status, a.error = "failed", exc.message
        warnings.append(f"Image generation failed: {exc.message}")
        results = []
    for r in results:
        a = by_id[r.key]
        if r.path is None:
            a.status, a.error = "failed", r.error or "Image generation failed"
            warnings.append(f"Could not draw {a.kind} '{a.name}': {a.error}")
            continue
        old = a.image_path
        a.image_path, a.error, a.seconds, a.source = str(r.path), None, r.seconds, "generated"
        if old and old != a.image_path and Path(old).exists():
            Path(old).unlink(missing_ok=True)
        try:
            if a.kind == "character":
                _finish_character(a)
            a.status = "ready"
        except (ValueError, OSError) as exc:
            a.status, a.error = "failed", f"Cut-out failed: {exc}"
            warnings.append(f"Could not cut out '{a.name}': {exc}")
        _invalidate_scenes(project, a)
        session.commit()
    for msg in warnings:
        add_warning(project, msg)
    return warnings


def _invalidate_scenes(project: Project, a: ArtAsset) -> None:
    for s in project.scenes:
        d = s.animation or {}
        if (a.kind == "place" and d.get("place") == a.key) or \
                (a.kind == "character" and any(c.get("id") == a.key for c in d.get("characters", []))):
            s.clip_hash = None


def assign_backgrounds(session: Session, project: Project, registry: ProviderRegistry,
                       progress: Progress = _noop) -> None:
    """Each scene's background is its place's art. Media you picked yourself is kept; a scene
    whose place could not be drawn falls back to stock media and is flagged for review."""
    from backend.services.pipeline import steps

    places = {a.key: a for a in project.art_assets if a.kind == "place"}
    scenes = list(project.scenes)
    search = download = None
    for i, s in enumerate(scenes):
        current = s.media_asset
        has_file = current is not None and Path(current.local_path).exists()
        # store_media() resets the note, so this prefix only survives on our own stand-in
        stand_in = has_file and (s.media_note or "").startswith(FALLBACK_NOTE)
        if has_file and current.provider not in ("generated", AI_PROVIDER) and not stand_in:
            continue  # picked or uploaded by you
        place = places.get((s.animation or {}).get("place", ""))
        if place is not None and _ready(place):
            if current is not None and current.provider == AI_PROVIDER and current.local_path == place.image_path:
                continue
            _use_place(session, project, s, place)
            continue
        if stand_in:
            continue  # still no art for this place; keep the stock picked last time
        progress(i / max(len(scenes), 1), f"Finding stock media for scene {i + 1}")
        if search is None:
            search, download = steps.media_services(registry, project)
        steps.auto_media_for_scene(session, project, s, search, download)
        reason = place.error if place is not None and place.error else "its place has no art"
        s.media_note = f"{FALLBACK_NOTE} {reason}. Stock media is used instead. " + (s.media_note or "")
        s.media_needs_review = True
        session.commit()


def show_place(session: Session, project: Project, scene: Scene, force: bool = False) -> bool:
    """Put the scene's drawn place on screen now instead of waiting for the next job. Media you
    picked yourself is replaced only with force. Returns False when the place is not drawn yet."""
    key = (scene.animation or {}).get("place", "")
    place = next((a for a in project.art_assets if a.kind == "place" and a.key == key), None)
    if place is None or not _ready(place):
        return False
    current = scene.media_asset
    if current is not None and current.provider == AI_PROVIDER and current.local_path == place.image_path:
        return True
    own_choice = current is not None and current.provider not in ("generated", AI_PROVIDER) \
        and not (scene.media_note or "").startswith(FALLBACK_NOTE)
    if own_choice and not force:
        return False
    _use_place(session, project, scene, place)
    return True


def _use_place(session: Session, project: Project, scene: Scene, place: ArtAsset) -> MediaAsset:
    from backend.services.media.download import StoredMedia
    from backend.services.pipeline.steps import store_media

    src = Path(place.image_path or "")
    thumb = src.with_name(src.stem + ".thumb.jpg")
    if not thumb.exists():
        with Image.open(src) as im:
            im = im.convert("RGB")
            im.thumbnail((480, 480))
            im.save(thumb, quality=82)
    with Image.open(src) as im:
        w, h = im.size
    stored = StoredMedia(src, thumb, "image", "image/png", w, h, None, src.stat().st_size)
    asset = store_media(session, project, scene, stored, provider=AI_PROVIDER, provider_id=place.id)
    asset.query = place.name
    asset.author = "Generated locally"
    asset.license = "CreativeML OpenRAIL++-M" if place.source == "generated" else "User provided"
    asset.attribution = (f"Drawn locally with SDXL-Lightning ({place.name})" if place.source == "generated"
                         else f"Provided by the user ({place.name})")
    asset.relevance = 1.0
    return asset


def upload_art(session: Session, project: Project, asset: ArtAsset, src: Path, filename: str) -> ArtAsset:
    """Replace a character's or place's art with a picture you provide."""
    out_dir = art_dir(project)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(src) as im:
            im.load()
            img = im.convert("RGBA" if asset.kind == "character" else "RGB")
    except (OSError, ValueError) as exc:
        raise AppError(f"'{filename}' is not a picture this app can read") from exc
    img.thumbnail((2048, 2048))
    dest = out_dir / f"{asset.kind}_{asset.key}_upload_{hashlib.sha1(src.read_bytes()).hexdigest()[:8]}.png"
    img.save(dest)
    _delete_files(asset)
    asset.image_path, asset.source, asset.status, asset.error = str(dest), "upload", "ready", None
    asset.width, asset.height = img.size
    asset.cutout_path = None
    if asset.kind == "character":
        if img.mode == "RGBA" and img.getchannel("A").getextrema()[0] < 250:
            # the upload already has transparency: use it as the cut-out
            cut = dest.with_name(dest.stem + "_cut.png")
            bbox = img.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()
            (img.crop(bbox) if bbox else img).save(cut)
            asset.cutout_path, asset.cutout_method = str(cut), "upload"
        else:
            _finish_character(asset)
    _invalidate_scenes(project, asset)
    if asset.kind == "place":
        for s in project.scenes:
            if (s.animation or {}).get("place") == asset.key and (s.media_asset is None or s.media_asset.provider in
                                                                    ("generated", AI_PROVIDER)):
                _use_place(session, project, s, asset)
    session.flush()
    return asset


def redraw(asset: ArtAsset) -> None:
    """Mark an asset for a fresh drawing with a new seed (a different take of the same look)."""
    asset.seed += 1
    asset.status, asset.error, asset.source = "pending", None, "generated"


def clear_animation(project: Project) -> None:
    """Called when a project leaves Animated mode: scenes go back to stock media."""
    for s in project.scenes:
        s.clip_hash = None
        if s.media_asset is not None and s.media_asset.provider == AI_PROVIDER:
            s.media_asset_id = None
            s.media_asset = None
