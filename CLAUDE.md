# CLAUDE.md

A local AI video generator: a topic or a script becomes a narrated video with voice-over, captions and music, without paid APIs or the cloud. Two video types: **stock footage**, and **animated** (characters and places drawn by a local SDXL-Lightning model, composited as a 2.5D motion comic). It uses FastAPI, SQLite and a separate worker process for jobs, Next.js 16 for the UI, Ollama for the LLM, Piper for voice and FFmpeg for rendering.

## Read first

- **[HANDOFF.md](HANDOFF.md):** current status. Development moved from a Mac to a Windows PC on 2026-12-20, and resumed on the Mac (local branch `mac`) on 2026-12-22. Covers the remaining work (§0.2), Windows setup, the known Windows issues (§5) and open decisions (§7).
- **[docs/UPGRADE_PLAN.md](docs/UPGRADE_PLAN.md):** the upgrade plan. **Animated mode is approved and built** (§17.1, branch `mac`). Story Series, more scenes, transitions and 7–8 minute videos are **not approved yet** (long videos come later).
- **[docs/PLAN.md](docs/PLAN.md):** v1 design decisions and the defaults chosen.

## On a new machine or in a new session: start here

1. Read HANDOFF.md, then docs/UPGRADE_PLAN.md.
2. Check the setup. Some parts are not in git and have to be recreated:

   | Needed | How to get it |
   |---|---|
   | Python 3.12, Node 20 or later, FFmpeg, Ollama with the model in `.env` (default `qwen2.5:3b`) | Install them (see HANDOFF.md §4) |
   | `.env` | Copy `.env.example` |
   | Piper voices in `models/voices/` | Run `scripts/install_voices.py` |
   | Music in `storage/music/` | Run `scripts/generate_music.py` |
   | The `data/` database | Created on the first start. Never copy it between machines. |
3. On Windows, set `PYTHONUTF8=1` before running anything.
4. Run the unit tests to confirm the setup works before changing any code.
5. If the machine is not the Mac described in UPGRADE_PLAN.md §1.1 (an M4 with 16 GB RAM and no dedicated GPU), the machine-specific parts of the plan need updating. HANDOFF.md §6 lists them.

## Working rules

1. **Approval gate.** Animated mode was approved on 2026-12-22. Do not implement the rest of `docs/UPGRADE_PLAN.md` (Story Series, density, transitions, long videos) until the user explicitly approves it. That covers code, package installs, model downloads, and schema or config changes. Windows fixes from HANDOFF.md §5 are fine when the user asks for them.
2. **Defaults over questions.** When something is ambiguous, pick a sensible default, record it in the relevant doc marked 🔶, and keep going. List the flagged defaults in your summary. Ask only when a wrong guess would be expensive to undo.
3. **Keep existing generation working.** The existing unit and end-to-end tests must pass after every change.
4. **Never commit** `.env`, `data/`, `storage/`, `models/` or logs. `data/app.db` holds the API keys saved on the Settings page.
5. **Before any large download** (models, Blender, PyTorch), state its size and licence and get an OK.
6. **The user handles git.** Claude may only create a local branch, and commit when the user asks. Never push, delete or update anything in git. That rules out:
   - push, in any form;
   - deleting branches, tags, commits or stashes;
   - renaming branches;
   - changing remotes;
   - fetch or pull that updates refs;
   - reset, rebase, merge and amend.

   Read-only commands (status, log, diff, branch listing) are fine. The user also uses the VS Code Source Control UI, so check `git status -sb` and `git branch` before assuming what is checked out or committed.

## Commands

**macOS:**

```bash
./scripts/setup.sh                       # one-time: FFmpeg, Ollama + model, venv, npm, voices, music
./scripts/setup.sh --animation           # optional: PyTorch + SDXL-Lightning + depth model (~7 GB)
.venv/bin/python scripts/install_animation.py --check   # what animated mode has installed
./start.sh                               # Ollama, API :8000, worker, UI :3000 (--dev for hot reload)
./stop.sh
.venv/bin/python -m pytest backend/tests/unit
.venv/bin/python -m pytest -m e2e        # renders real videos, about 2 min
.venv/bin/python -m pytest backend/tests/unit/test_rendering.py::test_timeline_overlaps_and_narration_fits
cd frontend && npm run lint && npx tsc --noEmit && npx next build
```

