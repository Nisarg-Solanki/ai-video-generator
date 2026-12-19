"""Shared helpers for route handlers."""
from __future__ import annotations

from sqlalchemy.orm import Session

from backend.models.entities import Project, Scene, utcnow
from backend.providers.registry import ProviderRegistry
from backend.services.jobs.service import active_job
from backend.services.settings_service import load_runtime_config
from backend.utils.errors import ConflictError, NotFoundError


def registry_for(session: Session) -> ProviderRegistry:
    return ProviderRegistry(load_runtime_config(session))


def get_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFoundError("Project not found")
    return project


def get_scene(session: Session, scene_id: str) -> Scene:
    scene = session.get(Scene, scene_id)
    if scene is None:
        raise NotFoundError("Scene not found")
    return scene


def ensure_idle(session: Session, project_id: str) -> None:
    """Edits are refused while a job is processing this project, to keep outputs consistent."""
    job = active_job(session, project_id)
    if job is not None and job.status == "processing":
        raise ConflictError("A job is running for this project. Wait for it to finish or cancel it, then edit.")


def mark_edited(session: Session, project_id: str) -> None:
    project = session.get(Project, project_id)
    if project is not None:
        project.edited_at = utcnow()


def start_edit(session: Session, project_id: str) -> None:
    """Every user edit: refuse while a job is processing, and remember when content last changed."""
    ensure_idle(session, project_id)
    mark_edited(session, project_id)


def reindex(project: Project) -> None:
    for i, s in enumerate(sorted(project.scenes, key=lambda x: x.index)):
        s.index = i
