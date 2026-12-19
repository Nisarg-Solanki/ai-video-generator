# Plan, decisions and defaults

🔶 marks a default I chose without asking. Each one can be changed, and the note says where.

## Machine inspected (phase 1)

| | |
|---|---|
| Hardware | Apple M4 (10 cores), 16 GB RAM, no discrete GPU |
| Disk | about 35 GB free |
| OS | macOS 15.7 |
| Python | 3.12 (arm64, Homebrew at `/opt/homebrew`). An Intel Homebrew at `/usr/local` is also on PATH; setup prefers the ARM one. |
| Node | 22 (nvm) |
| FFmpeg | 9.1 with libx264, h264_videotoolbox, xfade, zoompan. **No libass or drawtext.** |
| LLM | Ollama 0.19 with `qwen2.5:3b`: about 45 tokens/s for JSON output on the CPU |
| TTS | `piper-tts` 1.9, five voices installed (en_US ×2, en_GB, es_ES, hi_IN) |

## Key decisions

| Decision | Why |
|---|---|
| Captions, on-screen text and title cards are drawn with **Pillow** as transparent PNGs and overlaid with FFmpeg | This FFmpeg build has no libass or drawtext. Pillow gives the same look on every machine and allows word-by-word highlighting. |
| **Per-scene clip cache** keyed by a hash of every input | Editing one scene re-renders only that scene. Unchanged clips are reused (the "regenerate one scene" requirement). |
| Jobs in **SQLite plus a separate worker process** (no Redis or Celery) | As requested. WAL mode, atomic claims, heartbeats and stale-job recovery make it safe across crashes. |
| Duration is controlled by a **word budget** from the voice's *measured* speaking rate, plus a **fit step** | Small LLMs miss word counts. The app asks for a rewrite, expands short paragraphs one by one (or trims overlong ones sentence by sentence), then time-stretches the narration (0.85–1.2×) and holds scenes a little longer. |
| Media relevance is a **token-overlap score**, with a threshold of 0.2 | Below the threshold, the scene gets a generated title card flagged *needs review*, so no unrelated footage is used. |
| Every provider sits behind an **abstract base class plus a registry** | Premium providers can be added later without touching services. |
| **Next.js `cacheComponents` is off** | Every page is a client component driven by the local API. Partial prerendering would only add Suspense boilerplate. |

## Defaults chosen for you

- 🔶 **Openverse is the keyless media fallback** (openly licensed images only). Its anonymous limit is about 10 searches a day, which a real run hit. The app now detects an exhausted quota, stops calling the API until it resets, and says so. *A free Pixabay key is still the intended main source.* (Settings → Stock media)
- 🔶 **Music is five original tracks synthesised locally** by `scripts/generate_music.py` and released as CC0. This satisfies "no copyrighted music without permission". You can add your own tracks; the upload form requires a license and a rights confirmation. (Voice & Audio → Add track)
- 🔶 **"Review scenes before rendering" is on by default.** A new project stops after script, scenes and media so you can check them; turn it off on the Create page to render in one go.
- 🔶 **Speaking speed 0.95×** by default, which sounds less rushed with Piper voices. (Create page, Voice & Audio)
- 🔶 **The duration fit range is 0.85–1.2×** narration tempo, with up to 2.5 s of extra hold per scene. Outside that range a note is shown instead of distorting the voice.
- 🔶 **One active job per project.** A second request for the same job returns the running job; a different job type gets a "busy" message. Edits are blocked while a job is processing.
- 🔶 **Output is 720p, 30 fps, libx264 `veryfast`, CRF 21, with FFmpeg capped at 4 threads.** This balances speed, quality and laptop heat. (Settings → Rendering; 1080p and VideoToolbox are available.)
- 🔶 **System fonts** (Helvetica/Arial from macOS, DejaVu as a fallback). No web fonts are downloaded.
- 🔶 **faster-whisper is optional and not installed.** Script-based caption timing is exact for text and instant. (`backend/requirements-optional.txt`, then Settings → Subtitles)
- 🔶 **The web UI moves to the next free port** if `FRONTEND_PORT` is taken. Port 3000 was in use by another app on this machine during testing. The API accepts any localhost origin; it only listens on 127.0.0.1.
- 🔶 **While a job runs, the worker holds a macOS idle-sleep assertion** (`caffeinate -i`). The laptop went to idle sleep on battery during a test and froze a script generation for 17 minutes. Closing the lid still sleeps the Mac.
- 🔶 **The default LLM is `qwen2.5:3b`, as specified.** Its license is the *Qwen Research License* (non-commercial only). For commercial use, switch to e.g. `qwen2.5:7b` or `qwen2.5:1.5b` (Apache 2.0). (Settings → Script writer)
- 🔶 **Each project keeps its last 3 renders** to limit disk use.