**Windows (PowerShell).** There are no scripts yet; see HANDOFF.md §4 for the full setup.

```powershell
$env:PYTHONUTF8 = "1"                    # required until HANDOFF.md §5.1 is fixed
.\.venv\Scripts\uvicorn backend.main:app --host 127.0.0.1 --port 8000   # terminal 1
.\.venv\Scripts\python -m backend.workers.worker                        # terminal 2
cd frontend; npm run dev -- -p 3000                                     # terminal 3
.\.venv\Scripts\python -m pytest backend\tests\unit
```

## Architecture

```
UI (Next.js) ──REST + SSE──▶ API (FastAPI) ──enqueue──▶ generation_jobs (SQLite, WAL)
                                                              │ claimed atomically
                                                   worker → Pipeline.run → steps → RenderService
```

```
backend/
  main.py               FastAPI app; serves storage/ at /files
  api/                  routes_projects|scenes|art|jobs|system, schemas.py (request bodies),
                        serializers.py (ORM → JSON), deps.py (get_project, start_edit, …)
  models/entities.py    Project, Scene, MediaAsset, AudioAsset, GenerationJob, RenderedVideo,
                        ProviderConfig, AppSetting, ArtAsset (animated: a character or place)
  database/session.py   engine, init_db, _add_missing_columns (lightweight migration)
  providers/            llm/ media/ tts/ subtitles/ render/ image/: base.py interfaces plus mocks;
                        registry.py builds them from runtime config. image/sdxl.py runs
                        image/sdxl_runner.py in a child process (frees its ~7 GB when done)
  services/pipeline/    orchestrator.py (job type → weighted stages), steps.py (idempotent steps)
  services/             script/ scenes/ media/ voice/ subtitles/ music/ renderer/ jobs/ settings_service.py
  services/animation/   presets (enums), director (LLM cast + per-scene direction, rule fallback),
                        service (draw art, cut-outs, backgrounds), spec (direction → keyframes),
                        compositor + motion + effects (NumPy/OpenCV frames → FFmpeg), depth, cutout
  workers/worker.py     polling, run_job(), retries with backoff, resume, sleep prevention
  utils/                errors.py, ffmpeg.py (run/probe/verify), text.py, http.py
frontend/app/           create/, projects/[id]/{script,art,scenes,voice,progress,preview}, settings/
scripts/                setup.sh, install_voices.py, generate_music.py
```

**Job types:**

| Job | What it runs |
|---|---|
| `prepare` | script → scenes → media, then stops for review (unless `auto_render` is set, which turns it into `full`) |
| `render` | media → voice and captions → fit → render |
| `regenerate_scene` | Re-plans one scene |
| `scene_media` | Finds new media for one scene |
| `voice` | Voice-over and captions for every scene |
| `art` | Animated mode: draws pending characters and places, or redraws one |

In animated projects, the `media` stage is replaced by `direct` (cast and direct scenes) and `art` (draw, cut out, set backgrounds); see `animated_plan()` in `orchestrator.py`. A stock stand-in for a place that could not be drawn is marked by a `media_note` starting with `FALLBACK_NOTE`, so it is replaced once the place is drawn, while media the user picked is kept.

**Rendering:**
1. Each scene clip is cached under a hash of everything that affects its pixels. Animated scenes are first composited to `work/animated.mp4` by `services/animation/compositor.py`, then go through the same `render_clip` as stock footage.
2. Intro and outro cards are added.
3. The audio is mixed in NumPy, with the music ducked under the narration.
4. A single FFmpeg graph joins the clips with xfade and encodes the video.
5. The output is checked: duration, streams and a full decode.

## Conventions

