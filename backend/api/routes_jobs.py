"""Job status, cancellation, retry and Server-Sent Events progress streams."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.serializers import job_dict
from backend.database.session import get_db, session_scope
from backend.models.entities import GenerationJob, Project
from backend.services.jobs import service as jobs
from backend.utils.errors import NotFoundError

router = APIRouter(prefix="/api", tags=["jobs"])
TERMINAL = {"completed", "failed", "cancelled"}


@router.get("/jobs")
def list_jobs(project_id: str = "", status: str = "", limit: int = 50, db: Session = Depends(get_db)):
    q = select(GenerationJob).order_by(GenerationJob.created_at.desc()).limit(min(limit, 200))
    if project_id:
        q = q.where(GenerationJob.project_id == project_id)
    if status:
        q = q.where(GenerationJob.status == status)
    return [job_dict(j) for j in db.scalars(q)]


@router.get("/jobs/{job_id}")
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(GenerationJob, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    return job_dict(job)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, db: Session = Depends(get_db)):
    job = jobs.cancel(db, job_id)
    if job.status == "cancelled":
        project = db.get(Project, job.project_id)
        if project is not None and project.status in ("scripting", "rendering"):
            project.status = "ready" if project.scenes else "draft"
    return job_dict(job)


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: str, db: Session = Depends(get_db)):
    return job_dict(jobs.retry(db, job_id))


def _job_snapshot(job_id: str) -> dict[str, Any] | None:
    with session_scope() as s:
        job = s.get(GenerationJob, job_id)
        return job_dict(job) if job else None


def _project_snapshot(project_id: str) -> dict[str, Any] | None:
    with session_scope() as s:
        project = s.get(Project, project_id)
        if project is None:
            return None
        active = jobs.active_job(s, project_id)
        latest = active or s.scalar(select(GenerationJob).where(GenerationJob.project_id == project_id)
                                    .order_by(GenerationJob.created_at.desc()).limit(1))
        return {"project_status": project.status, "project_error": project.error, "job": job_dict(latest),
                "workers": len(jobs.live_workers(s))}


async def _stream(request: Request, snapshot, done) -> StreamingResponse:
    async def gen():
        last = None
        idle = 0
        while True:
            if await request.is_disconnected():
                break
            data = await run_in_threadpool(snapshot)
            if data is None:
                yield "event: missing\ndata: {}\n\n"
                break
            payload = json.dumps(data, default=str)
            if payload != last:
                yield f"data: {payload}\n\n"
                last = payload
                idle = 0
            else:
                idle += 1
                if idle % 20 == 0:
                    yield ": keep-alive\n\n"
            if done(data):
                break
            await asyncio.sleep(0.7)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


@router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request):
    return await _stream(request, lambda: _job_snapshot(job_id), lambda d: d["status"] in TERMINAL)


@router.get("/projects/{project_id}/events")
async def project_events(project_id: str, request: Request):
    """Streams the project's active (or most recent) job until nothing is running."""
    return await _stream(request, lambda: _project_snapshot(project_id),
                         lambda d: d["job"] is None or d["job"]["status"] in TERMINAL)
