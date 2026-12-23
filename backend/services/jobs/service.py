"""Persistent SQLite job queue: enqueue with de-duplication, atomic claiming, retries, recovery."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models.entities import AppSetting, GenerationJob, utcnow
from backend.utils.errors import ConflictError, JobCancelled, NotFoundError

log = logging.getLogger(__name__)
ACTIVE = ("pending", "processing")
JOB_TYPES = {"prepare", "render", "full", "regenerate_scene", "scene_media", "voice", "art"}
JOB_LABELS = {"prepare": "Script & scenes", "render": "Render video", "full": "Generate video",
              "regenerate_scene": "Regenerate scene", "scene_media": "Find new media", "voice": "Voice-over",
              "art": "Draw characters & places"}


class WorkerShutdown(Exception):
    """Raised inside a job when the worker is stopping; the job is re-queued and resumes later."""


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def active_job(session: Session, project_id: str) -> GenerationJob | None:
    return session.scalar(select(GenerationJob).where(GenerationJob.project_id == project_id,
                                                      GenerationJob.status.in_(ACTIVE)))


def enqueue(session: Session, project_id: str, job_type: str, *, scene_id: str | None = None,
            payload: dict[str, Any] | None = None) -> tuple[GenerationJob, bool]:
    """Returns (job, created). An identical active job is returned instead of creating a duplicate;
    a different active job on the same project raises ConflictError."""
    if job_type not in JOB_TYPES:
        raise ValueError(f"unknown job type {job_type}")
    existing = active_job(session, project_id)
    if existing is not None:
        if existing.job_type == job_type and existing.scene_id == scene_id:
            return existing, False
        raise ConflictError(f"This project is busy: '{JOB_LABELS.get(existing.job_type, existing.job_type)}' "
                            f"is {existing.status}. Wait for it to finish or cancel it.")
    job = GenerationJob(project_id=project_id, job_type=job_type, scene_id=scene_id, payload=payload or {},
                        max_attempts=get_settings().job_max_attempts, message="Waiting for worker")
    session.add(job)
    try:
        session.flush()
    except IntegrityError:  # another request won the race for this project's active slot
        session.rollback()
        existing = active_job(session, project_id)
        if existing is not None:
            return existing, False
        raise
    return job, True


def claim_next(session: Session, worker_id: str) -> str | None:
    now = utcnow()
    candidates = session.scalars(
        select(GenerationJob.id).where(GenerationJob.status == "pending",
                                       or_(GenerationJob.run_after.is_(None), GenerationJob.run_after <= now))
        .order_by(GenerationJob.created_at).limit(5)).all()
    for job_id in candidates:
        res = session.execute(
            update(GenerationJob).where(GenerationJob.id == job_id, GenerationJob.status == "pending")
            .values(status="processing", worker_id=worker_id, started_at=now, heartbeat_at=now,
                    attempts=GenerationJob.attempts + 1, message="Starting", updated_at=now))
        session.commit()
        if res.rowcount == 1:
            return job_id
    return None


def cancel(session: Session, job_id: str) -> GenerationJob:
    job = session.get(GenerationJob, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    if job.status == "pending":
        job.status, job.finished_at, job.message = "cancelled", utcnow(), "Cancelled before it started"
    elif job.status == "processing":
        job.cancel_requested = True
        job.message = "Cancelling after the current step…"
    return job


def retry(session: Session, job_id: str) -> GenerationJob:
    job = session.get(GenerationJob, job_id)
    if job is None:
        raise NotFoundError("Job not found")
    if job.status not in ("failed", "cancelled"):
        raise ConflictError("Only failed or cancelled jobs can be retried")
    other = active_job(session, job.project_id)
    if other is not None:
        raise ConflictError("The project already has an active job")
    job.status, job.error, job.attempts, job.cancel_requested = "pending", None, 0, False
    job.progress, job.stage, job.message, job.run_after, job.finished_at = 0.0, "queued", "Retry queued", None, None
    return job


def register_worker(session: Session, worker_id: str, info: dict[str, Any]) -> None:
    key = f"worker:{worker_id}"
    row = session.get(AppSetting, key)
    value = {**info, "last_seen": utcnow().isoformat()}
    if row is None:
        session.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def live_workers(session: Session, max_age: float = 30) -> list[dict[str, Any]]:
    out = []
    now = utcnow()
    for row in session.scalars(select(AppSetting).where(AppSetting.key.like("worker:%"))):
        try:
            seen = datetime.fromisoformat(row.value["last_seen"])
        except (KeyError, TypeError, ValueError):
            continue
        if (now - _aware(seen)).total_seconds() <= max_age:  # type: ignore[operator]
            out.append({"id": row.key.split(":", 1)[1], **row.value})
    return out


def recover_stale_jobs(session: Session, current_worker: str) -> int:
    """Re-queue jobs left 'processing' by a worker that is no longer alive (crash or restart)."""
    alive = {w["id"] for w in live_workers(session, max_age=get_settings().job_stale_seconds)} - {current_worker}
    count = 0
    for job in session.scalars(select(GenerationJob).where(GenerationJob.status == "processing")):
        if job.worker_id in alive:
            continue
        if job.attempts >= job.max_attempts:
            job.status, job.finished_at = "failed", utcnow()
            job.error = "The worker stopped while processing this job and the retry limit was reached."
        else:
            job.status, job.worker_id = "pending", None
            job.message = "Resuming after restart — finished steps are kept"
            _log(job, "resume", "Re-queued after worker restart")
        count += 1
    session.commit()
    return count


def _log(job: GenerationJob, stage: str, message: str, status: str = "info") -> None:
    entry = {"ts": utcnow().isoformat(), "stage": stage, "status": status, "message": message}
    job.stage_log = [*(job.stage_log or []), entry][-200:]


class JobReporter:
    """Writes progress to the job row using the pipeline's own session (one SQLite writer per thread)."""

    def __init__(self, session: Session, job: GenerationJob, stop_event: threading.Event | None = None,
                 min_interval: float = 0.4):
        self.session = session
        self.job = job
        self.stop_event = stop_event
        self.min_interval = min_interval
        self._last_write = 0.0
        self._stage_range = (0.0, 1.0)
        self._stage = "queued"

    def stage(self, name: str, message: str, start: float, end: float) -> None:
        self._stage, self._stage_range = name, (start, end)
        self.job.stage = name
        _log(self.job, name, message, "started")
        self._write(start, message, force=True)

    def progress(self, fraction: float, message: str | None = None) -> None:
        a, b = self._stage_range
        self._write(a + (b - a) * min(max(fraction, 0.0), 1.0), message)

    def stage_done(self, message: str = "") -> None:
        _log(self.job, self._stage, message or "completed", "completed")
        self._write(self._stage_range[1], message or None, force=True)

    def log(self, message: str, status: str = "info") -> None:
        _log(self.job, self._stage, message, status)

    def _write(self, pct: float, message: str | None, force: bool = False) -> None:
        import time

        now = time.monotonic()
        self.job.progress = round(max(self.job.progress or 0.0, pct * 100), 1)
        if message:
            self.job.message = message
        self.job.heartbeat_at = utcnow()
        if force or now - self._last_write >= self.min_interval:
            self.session.commit()
            self._last_write = now
        self.check()

    def check(self) -> None:
        if self.stop_event is not None and self.stop_event.is_set():
            raise WorkerShutdown()
        self.session.refresh(self.job, attribute_names=["cancel_requested"])
        if self.job.cancel_requested:
            raise JobCancelled()


def mark_finished(session: Session, job: GenerationJob, status: str, *, error: str | None = None,
                  message: str = "", result: dict[str, Any] | None = None, retry_in: float | None = None) -> None:
    job.finished_at = utcnow() if status != "pending" else None
    job.status = status
    job.error = error
    if message:
        job.message = message
    if result is not None:
        job.result = result
    if status == "completed":
        job.progress = 100.0
    if retry_in is not None:
        job.run_after = utcnow() + timedelta(seconds=retry_in)
    _log(job, job.stage, error or message or status, status if status != "pending" else "retry")
