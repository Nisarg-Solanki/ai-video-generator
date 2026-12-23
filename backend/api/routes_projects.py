"""Projects, script, generation, preview and download endpoints."""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.deps import ensure_idle, get_project, mark_edited, registry_for, start_edit
from backend.api.schemas import GenerateIn, ProjectCreate, ProjectUpdate, ScriptUpdate
from backend.api.serializers import file_url, job_dict, project_detail, project_summary
from backend.database.session import get_db
from backend.models.entities import Project, RenderedVideo
from backend.services.jobs import service as jobs
from backend.services.pipeline import steps
from backend.services.renderer.service import RenderService, project_dir
from backend.services.subtitles.service import write_srt
from backend.utils.errors import AppError, ConflictError, NotFoundError
from backend.utils.text import slugify

router = APIRouter(prefix="/api", tags=["projects"])


@router.get("/projects")
def list_projects(db: Session = Depends(get_db)):
    projects = db.scalars(select(Project).order_by(Project.updated_at.desc())).all()
    return [project_summary(p) for p in projects]


@router.post("/projects", status_code=201)
def create_project(body: ProjectCreate, db: Session = Depends(get_db)):
    data = body.model_dump(exclude={"start", "caption_style", "resolution", "fps", "title", "animation"})
    project = Project(**data)
    project.animation = body.animation.model_dump() if body.video_mode == "animated" else None
    project.title = body.title.strip() or (body.topic.strip()[:80] if body.topic.strip() else "Untitled video")
    project.caption_style = body.caption_style.model_dump()
    project.render_settings = {k: v for k, v in {"resolution": body.resolution, "fps": body.fps}.items() if v}
    db.add(project)
    db.flush()
    job = None
    if body.start:
        job, _ = jobs.enqueue(db, project.id, "prepare", payload={"render": body.auto_render})
        project.status = "scripting"
    db.flush()
    db.refresh(project)
    return {"project": project_detail(project), "job": job_dict(job)}


@router.get("/projects/{project_id}")
def get_project_detail(project_id: str, db: Session = Depends(get_db)):
    return project_detail(get_project(db, project_id))


