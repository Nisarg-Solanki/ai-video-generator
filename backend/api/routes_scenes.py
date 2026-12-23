"""Scene editing, media replacement and per-scene regeneration."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.deps import get_project, get_scene, mark_edited, registry_for, reindex, start_edit
from backend.api.schemas import CandidateIn, RegenerateSceneIn, ReorderIn, SceneCreate, SceneUpdate
from backend.api.serializers import job_dict, media_dict, project_detail, scene_dict
from backend.database.session import get_db
from backend.models.entities import MediaAsset, Scene
from backend.providers.media.base import MediaCandidate
from backend.services.jobs import service as jobs
from backend.services.media.search import MediaSearchService
from backend.services.pipeline import steps
from backend.services.renderer.styles import get_style, orientation_for
from backend.utils.errors import AppError, NotFoundError
from backend.utils.text import extract_keywords, word_count

router = APIRouter(prefix="/api", tags=["scenes"])


def _position(scene: Scene) -> int:
    return [s.id for s in scene.project.scenes].index(scene.id)


@router.patch("/scenes/{scene_id}")
def update_scene(scene_id: str, body: SceneUpdate, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    start_edit(db, scene.project_id)
    values = body.model_dump(exclude_unset=True)
    if "narration" in values:
        values["narration"] = values["narration"].strip()
        if values["narration"] != scene.narration:
            scene.caption_cues = []
            scene.estimated_duration = round(word_count(values["narration"]) / 2.6, 2)
    if "keywords" in values and values["keywords"] is not None:
        values["keywords"] = [k.strip().lower() for k in values["keywords"] if k.strip()][:6]
    if "duration_override" in values and not values["duration_override"]:
        values["duration_override"] = None
    if "animation" in values:
        values["animation"] = _checked_direction(scene, values["animation"])
    for k, v in values.items():
        setattr(scene, k, v)
    scene.planner = "manual" if scene.planner == "heuristic" else scene.planner
    scene.clip_hash = None
    if "animation" in values and scene.project.is_animated:
        from backend.services.animation import service as anim
        anim.show_place(db, scene.project, scene)  # a new place shows at once when it is drawn
    db.flush()
    return scene_dict(scene, _position(scene))


@router.post("/scenes/{scene_id}/media/place")
def use_drawn_place(scene_id: str, db: Session = Depends(get_db)):
    """Animated mode: go back to the scene's drawn place after picking other media."""
    from backend.services.animation import service as anim

    scene = get_scene(db, scene_id)
    project = scene.project
    start_edit(db, project.id)
    if not project.is_animated:
        raise AppError("Only animated videos have drawn places")
    if not anim.show_place(db, project, scene, force=True):
        raise AppError("This scene's place is not drawn yet. Draw it on the Characters & Places page.")
    db.flush()
    return scene_dict(scene, _position(scene))


def _checked_direction(scene: Scene, direction: dict | None) -> dict | None:
    if direction is None:
        return None
    project = scene.project
    chars = {a.key for a in project.art_assets if a.kind == "character"}
    places = {a.key for a in project.art_assets if a.kind == "place"}
    unknown = [c["id"] for c in direction["characters"] if c["id"] not in chars]
    if unknown:
        raise AppError(f"Unknown character '{unknown[0]}'. Add it on the Characters page first.")
    if direction["place"] and direction["place"] not in places:
        raise AppError(f"Unknown place '{direction['place']}'. Add it on the Characters page first.")
    return {**direction, "source": "manual"}


