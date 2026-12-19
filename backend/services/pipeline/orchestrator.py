"""Runs a generation job end to end: script -> scenes -> media -> voice -> subtitles -> render."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from backend.models.entities import GenerationJob, Project, Scene
from backend.providers.registry import ProviderRegistry
from backend.services.jobs.service import JobReporter
from backend.services.media.search import MediaSearchService  # noqa: F401  (re-export for typing)
from backend.services.pipeline import steps
from backend.services.renderer.service import RenderService
from backend.services.scenes.planner import ScenePlanner
from backend.utils.errors import AppError, NotFoundError
from backend.utils.text import word_count

log = logging.getLogger(__name__)

# stage weights (fractions of the whole job) per job type
PLANS: dict[str, list[tuple[str, float]]] = {
    "prepare": [("script", 0.35), ("scenes", 0.2), ("media", 0.45)],
    "full": [("script", 0.12), ("scenes", 0.06), ("media", 0.17), ("voice", 0.1), ("fit", 0.03), ("render", 0.52)],
    "render": [("media", 0.08), ("voice", 0.15), ("render", 0.77)],
    "voice": [("voice", 1.0)],
    "regenerate_scene": [("scene", 0.3), ("media", 0.3), ("voice", 0.4)],
    "scene_media": [("media", 1.0)],
}
STAGE_LABELS = {"script": "Writing script", "scenes": "Planning scenes", "media": "Finding stock media",
                "voice": "Generating voice-over & captions", "fit": "Fitting duration", "render": "Rendering video",
                "scene": "Re-planning scene"}


class Pipeline:
    def __init__(self, session: Session, registry: ProviderRegistry, reporter: JobReporter):
        self.session = session
        self.registry = registry
        self.reporter = reporter

    def run(self, job: GenerationJob) -> dict[str, Any]:
        project = self.session.get(Project, job.project_id)
        if project is None:
            raise NotFoundError("Project was deleted")
        payload = job.payload or {}
        job_type = job.job_type
        plan = list(PLANS[job_type])
        if job_type == "prepare" and (payload.get("render") or project.auto_render):
            plan = list(PLANS["full"])
            job_type = "full"
        if job_type == "render" and payload.get("fit"):
            plan = [("media", 0.08), ("voice", 0.15), ("fit", 0.03), ("render", 0.74)]
        if job_type == "regenerate_scene" and payload.get("rerender"):
            plan = [("scene", 0.15), ("media", 0.15), ("voice", 0.15), ("render", 0.55)]
        bounds: dict[str, tuple[float, float]] = {}
        acc = 0.0
        for name, weight in plan:
            bounds[name] = (acc, acc + weight)
            acc += weight

        def begin(name: str, message: str | None = None) -> None:
            a, b = bounds[name]
            self.reporter.stage(name, message or STAGE_LABELS[name], a, b)

        progress = lambda f, m: self.reporter.progress(f, m)  # noqa: E731
        result: dict[str, Any] = {}
        project.error = None

        if job_type in ("prepare", "full"):
            force = bool(payload.get("force"))
            project.status = "scripting"
            begin("script")
            if force or not project.script or not project.script.get("sections"):
                steps.generate_script(self.session, project, self.registry, progress)
                self.reporter.stage_done(f"Script ready: {project.script.get('words')} words")
            else:
                self.reporter.stage_done("Using existing script")
            begin("scenes")
            if force or payload.get("replan") or not project.scenes:
                steps.plan_scenes(self.session, project, self.registry, progress)
                self.reporter.stage_done(f"{len(project.scenes)} scenes planned")
            else:
                self.reporter.stage_done("Using existing scenes")
            begin("media")
            steps.ensure_media(self.session, project, self.registry, progress)
            review = sum(1 for s in project.scenes if s.media_needs_review)
            self.reporter.stage_done(f"Media ready ({review} scene(s) need review)" if review else "Media ready")
            project.status = "ready"
            if job_type == "prepare":
                return {"scenes": len(project.scenes)}

        if job_type == "regenerate_scene":
            scene = self._scene(job.scene_id)
            begin("scene")
            self._regenerate_scene(project, scene, payload)
            self.reporter.stage_done("Scene re-planned")
            begin("media")
            if payload.get("new_media", True):
                search, download = steps.media_services(self.registry, project)
                steps.auto_media_for_scene(self.session, project, scene, search, download, avoid_current=True)
            self.reporter.stage_done()
            begin("voice")
            steps.voice_for_scene(self.session, project, scene, self.registry)
            steps.captions_for_scene(project, scene, self.registry)
            self.reporter.stage_done()
            if not payload.get("rerender"):
                return {"scene_id": scene.id}

        if job_type == "scene_media":
            scene = self._scene(job.scene_id)
            begin("media")
            search, download = steps.media_services(self.registry, project)
            asset = steps.auto_media_for_scene(self.session, project, scene, search, download, avoid_current=True)
            self.reporter.stage_done()
            return {"scene_id": scene.id, "media_asset_id": asset.id, "needs_review": scene.media_needs_review}

        if job_type == "voice":
            begin("voice")
            steps.ensure_voice_and_captions(self.session, project, self.registry, progress)
            self.reporter.stage_done()
            return {"scenes": len(project.scenes)}

        if job_type == "render":
            begin("media")
            steps.ensure_media(self.session, project, self.registry, progress)
            self.reporter.stage_done()

        if job_type in ("full", "render"):
            begin("voice")
            steps.ensure_voice_and_captions(self.session, project, self.registry, progress)
            self.reporter.stage_done()
        if "fit" in bounds:
            begin("fit")
            steps.fit_to_duration(self.session, project, self.registry, progress)
            self.reporter.stage_done()

        if "render" in bounds:
            project.status = "rendering"
            begin("render")
            video = RenderService(self.session, self.registry).render(project, job.id, progress)
            project.status = "completed"
            self.reporter.stage_done(f"Rendered {video.duration:.1f}s video")
            result = {"render_id": video.id, "duration": video.duration, "path": video.path}
        return result

    def _scene(self, scene_id: str | None) -> Scene:
        scene = self.session.get(Scene, scene_id) if scene_id else None
        if scene is None:
            raise NotFoundError("Scene not found")
        return scene

    def _regenerate_scene(self, project: Project, scene: Scene, payload: dict[str, Any]) -> None:
        scenes = list(project.scenes)
        idx = scenes.index(scene)
        prev_n = scenes[idx - 1].narration if idx > 0 else ""
        next_n = scenes[idx + 1].narration if idx + 1 < len(scenes) else ""
        try:
            llm = self.registry.llm()
            out = ScenePlanner(llm).regenerate(
                topic=project.topic or project.title, narration=scene.narration, prev_narration=prev_n,
                next_narration=next_n, style=project.style, aspect_ratio=project.aspect_ratio,
                rewrite_narration=bool(payload.get("rewrite_narration")))
        except AppError as exc:
            if payload.get("rewrite_narration"):
                raise
            self.reporter.log(f"LLM unavailable, keeping visuals plan: {exc.message}", "warning")
            return
        planned = out["planned"]
        scene.narration = out["narration"]
        scene.title = planned.title or scene.title
        scene.visual_description = planned.visual_description or scene.visual_description
        if planned.keywords:
            scene.keywords = planned.keywords
        scene.media_type = planned.media_type
        if scene.role != "hook" or idx > 0:
            scene.text_overlay = planned.text_overlay[:200]
        scene.planner = "llm"
        scene.estimated_duration = round(word_count(scene.narration) / 2.6, 2)
        scene.clip_hash = None
