"""FastAPI application entry point.

Run: .venv/bin/uvicorn backend.main:app --port 8000
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.api import routes_art, routes_jobs, routes_projects, routes_scenes, routes_system
from backend.config import get_settings
from backend.database.session import init_db
from backend.utils.errors import AppError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="AI Video Generator", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        # the UI may run on any local port (start.sh moves to a free one); the API itself only listens on 127.0.0.1
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$",
        allow_credentials=False, allow_methods=["*"], allow_headers=["*"],
        expose_headers=["Content-Disposition", "Content-Range", "Accept-Ranges"],
    )

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError):
        body = {"detail": exc.message}
        if exc.detail:
            body["extra"] = exc.detail
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, exc: RequestValidationError):
        msgs = []
        for err in exc.errors():
            loc = ".".join(str(p) for p in err.get("loc", []) if p not in ("body",))
            msg = str(err.get("msg", "invalid value")).removeprefix("Value error, ")
            msgs.append(f"{loc}: {msg}" if loc else msg)
        return JSONResponse(status_code=422, content={"detail": "; ".join(msgs) or "Invalid request",
                                                      "errors": jsonable_errors(exc)})

    for router in (routes_system.router, routes_projects.router, routes_scenes.router, routes_jobs.router,
                   routes_art.router):
        app.include_router(router)
    # Generated media (images, clips, audio, exports). The database lives outside this folder.
    app.mount("/files", StaticFiles(directory=settings.storage_dir), name="files")
    return app


def jsonable_errors(exc: RequestValidationError) -> list[dict]:
    out = []
    for e in exc.errors():
        out.append({"loc": [str(p) for p in e.get("loc", [])], "msg": str(e.get("msg", ""))})
    return out


app = create_app()