## Limitations accepted

- Burned-in captions for complex scripts (Devanagari, Arabic) are not shaped correctly, because Pillow lacks libraqm. The `.srt` file and the narration are correct.
- The relevance score uses keywords, not visual content.

## Phases (all done)

1. Inspect the machine
2. Architecture and project structure
3. Backend core: config, database, models, errors and the HTTP helper
4. Providers: LLM, media, TTS, subtitles and render, each with a mock
5. Services: script, scenes, media, voice, captions, music and renderer
6. Job system and worker: claims, retries, cancellation, resume, SSE
7. REST API
8. Frontend: Dashboard, Create, Script, Scenes, Media selection, Voice & Audio, Progress, Preview, My Videos, Settings
9. Unit tests
10. End-to-end tests: 1-min educational, 2-min storytelling, 9:16, 16:9, edit plus single-scene re-render, resume
11. Real runs with Ollama, Piper and Openverse, and tuning:
    - speaking-rate calibration
    - duration fit
    - text overlays
    - script expansion and trimming passes
    - quota handling
    - sleep prevention
12. Scripts (`setup.sh`, `start.sh`, `stop.sh`), documentation, sample video

## Verification (2026-12-19)

**Automated tests.** `pytest` runs 55 unit tests and 7 end-to-end tests that render real videos through FFmpeg and Piper.

**Frontend checks.**
- `tsc --noEmit` and `eslint` report no problems
- `next build` builds all 12 routes

**Real runs.** These used Ollama `qwen2.5:3b`, Piper, Openverse and FFmpeg on the M4 CPU:

| Topic | Format | Result | Time |
|---|---|---|---|
| "How honey bees make honey" | 60 s, 16:9 | 59.7 s, 6 relevant CC images | 60 s |
| "Why do cats purr" | 60 s, 9:16 | 60.0 s, word captions | 77 s |
| "How rainbows form" (created through the browser) | 60 s, 16:9 | 59.2 s | prepare 60 s, render 16 s |

For "Why do cats purr", Openverse hit its daily quota after 4 searches. The last 2 scenes got flagged title cards, as designed.

**Browser flow.** Playwright drove the real Chrome through:
1. Create
2. Progress
3. Scenes: edit and save
4. Script
5. Voice & Audio: save
6. Render
7. Preview: playback and timeline seek
8. Media search
9. My Videos and Dashboard

There were no console or page errors.

**Bugs found by the real runs and fixed:**
- *Short scripts.* The model wrote about 60% of the target. Fixed with a per-paragraph expansion pass (60% → 92–95% of target).
- *Overlong scripts.* A model that follows the inflated word request exactly overshoots. Fixed with sentence-level trimming.
- *Openverse quota.* The app waited and retried against a daily quota. It now fails fast, remembers the reset time and shows it.
- *Idle sleep.* The Mac slept in the middle of a job. Fixed with `caffeinate -i` while jobs run.
- *Overlapping text.* Captions placed at the top overlapped the scene headline. The headline now moves to the lower third.
- *Form labels.* Labels wrapping button groups made a click on a caption select the first option, and confused screen readers.
- *False "edits since this render" banner.* It now uses a real `edited_at` timestamp, added to existing databases by a small migration.
- *Busy port.* Port 3000 was in use. `start.sh` now picks the next free port.
