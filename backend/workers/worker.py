"""Persistent job worker.

Run: .venv/bin/python -m backend.workers.worker
Polls the SQLite job table, processes up to WORKER_CONCURRENCY jobs at once (default 1, because
rendering is CPU-bound), re-queues interrupted jobs on start-up and on SIGTERM so they resume.
"""
from __future__ import annotations

import logging
import os
import signal
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback

from backend.config import get_settings
from backend.database.session import init_db, session_scope
from backend.models.entities import GenerationJob, Project
from backend.providers.registry import ProviderRegistry
from backend.services.jobs import service as jobs
from backend.services.pipeline.orchestrator import Pipeline
from backend.services.settings_service import load_runtime_config
from backend.utils.errors import AppError, JobCancelled, TransientError

log = logging.getLogger("worker")


def run_job(job_id: str, stop_event: threading.Event | None = None) -> str:
    """Process one claimed job. Returns its final status. Also used directly by tests."""
    with session_scope() as session:
        job = session.get(GenerationJob, job_id)
        if job is None:
            return "missing"
        registry = ProviderRegistry(load_runtime_config(session))
        reporter = jobs.JobReporter(session, job, stop_event)
        project_id = job.project_id
        try:
            result = Pipeline(session, registry, reporter).run(job)
            jobs.mark_finished(session, job, "completed", message="Completed", result=result)
            session.commit()
            return "completed"
        except jobs.WorkerShutdown:
            session.rollback()
            job = session.get(GenerationJob, job_id)
            jobs.mark_finished(session, job, "pending", message="Interrupted by shutdown — will resume")
            job.worker_id = None
            job.attempts = max(job.attempts - 1, 0)
            session.commit()
            return "pending"
        except JobCancelled:
            session.rollback()
            job = session.get(GenerationJob, job_id)
            jobs.mark_finished(session, job, "cancelled", message="Cancelled")
            _project_after_failure(session, project_id, None)
            session.commit()
            return "cancelled"
        except TransientError as exc:
            session.rollback()
            job = session.get(GenerationJob, job_id)
            if job.attempts < job.max_attempts:
                delay = 10 * (2 ** (job.attempts - 1))
                jobs.mark_finished(session, job, "pending", message=f"Temporary problem, retrying in {delay}s: {exc.message}",
                                   retry_in=delay)
                job.worker_id = None
                session.commit()
                return "pending"
            jobs.mark_finished(session, job, "failed", error=_describe(exc), message="Failed")
            _project_after_failure(session, project_id, exc.message)
            session.commit()
            return "failed"
        except AppError as exc:
            session.rollback()
            job = session.get(GenerationJob, job_id)
            jobs.mark_finished(session, job, "failed", error=_describe(exc), message="Failed")
            _project_after_failure(session, project_id, exc.message)
            session.commit()
            return "failed"
        except Exception as exc:  # noqa: BLE001 — never let one job kill the worker
            log.error("job %s crashed:\n%s", job_id, traceback.format_exc())
            session.rollback()
            job = session.get(GenerationJob, job_id)
            jobs.mark_finished(session, job, "failed", error=f"Unexpected error: {exc.__class__.__name__}: {exc}",
                               message="Failed")
            _project_after_failure(session, project_id, f"Unexpected error: {exc}")
            session.commit()
            return "failed"


def _describe(exc: AppError) -> str:
    return exc.message + (f"\n\nDetails: {exc.detail}" if exc.detail else "")


def _project_after_failure(session, project_id: str, error: str | None) -> None:
    project = session.get(Project, project_id)
    if project is None:
        return
    project.error = error
    if project.status in ("scripting", "rendering"):
        if not project.scenes:
            project.status = "failed" if error else "draft"
        elif any(r for r in project.renders):
            project.status = "completed"
        else:
            project.status = "ready"


class KeepAwake:
    """Holds a macOS idle-sleep assertion (`caffeinate -i`) while at least one job is running.

    Laptops otherwise sleep after a few idle minutes and freeze a long render. Closing the lid still
    sleeps the Mac (by design); the job then continues when it wakes up.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self._proc: subprocess.Popen | None = None
        self._bin = shutil.which("caffeinate") if sys.platform == "darwin" else None

    def __enter__(self) -> "KeepAwake":
        with self._lock:
            self._active += 1
            if self._bin and self._proc is None:
                try:  # -w: the assertion also ends if the worker process dies
                    self._proc = subprocess.Popen([self._bin, "-i", "-w", str(os.getpid())])
                except OSError as exc:
                    log.debug("caffeinate unavailable: %s", exc)
        return self

    def __exit__(self, *_exc) -> None:
        with self._lock:
            self._active -= 1
            if self._active == 0 and self._proc is not None:
                self._proc.terminate()
                self._proc.wait(timeout=5)
                self._proc = None


class Worker:
    def __init__(self, concurrency: int | None = None):
        self.settings = get_settings()
        self.concurrency = max(1, concurrency or self.settings.worker_concurrency)
        self.worker_id = f"{socket.gethostname()}-{os.getpid()}"
        self.stop_event = threading.Event()
        self.keep_awake = KeepAwake()

    def heartbeat(self) -> None:
        with session_scope() as s:
            jobs.register_worker(s, self.worker_id, {"pid": os.getpid(), "concurrency": self.concurrency})

    def _heartbeat_loop(self) -> None:
        while not self.stop_event.wait(10):
            try:
                self.heartbeat()
            except Exception as exc:  # noqa: BLE001 — database briefly locked; try again next tick
                log.debug("heartbeat failed: %s", exc)

    def _loop(self, slot: int) -> None:
        while not self.stop_event.is_set():
            try:
                with session_scope() as s:
                    job_id = jobs.claim_next(s, self.worker_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("claim failed: %s", exc)
                job_id = None
            if job_id is None:
                self.stop_event.wait(self.settings.worker_poll_interval)
                continue
            log.info("[slot %s] processing job %s", slot, job_id)
            started = time.time()
            with self.keep_awake:
                status = run_job(job_id, self.stop_event)
            log.info("[slot %s] job %s -> %s (%.1fs)", slot, job_id, status, time.time() - started)

    def run(self) -> None:
        init_db()
        self.heartbeat()
        with session_scope() as s:
            recovered = jobs.recover_stale_jobs(s, self.worker_id)
        if recovered:
            log.info("re-queued %s interrupted job(s)", recovered)
        threads = [threading.Thread(target=self._loop, args=(i,), daemon=True) for i in range(self.concurrency)]
        threads.append(threading.Thread(target=self._heartbeat_loop, daemon=True))
        for t in threads:
            t.start()
        log.info("worker %s started (concurrency=%s)", self.worker_id, self.concurrency)
        try:
            while not self.stop_event.is_set():
                time.sleep(0.5)
        finally:
            for t in threads[:-1]:
                t.join(timeout=30)
            log.info("worker stopped")

    def stop(self, *_args) -> None:
        log.info("stopping worker…")
        self.stop_event.set()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    worker = Worker()
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    worker.run()


if __name__ == "__main__":
    main()
