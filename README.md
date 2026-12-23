# AI Video Generator (local)

Turn a topic into a finished, narrated 1- or 2-minute video, **entirely on your own computer**. You need no GPU, no paid APIs and no cloud.

There are two video types:
- **Stock footage:** stock clips and images, with slow camera moves and transitions.
- **Animated:** characters and places drawn by a local image model (SDXL-Lightning), animated as a 2.5D motion comic. It has camera moves with depth parallax, characters that walk, leap or talk, weather and light effects, and a colour grade per mood. See [Animated videos](#animated-videos).

Each video has:
- neural voice-over
- word-timed captions, plus an `.srt` file
- background music that ducks under the narration
- intro and outro title cards

Before rendering you can review and edit every scene. You can regenerate one scene and re-render only that scene.

> **Project status (2026-12-22).** Version 1 is complete and was built and tested on macOS.
> - **Animated mode** is built on the local branch `mac` (not merged yet).
> - **Still planned:** Story Series, denser scene planning and 7–8 minute videos. They are written up in [docs/UPGRADE_PLAN.md](docs/UPGRADE_PLAN.md).
> - **Two machines:** development happens on both this Mac and a Windows PC. Start with [HANDOFF.md](HANDOFF.md).

![Scene editor](docs/screenshots/scenes.png)

| | |
|---|---|
| **Formats** | 9:16 (Shorts/Reels/TikTok), 16:9 (YouTube), 1:1 (feeds). 1 or 2 minutes. 480p, 720p or 1080p. |
| **Styles** | Cinematic, Vibrant, Minimal, Documentary, Dark & Dramatic |
| **Script** | Local LLM through [Ollama](https://ollama.com) (default `qwen2.5:3b`), or any OpenAI-compatible endpoint |
| **Voice** | [Piper](https://github.com/OHF-Voice/piper1-gpl) neural TTS, offline on CPU, many languages. macOS system voices as a fallback. |
| **Animated art** | [SDXL-Lightning](https://huggingface.co/ByteDance/SDXL-Lightning) (4 steps) on the Apple GPU, with Apple Vision cut-outs and [Depth Anything V2 Small](https://huggingface.co/onnx-community/depth-anything-v2-small) for parallax. Optional, about 7 GB. |
| **Media** | [Pixabay](https://pixabay.com/api/docs/) (free key, images and videos), [Pexels](https://www.pexels.com/api/) (optional free key), [Openverse](https://openverse.org) (no key, openly licensed images). You can also upload your own. |
| **Captions** | Timed from the script (exact text). Optional [faster-whisper](https://github.com/SYSTRAN/faster-whisper) INT8 word alignment. |
| **Rendering** | FFmpeg on the local machine |

## Quick start (macOS)

Requirements:
- macOS 13 or later on Apple Silicon or Intel
- 8 GB RAM (16 GB recommended)
- about 6 GB of free disk space, or about 14 GB with Animated mode
- [Homebrew](https://brew.sh)

```bash
./scripts/setup.sh               # one time: FFmpeg, Ollama + model (~2 GB), Python venv, UI deps, voices, music
./scripts/setup.sh --animation   # optional: also the image model for Animated mode (~7 GB, PyTorch included)
./start.sh                       # starts Ollama, the API, the job worker and the web UI
```

Open the **Studio** URL that `start.sh` prints (normally http://localhost:3000).

1. Go to **Settings → Stock media** and paste a **free Pixabay API key**: sign up at https://pixabay.com/api/docs/ and copy "Your API key". Then click **Test**. Without a key, only Openverse images are available, and anonymous Openverse allows only about 10 searches a day.
2. Go to **New video**: enter a topic, then pick the length, format, style and voice.
3. With *Review scenes before rendering* on (the default), the app writes the script, plans the scenes and picks media. Then:
   - **Script tab:** edit the narration.
   - **Scenes tab:** change media, on-screen text, motion, transitions or timing; regenerate a single scene; add, delete or reorder scenes.
   - **Voice & Audio tab:** change the voice, music, captions and output settings.
4. Click **Render video**. A 1-minute video takes about 1–2 minutes on an Apple M-series laptop.
5. **Preview**: watch the video, jump to any scene, and download the MP4, the subtitles (`.srt`) and the media credits.

To stop everything, run `./stop.sh`. A job interrupted by a stop resumes on the next `./start.sh`.

`./start.sh --dev` runs the UI with hot reload, for development.

## Animated videos

Choose **Animated** under *Video type* when you create a video, or switch an existing video under **Voice & Audio → Look & output**. The art style (🔶 *Painterly cinematic* by default) and the amount of motion are set in the same places.

**What happens:**
1. **Cast.** The language model casts up to 3 characters and 2–8 places for the story, each with a short description of how it looks.
2. **Direct.** For every scene it picks who is on screen and what they do, plus the place, time of day, mood, up to 3 effects, the camera move and the shot size. Rules then check the answer against the narration: the characters it names are the ones on screen, and actions, weather and time of day must fit the text. Missing answers are filled in the same way.
3. **Draw.** SDXL-Lightning draws each character and place **once per video**, so they look the same in every scene. Characters are cut out with Apple Vision; elsewhere a colour key is used. The image model runs in its own process and frees its memory when done. Only the characters and places that scenes use are drawn: 6 pictures in each real 1-minute test, mostly 16–30 s each on an M4, after a model load of up to 2 minutes.
4. **Animate.** Each scene is composited frame by frame. The place gets depth parallax from Depth Anything, characters stand on the ground with shadows and act out their action, and effects and the colour grade go on top. Longer scenes cut to a second camera move at a sentence break.
5. Captions, headlines, music, transitions and the checks are the same as for stock-footage videos.

**Time on an M4 (16 GB), measured:** a 1-minute 16:9 animated story took 5.5 and 8 minutes from topic to MP4 in two runs. Drawing the art takes most of that (3–5.5 min, including the model load); rendering takes under a minute. Re-renders reuse the art and unchanged scene clips.

**Editing:**
- **Characters & Places tab:** change how a character or place looks (it is redrawn by the next job), draw a new take with a different seed, upload your own picture (characters are cut out automatically), add or remove characters and places, or ask the AI to re-cast.
- **Scenes tab:** the *Animation* card sets the characters on screen and their actions, the place, time of day, mood, effects, camera and shot. *Use other media* puts your own picture or a stock clip in a scene; *Use drawn place* goes back.

**When the image model is missing or fails,** nothing is faked. The art is marked *failed* with the reason, the scene uses stock media and is flagged *needs review*, and once the place is drawn later the stock is replaced automatically.

## Windows

Windows is not scripted or tested yet. [HANDOFF.md](HANDOFF.md) has:
- the manual PowerShell setup and run steps (§4)
- the code changes Windows needs (§5)

Until those changes are made, set `PYTHONUTF8=1`. Without it, the voice files fail to load.

## How it works

```
 Next.js UI (:3000) ──REST + SSE──▶ FastAPI (:8000) ──▶ SQLite (data/app.db)
                                         ▲                    ▲
                                         │ files (/files)     │ jobs table (atomic claim)
                                         │                    │
                         storage/ ◀── Worker process ─────────┘
                                         │
       ┌──────────────┬──────────────┬───┴──────────┬───────────────┬──────────────┐
    Script LLM    Scene planner   Media search   Voice (Piper)   Captions       Renderer
    (Ollama)      (Ollama)        Pixabay/Pexels  + pacing        (script or     (FFmpeg)
                                  /Openverse                      whisper)
```

**Pipeline.** A *full* job runs these steps:
1. **script**: a word budget from the voice's measured speaking rate, then a rewrite, expansion or trim if the script is too long or short
2. **scenes**: keywords, on-screen text, media type, motion and transition per scene
3. **media**: search, score for relevance, download and validate
4. **voice**: per-sentence synthesis, silence trimming, pronunciation fixes
5. **captions**
6. **fit**: time-stretch the narration (0.85–1.2×) and hold scenes so the video lands near the target length
7. **render**: each scene clip is cached by a hash of its inputs; then crossfade assembly, music mixing with ducking, an embedded subtitle track, and verification of duration, streams and decode integrity

Each step is idempotent, so a retried or resumed job continues where it stopped.

**Jobs.** Jobs are rows in SQLite. A separate worker process claims them atomically. Concurrency is configurable and defaults to 1. Only one job per project runs at a time. Temporary errors (network, rate limits) are retried with increasing delays. Cancellation is cooperative. Stale jobs are recovered after a crash. Progress streams to the browser over Server-Sent Events. While a job runs, the worker stops the Mac from going to sleep when idle.

**Honest failures.** Nothing is faked:
- **Irrelevant media:** media below a relevance threshold is never used. The scene gets a generated title card, is marked *needs review*, and the reason is shown.
- **Unavailable providers:** a provider that is down, has no key, or has used up its quota is skipped with a visible note. A used-up quota is remembered until it resets.
- **Off-target length:** the project shows a note.

### Project layout

```
backend/
  api/            REST routes, SSE progress, request schemas, serializers
  models/         SQLAlchemy models: projects, scenes, media_assets, audio_assets,
                  generation_jobs, rendered_videos, provider_configs, app_settings
  providers/      pluggable adapters: llm/, media/, tts/, subtitles/, render/ + registry.py
  services/       script, scenes, media, voice, subtitles, music, renderer, pipeline, jobs, settings
  workers/        the job worker process
  tests/          unit/ and e2e/ (pytest)
frontend/         Next.js 16 + React 19 + Tailwind 4 (app/, components/, lib/)
scripts/          setup.sh, install_voices.py, generate_music.py
storage/          projects/<id>/{media,audio,clips,exports}, music/, cache/   (created at runtime)
data/             app.db (SQLite)
models/           Piper voices, Whisper models
```

### Adding another provider (e.g. a paid one later)

Each capability is an abstract class in `backend/providers/*/base.py`:

| Capability | Base class | Implement |
|---|---|---|
| Script and scenes | `LLMProvider` | `generate_json(system, prompt, schema)`, `health()` |
| Stock media | `MediaProvider` | `search(query, media_type, orientation)`, optionally `materialize()` |
| Voice | `TTSProvider` | `list_voices()`, `synthesize(text, voice_id, rate)` → samples, sample rate |
| Captions | `SubtitleProvider` | `align(segments, audio_path, language)` → word timings |
| Rendering | `RenderProvider` | `render_clip(spec)`, `assemble(spec)`, `health()` |

Add the class and register it in `backend/providers/registry.py`. Add its key or URL fields to `settings_service.py`, so they appear in Settings and are stored masked.

Services and the pipeline only use the base interfaces, so nothing else changes. For an LLM with an OpenAI-compatible API (most hosted ones), no code is needed: choose *OpenAI-compatible endpoint* in Settings.

## Tests

```bash
.venv/bin/python -m pytest                 # all tests: unit + end-to-end
.venv/bin/python -m pytest backend/tests/unit
.venv/bin/python -m pytest -m e2e          # renders real videos (about 2 min)
cd frontend && npm run lint && npx tsc --noEmit && npx next build
```

The tests use mock LLM, media and TTS providers, so they need neither network nor Ollama. They still run the real FFmpeg pipeline and, where it is installed, a real Piper voice.

The end-to-end tests generate:
- a 1-minute educational video
- a 2-minute storytelling video
- a vertical 9:16 video
- a landscape 16:9 video from a user script

They also cover:
- an animated 1-minute video (mock image model, real compositor and FFmpeg), checking that every scene is drawn and moving
- scene editing with a single-scene re-render, downloads, and resuming an interrupted job

For each video they check:
- duration (±15%) and resolution
- the AAC audio and H.264 streams
- burned-in and embedded subtitles, and the `.srt`
- a full decode with no errors
- the scene order in the timeline, checked against sampled frame colours

## Documentation

- [docs/CONFIGURATION.md](docs/CONFIGURATION.md): every environment variable and setting
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md): common problems and fixes
- [docs/PLAN.md](docs/PLAN.md): design decisions, defaults chosen for you (🔶) and the build log
- [docs/UPGRADE_PLAN.md](docs/UPGRADE_PLAN.md): the proposed upgrade (Animated Storytelling, Story Series, more scenes, transitions), waiting for approval
- [HANDOFF.md](HANDOFF.md): current status, open decisions, and how to set up and continue on Windows
- [docs/samples/](docs/samples/): a sample video generated by this app, with its subtitles and credits

## Known limitations

- **Script quality is limited by a 3B model on CPU.** Facts can be wrong, so review the script before publishing. For better writing, use a larger model, such as `ollama pull qwen2.5:7b`, which is 2–3× slower. You can also point the app at any OpenAI-compatible endpoint.
- **Model license.** `qwen2.5:3b` is under the *Qwen Research License*, which allows **non-commercial use only**. This project is for personal use, so it is fine here (decided 2026-12-22). For commercial videos, switch the model in Settings. Options include `qwen2.5:7b` or `qwen2.5:1.5b` (Apache 2.0) and `llama3.2:3b` (Llama 3.2 Community License).
- **Animated mode is a motion comic, not full animation.** Characters are flat cut-outs that slide, bob, lean, leap and turn; limbs do not move and lips do not sync. Drawn characters can vary slightly between takes; *New take* or your own picture fixes a bad one. SDXL-Lightning art is under the CreativeML OpenRAIL++-M licence, which forbids some uses (see its model card).
- **Video length.** 1 or 2 minutes. 7–8 minute videos are planned for later.
- **Word targets are approximate.** Small models miss them. The app corrects this by asking for a rewrite, then expanding short paragraphs or trimming the last sentences of overlong ones, and finally adjusting the pace. Videos usually land within ±10% of 1 or 2 minutes. A note appears when they don't.
- **Stock media relevance is keyword-based** (tags and titles), not visual. It is usually right, but check each scene. Footage is generic stock, so specific people, places or events are rarely available.
- **Media licenses travel with the video.** CC BY and CC BY-SA images (from Openverse) need attribution. Each render comes with a credits file to publish alongside it. CC BY-SA additionally requires sharing the video under the same license. Pixabay and Pexels media need no attribution.
- **Openverse without a key allows about 10 searches a day.** It is a fallback only. Use the free Pixabay key.
- **Complex scripts in burned-in captions.** Hindi, Arabic and Thai are shaped only when Pillow finds libraqm. `setup.sh` installs it with Homebrew on macOS. On Windows it is not set up yet. Narration and `.srt` files are fine either way.
- **Voices.** Piper has voices for about 40 languages, and quality varies by voice. Each voice's license is in its model card on Hugging Face (`rhasspy/piper-voices`).
- **Music.** The library contains only the five tracks generated locally (CC0), plus anything you upload with a stated license. No music is fetched from the internet.
- **No timeline editor.** Edits are per scene: narration, media, text, motion, transition and minimum length. There is no free-form trimming.
- **Single user.** There is no authentication. The API listens on 127.0.0.1 only.

## Future improvements

- Visual relevance scoring of candidate media with a small CLIP model on the CPU
- Openverse authenticated access (free registration, much higher limits)
- 7–8 minute videos (chapters, longer scripts, more scenes)
- More caption styles
- Background music from openly licensed libraries, with license metadata
- Batch generation and project templates
