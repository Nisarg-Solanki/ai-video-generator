"""Error types shared by services. The worker uses them to decide whether to retry a job."""
from __future__ import annotations


class AppError(Exception):
    """An error with a user-facing message."""

    status_code = 400

    def __init__(self, message: str, *, detail: str | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class ProviderError(AppError):
    """A provider (LLM, media, TTS) failed permanently: bad key, missing model, invalid input."""

    status_code = 502


class TransientError(ProviderError):
    """Temporary failure (timeout, rate limit, 5xx). Jobs failing with this are retried."""

    status_code = 503


class RenderError(AppError):
    status_code = 500


class JobCancelled(Exception):
    pass