- **Providers.** Each kind has an abstract base class in `providers/<kind>/base.py` and is registered in `providers/registry.py`. Services depend only on the base classes. Tests inject mocks with `registry.set_overrides(llm=..., media=[...], tts=...)`.
- **Pipeline steps are idempotent.** A step skips any work whose output already exists, which is how interrupted jobs resume. Keep new steps idempotent, and commit after each unit of work, such as each scene.
- **Progress and cancellation.** Weighted stages are defined in `PLANS` in `orchestrator.py`. Report progress through `JobReporter`. Cancellation is cooperative: `reporter.check()` raises `JobCancelled` or `WorkerShutdown`.
- **Errors.** Raise subclasses of `AppError` from `utils/errors.py`, with a message the user can read and an optional `detail`:

  | Error | HTTP status | Note |
  |---|---|---|
  | `NotFoundError` | 404 | |
  | `ConflictError` | 409 | |
  | `ProviderError` | 502 | |
  | `TransientError` | 503 | The worker retries with backoff |
  | `RenderError` | 500 | |
- **Database.** SQLAlchemy 2 typed models.
  - Replace JSON columns with a new value; never mutate them in place.
  - **New columns must be nullable**, because `_add_missing_columns` only adds nullable columns. Anything else needs a real migration.
  - Each project has at most one active job (a partial unique index). `jobs.enqueue` returns the existing job for an identical request.
- **Edits through the API.**
  - Call `start_edit()`. It refuses while a job is processing and stamps `edited_at`.
  - Set `scene.clip_hash = None` whenever something that affects a scene's pixels changes.
  - Bump `RENDER_VERSION` in `services/renderer/service.py` when the render output changes for the same inputs.
- **Text on video** is drawn as Pillow PNGs, because the Homebrew FFmpeg has neither `drawtext` nor libass. See `services/renderer/text_render.py`.
- **Honest failures.** Never use irrelevant media silently. Fall back to a generated title card, set `media_needs_review`, and give a note. Surface problems with `steps.add_warning(project, ...)`.
- **LLM calls.** Use `llm.generate_json(system, prompt, schema)`. The default model is small (`qwen2.5:3b`), so keep schemas small, validate the output with Pydantic, and always have a heuristic fallback. The mock LLM (`providers/llm/mock.py`) recognises schemas by their `title`.
- **Python.** Version 3.12, with `from __future__ import annotations`, type hints, and a module docstring that explains *why* the module exists.
- **Frontend.**
  - Next.js 16, React 19 and Tailwind 4. All pages are client components.
  - Call the API only through `lib/api.ts`; types live in `lib/types.ts`.
  - Use the UI primitives in `components/ui.tsx`: `Button`, `Card`, `Field`, `Input`, `Select`, `Segmented`, `Toggle`, `Modal`, `Alert` and so on.
  - **This Next.js version has breaking changes. Read `frontend/node_modules/next/dist/docs/` before writing Next.js code** (see `frontend/AGENTS.md`).
- **Docs.** Update `README.md`, `docs/CONFIGURATION.md` and `docs/TROUBLESHOOTING.md` when behaviour or settings change. Mark defaults with 🔶.

## Tests

- The `env` fixture in `backend/tests/conftest.py` gives each test isolated storage, a temporary SQLite database and mock LLM, media and TTS providers. FFmpeg is the real one.
- The `real_voice` fixture uses Piper when its voice is installed.
- `process_jobs()` runs queued jobs synchronously, as the worker would.
- Tests marked `e2e` render real videos. They check duration, streams, subtitles, decoding, and scene order by sampling frame colours.

## Gotchas

- **Windows:** without `PYTHONUTF8=1`, the Piper voice JSON files fail to load (cp1252 decoding). Fonts are macOS and Linux paths only. The scripts are bash. Details are in HANDOFF.md §5.
- **Hindi is not fully supported yet:**
  - `utils/text.py` `words()` miscounts Devanagari (its `\w` doesn't match vowel signs).
  - Speech-rate calibration always uses English text.
  - Burned-in Devanagari is shaped only when Pillow finds libraqm. It is installed on the Mac (2026-12-22); Windows does not have it yet.

  See UPGRADE_PLAN.md §2, items 12–14.
- **File paths in the database are absolute,** so never copy `data/app.db` between machines.
- **Ollama** runs with `num_ctx=4096` by default (`providers/llm/ollama.py`).
- **Openverse** without a key allows about 10 searches a day. Use a free Pixabay key.
- **`frontend/AGENTS.md`** is rewritten by `next dev`; leave its generated block alone.