@router.patch("/projects/{project_id}")
def update_project(project_id: str, body: ProjectUpdate, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    start_edit(db, project_id)
    values = body.model_dump(exclude_unset=True)
    rs = dict(project.render_settings or {})
    for key in ("resolution", "fps"):
        if key in values:
            v = values.pop(key)
            if v:
                rs[key] = v
            else:
                rs.pop(key, None)
    if "speech_rate" in values or "voice_id" in values:
        rs.pop("fit_tempo", None)  # an explicit voice choice resets the automatic pace adjustment
        rs.pop("extra_hold", None)
    project.render_settings = rs
    if "caption_style" in values and values["caption_style"] is not None:
        values["caption_style"] = body.caption_style.model_dump()  # type: ignore[union-attr]
    if "call_to_action" in values and values["call_to_action"] is not None:
        values["call_to_action"] = values["call_to_action"].strip()
        project.script = {**(project.script or {}), "call_to_action": values["call_to_action"]}
    _apply_animation_changes(project, values.pop("video_mode", None), values.pop("animation", None))
    for k, v in values.items():
        setattr(project, k, v)
    db.flush()
    return project_detail(project)


def _apply_animation_changes(project: Project, mode: str | None, settings: dict | None) -> None:
    """Switching mode or art style invalidates the right things, and nothing more."""
    from backend.services.animation import service as anim
    from backend.services.animation.presets import normalize_settings

    if mode is not None and mode != (project.video_mode or "traditional"):
        project.video_mode = mode
        if mode == "traditional":
            anim.clear_animation(project)
        else:
            # automatic stock picks make way for drawn places; your own uploads stay
            for s in project.scenes:
                if s.media_asset is not None and s.media_asset.provider not in ("upload",):
                    s.media_asset_id, s.media_asset = None, None
                s.clip_hash = None
        if mode == "animated" and settings is None and not project.animation:
            settings = normalize_settings(None)
    if settings is not None:
        old = normalize_settings(project.animation)
        new = normalize_settings(settings)
        project.animation = new
        if new["art_style"] != old["art_style"]:
            for a in project.art_assets:
                if a.source == "generated":
                    a.status = "pending"  # redrawn in the new style by the next job
        if new != old:
            for s in project.scenes:
                s.clip_hash = None


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    job = jobs.active_job(db, project_id)
    if job is not None and job.status == "processing":
        raise ConflictError("Cancel the running job before deleting this project")
    db.delete(project)
    db.flush()
    steps.cleanup_project_files(project_id)


# ------------------------------------------------------------------------- script

@router.post("/projects/{project_id}/script/generate")
def generate_script(project_id: str, body: GenerateIn = GenerateIn(force_script=True), db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    job, created = jobs.enqueue(db, project.id, "prepare", payload={"force": body.force_script, "replan": body.replan})
    if created:
        mark_edited(db, project.id)
    if created:
        project.status = "scripting"
        project.warnings = []
    return {"job": job_dict(job), "created": created}


@router.put("/projects/{project_id}/script")
def update_script(project_id: str, body: ScriptUpdate, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    start_edit(db, project_id)
    if body.title is not None and body.title.strip():
        project.title = body.title.strip()
    script = dict(project.script or {})
    if body.call_to_action is not None:
        script["call_to_action"] = body.call_to_action.strip()
        project.call_to_action = script["call_to_action"]
    by_id = {s.id: s for s in project.scenes}
    for edit in body.scenes:
        scene = by_id.get(edit.id)
        if scene is None:
            raise NotFoundError(f"Scene {edit.id} is not part of this project")
        if scene.narration != edit.narration.strip():
            scene.narration = edit.narration.strip()
            scene.caption_cues = []
            scene.clip_hash = None
    project.script = script
    db.flush()
    return project_detail(project)


@router.post("/projects/{project_id}/scenes/generate")
def replan_scenes(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    job, created = jobs.enqueue(db, project.id, "prepare", payload={"replan": True})
    if created:
        mark_edited(db, project.id)
    return {"job": job_dict(job), "created": created}


# ------------------------------------------------------------------------- generation

@router.post("/projects/{project_id}/generate")
def generate_video(project_id: str, db: Session = Depends(get_db)):
    """One button: full pipeline for a new project, or render after scene review."""
    project = get_project(db, project_id)
    if not project.scenes:
        job, created = jobs.enqueue(db, project.id, "prepare", payload={"render": True})
    else:
        job, created = jobs.enqueue(db, project.id, "render", payload={"fit": not project.renders})
    if created:
        project.status = "rendering" if project.scenes else "scripting"
    return {"job": job_dict(job), "created": created}


@router.post("/projects/{project_id}/render")
def rerender(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    if not project.scenes:
        raise AppError("Generate the script and scenes first")
    job, created = jobs.enqueue(db, project.id, "render", payload={"fit": False})
    if created:
        project.status = "rendering"
    return {"job": job_dict(job), "created": created}


@router.post("/projects/{project_id}/voice")
def generate_voice(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    if not project.scenes:
        raise AppError("Generate the script and scenes first")
    job, created = jobs.enqueue(db, project.id, "voice")
    return {"job": job_dict(job), "created": created}


@router.post("/projects/{project_id}/subtitles")
def generate_subtitles(project_id: str, db: Session = Depends(get_db)):
    """(Re)build caption cues for every voiced scene and export a preview SRT on the current timeline."""
    project = get_project(db, project_id)
    ensure_idle(db, project_id)
    registry = registry_for(db)
    count = 0
    for scene in project.scenes:
        if scene.audio_asset is not None:
            count += len(steps.captions_for_scene(project, scene, registry))
    db.flush()
    srt = _write_preview_srt(project, registry, db)
    return {"cues": count, "srt_url": file_url(str(srt)) if srt else None}


def _write_preview_srt(project: Project, registry, db: Session) -> Path | None:
    scenes = list(project.scenes)
    if not all(s.audio_asset for s in scenes):
        return None
    items, _ = RenderService(db, registry).timeline(project, scenes)
    by_id = {s.id: s for s in scenes}
    entries = []
    for item in items:
        if item.kind == "scene":
            for cue in by_id[item.scene_id].caption_cues or []:
                base = item.start + item.narration_offset
                entries.append((base + cue["start"], base + cue["end"], cue["text"]))
    if not entries:
        return None
    return write_srt(entries, project_dir(project.id) / "exports" / "preview.srt")


@router.get("/projects/{project_id}/subtitles.srt")
def download_srt(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    latest = _latest(project)
    path = Path(latest.srt_path) if latest and latest.srt_path else _write_preview_srt(project, registry_for(db), db)
    if path is None or not path.exists():
        raise NotFoundError("No subtitles yet — generate the voice-over first")
    return FileResponse(path, media_type="application/x-subrip", filename=f"{slugify(project.title)}.srt")


def _latest(project: Project) -> RenderedVideo | None:
    return max(project.renders, key=lambda r: r.created_at) if project.renders else None


@router.get("/projects/{project_id}/video")
def stream_video(project_id: str, db: Session = Depends(get_db)):
    latest = _latest(get_project(db, project_id))
    if latest is None or not Path(latest.path).exists():
        raise NotFoundError("This project has not been rendered yet")
    return FileResponse(latest.path, media_type="video/mp4")


@router.get("/projects/{project_id}/download")
def download_latest(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    latest = _latest(project)
    if latest is None or not Path(latest.path).exists():
        raise NotFoundError("This project has not been rendered yet")
    return FileResponse(latest.path, media_type="video/mp4", filename=f"{slugify(project.title)}.mp4")


@router.get("/renders/{render_id}/download")
def download_render(render_id: str, db: Session = Depends(get_db)):
    render = db.get(RenderedVideo, render_id)
    if render is None or not Path(render.path).exists():
        raise NotFoundError("Render not found")
    project = db.get(Project, render.project_id)
    name = slugify(project.title if project else "video")
    return FileResponse(render.path, media_type="video/mp4", filename=f"{name}.mp4")


@router.get("/projects/{project_id}/timeline")
def project_timeline(project_id: str, db: Session = Depends(get_db)):
    project = get_project(db, project_id)
    items, total = RenderService(db, registry_for(db)).timeline(project, list(project.scenes))
    return {"total": total, "target": project.duration_target, "items": [i.to_dict() for i in items]}