@router.post("/projects/{project_id}/scenes", status_code=201)
def add_scene(project_id: str, body: SceneCreate, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    start_edit(db, project_id)
    scenes = list(project.scenes)
    insert_at = len(scenes)
    if body.after_scene_id:
        ids = [s.id for s in scenes]
        if body.after_scene_id not in ids:
            raise NotFoundError("Scene not found")
        insert_at = ids.index(body.after_scene_id) + 1
    for s in scenes[insert_at:]:
        s.index += 1
    style = get_style(project.style)
    scene = Scene(project_id=project.id, index=insert_at, role="body", title=body.title or "New scene",
                  narration=body.narration.strip(),
                  keywords=[k.lower() for k in body.keywords] or extract_keywords(body.narration, 3),
                  media_type="video", transition=style["transition"], planner="manual",
                  estimated_duration=round(word_count(body.narration) / 2.6, 2))
    db.add(scene)
    db.flush()
    db.refresh(project)
    return project_detail(project)


@router.delete("/scenes/{scene_id}")
def delete_scene(scene_id: str, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    project = scene.project
    start_edit(db, project.id)
    if len(project.scenes) <= 1:
        raise AppError("A video needs at least one scene")
    project.scenes.remove(scene)
    reindex(project)
    db.flush()
    return project_detail(project)


@router.post("/projects/{project_id}/scenes/reorder")
def reorder_scenes(project_id: str, body: ReorderIn, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    start_edit(db, project_id)
    by_id = {s.id: s for s in project.scenes}
    if set(body.scene_ids) != set(by_id):
        raise AppError("scene_ids must list every scene of the project exactly once")
    for i, sid in enumerate(body.scene_ids):
        by_id[sid].index = i
    db.flush()
    db.expire(project, ["scenes"])
    return project_detail(project)


@router.post("/scenes/{scene_id}/regenerate")
def regenerate_scene(scene_id: str, body: RegenerateSceneIn, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    job, created = jobs.enqueue(db, scene.project_id, "regenerate_scene", scene_id=scene.id,
                                payload=body.model_dump())
    if created:
        mark_edited(db, scene.project_id)
    return {"job": job_dict(job), "created": created}


@router.post("/scenes/{scene_id}/voice")
def regenerate_scene_voice(scene_id: str, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    start_edit(db, scene.project_id)
    registry = registry_for(db)
    steps.voice_for_scene(db, scene.project, scene, registry, force=True)
    steps.captions_for_scene(scene.project, scene, registry)
    db.flush()
    return scene_dict(scene, _position(scene))


@router.post("/scenes/{scene_id}/captions")
def regenerate_scene_captions(scene_id: str, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    start_edit(db, scene.project_id)
    steps.captions_for_scene(scene.project, scene, registry_for(db))
    scene.clip_hash = None
    db.flush()
    return scene_dict(scene, _position(scene))


# ------------------------------------------------------------------------- media

@router.get("/media/search")
def search_media(q: str, media_type: str = "video", orientation: str = "", provider: str = "",
                 project_id: str = "", db: Session = Depends(get_db)):
    if not q.strip():
        raise AppError("Enter search keywords")
    registry = registry_for(db)
    if not orientation and project_id:
        orientation = orientation_for(get_project(db, project_id).aspect_ratio)
    search = MediaSearchService(registry.media_providers(), registry.config.media_min_relevance,
                                int(registry.config.render_resolution))
    results, errors = search.search(q.strip(), "image" if media_type == "image" else "video",
                                    orientation or "horizontal", provider or None)
    available = [{"name": p.name, "images": p.supports_images, "videos": p.supports_videos}
                 for p in registry.media_providers()]
    if not available:
        errors.append("No media provider is enabled. Add a free Pixabay API key in Settings.")
    return {"results": [c.to_dict() for c in results[:60]], "errors": errors, "providers": available}


@router.post("/scenes/{scene_id}/media/select")
def select_media(scene_id: str, body: CandidateIn, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    start_edit(db, scene.project_id)
    candidate = MediaCandidate.from_dict(body.candidate)
    if candidate.provider not in registry_for(db).all_media_providers():
        raise AppError(f"Unknown media provider '{candidate.provider}'")
    steps.apply_candidate(db, scene.project, scene, candidate, registry_for(db))
    db.flush()
    return scene_dict(scene, _position(scene))


@router.post("/scenes/{scene_id}/media/upload")
def upload_media(scene_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    start_edit(db, scene.project_id)
    suffix = Path(file.filename or "upload").suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / f"upload{suffix}"
        with open(tmp_path, "wb") as fh:
            shutil.copyfileobj(file.file, fh)
        steps.apply_upload(db, scene.project, scene, tmp_path, file.filename or "upload", registry_for(db))
    db.flush()
    return scene_dict(scene, _position(scene))


@router.post("/scenes/{scene_id}/media/auto")
def auto_media(scene_id: str, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    job, created = jobs.enqueue(db, scene.project_id, "scene_media", scene_id=scene.id)
    if created:
        mark_edited(db, scene.project_id)
    return {"job": job_dict(job), "created": created}


@router.get("/scenes/{scene_id}/media/history")
def media_history(scene_id: str, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    assets = db.scalars(select(MediaAsset).where(MediaAsset.scene_id == scene.id)
                        .order_by(MediaAsset.created_at.desc())).all()
    return [media_dict(a) for a in assets if Path(a.local_path).exists()]


@router.post("/scenes/{scene_id}/media/use/{asset_id}")
def use_previous_media(scene_id: str, asset_id: str, db: Session = Depends(get_db)):
    scene = get_scene(db, scene_id)
    start_edit(db, scene.project_id)
    asset = db.get(MediaAsset, asset_id)
    if asset is None or asset.project_id != scene.project_id or not Path(asset.local_path).exists():
        raise NotFoundError("Media not found")
    scene.media_asset_id = asset.id
    scene.media_asset = asset
    scene.media_needs_review = asset.provider == "generated"
    scene.media_note = None
    scene.clip_hash = None
    db.flush()
    return scene_dict(scene, _position(scene))
