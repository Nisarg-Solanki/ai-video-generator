"""Persistent job queue: de-duplication, claiming, cancel, retry, recovery and transient retries."""
from __future__ import annotations

from datetime import timedelta

import pytest

from backend.database.session import session_scope
from backend.models.entities import AppSetting, GenerationJob, Project, utcnow
from backend.providers import registry as reg
from backend.providers.llm.base import LLMProvider, ProviderHealth
from backend.services.jobs import service as jobs
from backend.tests.conftest import process_jobs
from backend.utils.errors import ConflictError, JobCancelled, ProviderError, TransientError


def _project(s, **kw) -> Project:
    p = Project(topic="volcanoes", title="Volcanoes", **kw)
    s.add(p)
    s.flush()
    return p


def test_enqueue_dedupes_and_blocks_conflicting_jobs(env):
    with session_scope() as s:
        p = _project(s)
        j1, created1 = jobs.enqueue(s, p.id, "prepare")
        j2, created2 = jobs.enqueue(s, p.id, "prepare")
        assert created1 and not created2 and j1.id == j2.id
        with pytest.raises(ConflictError, match="busy"):
            jobs.enqueue(s, p.id, "render")


def test_claim_is_atomic_and_fifo(env):
    with session_scope() as s:
        a, b = _project(s), _project(s)
        ja, _ = jobs.enqueue(s, a.id, "prepare")
        jb, _ = jobs.enqueue(s, b.id, "prepare")
        ids = (ja.id, jb.id)
    with session_scope() as s:
        first = jobs.claim_next(s, "w1")
        second = jobs.claim_next(s, "w2")
        third = jobs.claim_next(s, "w3")
    assert (first, second) == ids and third is None
    with session_scope() as s:
        job = s.get(GenerationJob, first)
        assert job.status == "processing" and job.worker_id == "w1" and job.attempts == 1


def test_cancel_pending_and_processing(env):
    with session_scope() as s:
        p = _project(s)
        job, _ = jobs.enqueue(s, p.id, "prepare")
        assert jobs.cancel(s, job.id).status == "cancelled"
        job2, created = jobs.enqueue(s, p.id, "prepare")
        assert created
        job2.status = "processing"
        s.flush()
        jobs.cancel(s, job2.id)
        assert job2.cancel_requested
        reporter = jobs.JobReporter(s, job2)
        with pytest.raises(JobCancelled):
            reporter.progress(0.5, "working")


def test_retry_failed_job(env):
    with session_scope() as s:
        p = _project(s)
        job, _ = jobs.enqueue(s, p.id, "prepare")
        job.status, job.error, job.attempts = "failed", "boom", 3
        s.flush()
        again = jobs.retry(s, job.id)
        assert again.status == "pending" and again.attempts == 0 and again.error is None
        with pytest.raises(ConflictError):
            jobs.retry(s, job.id)


def test_recover_stale_jobs_after_restart(env):
    with session_scope() as s:
        p = _project(s)
        job, _ = jobs.enqueue(s, p.id, "prepare")
        job.status, job.worker_id, job.attempts = "processing", "dead-worker", 1
        s.add(AppSetting(key="worker:dead-worker", value={"last_seen": (utcnow() - timedelta(hours=1)).isoformat()}))
        jid = job.id
    with session_scope() as s:
        assert jobs.recover_stale_jobs(s, "new-worker") == 1
        job = s.get(GenerationJob, jid)
        assert job.status == "pending" and "Resuming" in job.message


class FlakyLLM(LLMProvider):
    name = "flaky"

    def __init__(self, error):
        self.error = error

    def generate_json(self, *a, **k):
        raise self.error

    def health(self):
        return ProviderHealth(False, "down")


def test_transient_failure_is_retried_then_fails_cleanly(env):
    reg.set_overrides(llm=FlakyLLM(TransientError("Ollama not reachable")))
    with session_scope() as s:
        p = _project(s)
        job, _ = jobs.enqueue(s, p.id, "prepare")
        jid, pid = job.id, p.id
    assert process_jobs(1) == ["pending"]
    with session_scope() as s:
        job = s.get(GenerationJob, jid)
        assert job.status == "pending" and job.run_after is not None and "retrying" in job.message.lower()
        job.run_after = None
        job.attempts = job.max_attempts - 1
    assert process_jobs(1) == ["failed"]
    with session_scope() as s:
        job = s.get(GenerationJob, jid)
        assert job.status == "failed" and "Ollama not reachable" in job.error
        assert s.get(Project, pid).error


def test_permanent_failure_has_meaningful_error(env):
    reg.set_overrides(llm=FlakyLLM(ProviderError("Ollama model 'qwen2.5:3b' is not installed")))
    with session_scope() as s:
        p = _project(s)
        job, _ = jobs.enqueue(s, p.id, "prepare")
        jid = job.id
    assert process_jobs(1) == ["failed"]
    with session_scope() as s:
        job = s.get(GenerationJob, jid)
        assert "not installed" in job.error
        assert any(e["status"] == "failed" for e in job.stage_log)


def test_keep_awake_holds_one_assertion_while_any_job_runs(monkeypatch):
    from backend.workers import worker as worker_mod

    started = []

    class FakeProc:
        def __init__(self, args):
            self.args, self.terminated = args, False
            started.append(self)

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(worker_mod.subprocess, "Popen", FakeProc)
    keep = worker_mod.KeepAwake()
    keep._bin = "/usr/bin/caffeinate"  # as on macOS
    with keep:
        with keep:  # two concurrent jobs share one assertion
            assert len(started) == 1 and started[0].args[:2] == ["/usr/bin/caffeinate", "-i"]
        assert not started[0].terminated
    assert started[0].terminated and keep._proc is None
