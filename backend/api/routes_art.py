"""Characters and places of an animated project: list, edit, add, remove, redraw, upload."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from backend.api.deps import get_project, mark_edited, start_edit
from backend.api.schemas import ArtUpdate, CharacterCreate
from backend.api.serializers import art_dict, job_dict, project_detail
from backend.database.session import get_db
from backend.models.entities import ArtAsset
from backend.services.animation import service as anim
from backend.services.animation.director import _key
from backend.services.animation.presets import MAX_CHARACTERS
from backend.services.jobs import service as jobs
from backend.utils.errors import AppError, NotFoundError

router = APIRouter(prefix="/api", tags=["art"])


def _asset(db: Session, asset_id: str) -> ArtAsset:
    asset = db.get(ArtAsset, asset_id)
    if asset is None:
        raise NotFoundError("Character or place not found")
    return asset


def _animated(db: Session, project_id: str):
    project = get_project(db, project_id)
    if not project.is_animated:
        raise AppError("This video uses stock footage. Switch it to Animated in Settings first.")
    return project


@router.get("/projects/{project_id}/art")
def list_art(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    return [art_dict(a) for a in project.art_assets]


@router.post("/projects/{project_id}/art", status_code=201)
def add_art(project_id: str, body: CharacterCreate, db: Session = Depends(get_db)):
    project = _animated(db, project_id)
    start_edit(db, project_id)
    if body.kind == "character" and sum(1 for a in project.art_assets if a.kind == "character") >= MAX_CHARACTERS + 2:
        raise AppError("That is the most characters one video can hold")
    taken = {a.key for a in project.art_assets}
    asset = ArtAsset(project_id=project.id, kind=body.kind, key=_key(body.name, taken, body.kind),
                     name=body.name.strip(), look=body.look.strip(), status="pending")
    asset.seed = anim._seed(project.id, asset.key)
    project.art_assets.append(asset)
    db.flush()
    return art_dict(asset)


@router.patch("/art/{asset_id}")
def update_art(asset_id: str, body: ArtUpdate, db: Session = Depends(get_db)):
    asset = _asset(db, asset_id)
    start_edit(db, asset.project_id)
    if body.name is not None:
        asset.name = body.name.strip()
    if body.look is not None and body.look.strip() != asset.look:
        asset.look = body.look.strip()
        if asset.source == "generated":
            asset.status = "pending"  # drawn again from the new description by the next job
    db.flush()
    return art_dict(asset)


@router.delete("/art/{asset_id}", status_code=204)
def delete_art(asset_id: str, db: Session = Depends(get_db)):
    asset = _asset(db, asset_id)
    start_edit(db, asset.project_id)
    project = asset.project
    for s in project.scenes:
        d = s.animation or {}
        if asset.kind == "character" and any(c.get("id") == asset.key for c in d.get("characters", [])):
            s.animation = {**d, "characters": [c for c in d["characters"] if c.get("id") != asset.key]}
            s.clip_hash = None
        if asset.kind == "place" and d.get("place") == asset.key:
            s.animation = {**d, "place": ""}
            s.clip_hash = None
    anim._delete_files(asset)
    project.art_assets.remove(asset)
    db.flush()


@router.post("/art/{asset_id}/redraw")
def redraw_art(asset_id: str, db: Session = Depends(get_db)):
    """Draw a new take (new seed) of one character or place."""
    asset = _asset(db, asset_id)
    job, created = jobs.enqueue(db, asset.project_id, "art", payload={"asset_id": asset.id})
    if created:
        mark_edited(db, asset.project_id)
    return {"job": job_dict(job), "created": created}


@router.post("/projects/{project_id}/art/draw")
def draw_missing(project_id: str, db: Session = Depends(get_db)):
    """Draw every pending character and place and give each scene its background."""
    _animated(db, project_id)
    job, created = jobs.enqueue(db, project_id, "art")
    if created:
        mark_edited(db, project_id)
    return {"job": job_dict(job), "created": created}


@router.post("/projects/{project_id}/art/recast")
def recast(project_id: str, db: Session = Depends(get_db)):
    """Ask the language model for a new cast and new scene directions (art is redrawn as needed)."""
    _animated(db, project_id)
    job, created = jobs.enqueue(db, project_id, "prepare", payload={"recast": True})
    if created:
        mark_edited(db, project_id)
    return {"job": job_dict(job), "created": created}


@router.post("/art/{asset_id}/upload")
def upload_art(asset_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    asset = _asset(db, asset_id)
    start_edit(db, asset.project_id)
    suffix = Path(file.filename or "upload").suffix.lower()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / f"upload{suffix}"
        with open(tmp_path, "wb") as fh:
            shutil.copyfileobj(file.file, fh)
        anim.upload_art(db, asset.project, asset, tmp_path, file.filename or "upload")
    db.flush()
    return project_detail(asset.project)
