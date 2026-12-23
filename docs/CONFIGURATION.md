# Configuration

Settings come from two places:

1. **`.env`** in the project root. `./scripts/setup.sh` creates it from `.env.example`. It holds the defaults and anything only needed at start-up: ports, paths, worker concurrency.
2. **The Settings page** in the app. Values saved there go into the local SQLite database and **override `.env`**. API keys are only ever shown masked.

After editing `.env`, restart the app with `./stop.sh && ./start.sh`. Settings-page changes apply to the next job, with no restart.

## Stock media

| Variable | Default | Notes |
|---|---|---|
| `PIXABAY_API_KEY` | empty | **Recommended.** Free key from https://pixabay.com/api/docs/ (create an account, then copy "Your API key"). Gives images and video clips under the Pixabay Content License. Free limit: 100 requests/minute. Responses are cached for 24 h, as Pixabay's terms require. |
| `PEXELS_API_KEY` | empty | Optional. Free key from https://www.pexels.com/api/. Gives images and videos under the Pexels License. Free limit: 200 requests/hour, 20,000/month. |
| `OPENVERSE_ENABLED` | `true` | Keyless fallback: openly licensed images (CC0, PDM, CC BY, CC BY-SA, with commercial use and modification allowed). No videos. **Anonymous use is limited to about 10 searches a day.** When the limit is hit, the app stops calling Openverse until it resets and tells you so. |
| `MEDIA_PROVIDER_ORDER` | `pixabay,pexels,openverse` | Search order. Providers without a key are skipped. |
| `MAX_DOWNLOAD_MB` | `120` | Downloads larger than this are refused. |
| `MEDIA_MIN_RELEVANCE` | `0.2` | Minimum keyword-match score (0–1) for automatic selection. Below it, the scene gets a generated title card and is flagged "needs review", rather than getting unrelated footage. |

## Script writer (LLM)

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `ollama` | `ollama`, `openai_compatible`, or `mock` (offline template text, for tests only). |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | |
| `OLLAMA_MODEL` | `qwen2.5:3b` | Any Ollama model that supports JSON output. Larger models (e.g. `qwen2.5:7b`) write better but are 2–3× slower on CPU. Install one with `ollama pull <name>`. |
| `LLM_TIMEOUT_SECONDS` | `300` | Upper limit for one LLM request. |
| `OPENAI_COMPATIBLE_BASE_URL` | empty | For LM Studio, a llama.cpp server, vLLM, or a paid provider you choose later, e.g. `http://127.0.0.1:1234/v1`. |
| `OPENAI_COMPATIBLE_MODEL` | empty | |
| `OPENAI_COMPATIBLE_API_KEY` | empty | Leave empty for local servers. |

## Voice

| Variable | Default | Notes |
|---|---|---|
| `TTS_PROVIDER` | `piper` | `piper` (neural, offline) or `mock` (tests). macOS system voices (`say:` voice ids) are always offered as well. |
| `DEFAULT_VOICE` | `en_US-lessac-medium` | Pre-selected on the Create page. Install more voices in Settings → Voices or with `.venv/bin/python scripts/install_voices.py <voice_id>` (`--list` shows them all). |

Pronunciation fixes (for example `AI` → `A.I.`) are edited in Settings → Pronunciation.

## Subtitles

| Variable | Default | Notes |
|---|---|---|
| `SUBTITLE_PROVIDER` | `script` | `script` times captions from the narration text and the per-sentence audio. It is instant and the text is always exact. `faster_whisper` aligns each word to the audio; first install it with `.venv/bin/pip install -r backend/requirements-optional.txt`. |
| `WHISPER_MODEL` | `base` | `tiny`, `base` or `small` (INT8 on the CPU). The model downloads on first use. |

## Animated mode

| Variable | Default | Notes |
|---|---|---|
| `IMAGE_PROVIDER` | 🔶 `sdxl_lightning` | `sdxl_lightning` draws characters and places locally. `none` switches image generation off: animated videos then use stock pictures, flagged for review. `mock` draws simple test shapes (tests only). Also on Settings → Animated mode. |
| `IMAGE_DEVICE` | `auto` | `auto` uses the Apple GPU (MPS) when PyTorch sees it, otherwise the CPU. `mps` or `cpu` forces one. On the CPU a picture takes minutes. |

The image model and depth model are not part of the core setup. Install them with `./scripts/setup.sh --animation`, which runs `pip install -r backend/requirements-animation.txt` and `scripts/install_animation.py` (about 7 GB in `models/sdxl` and `models/depth`). `scripts/install_animation.py --check` shows what is installed.

Per video, these are chosen on the Create page or under Voice & Audio → Look & output:
- **Art style:** 🔶 Painterly cinematic (default), Storybook watercolour, Anime, 3D cartoon look or Flat illustration. Changing it redraws the generated art on the next job; pictures you uploaded stay.
- **Motion:** Subtle, 🔶 Balanced (default) or Lively. It scales camera moves, character actions and effects.

Without the depth model, parallax uses a simple top-to-bottom depth gradient. Without Apple Vision (any non-Mac machine), characters are cut out with a colour key against their plain background.

## Rendering

| Variable | Default | Notes |
|---|---|---|
| `RENDER_RESOLUTION` | `720` | Short side in pixels: 480, 720 or 1080. Projects can override it. |
| `RENDER_FPS` | `30` | 24, 25 or 30. |
| `VIDEO_ENCODER` | `libx264` | `h264_videotoolbox` uses the Mac's hardware encoder: faster, slightly larger files. |
| `X264_PRESET` | `veryfast` | libx264 speed/quality trade-off. |
| `X264_CRF` | `21` | Lower means better quality and a bigger file. |
| `FFMPEG_THREADS` | `4` | Caps FFmpeg's CPU use so the computer stays responsive while rendering. |
| `FFMPEG_BIN`, `FFPROBE_BIN` | auto | Set these only if FFmpeg is not on `PATH`. |

## Worker and storage

| Variable | Default | Notes |
|---|---|---|
| `WORKER_CONCURRENCY` | `1` | Jobs run in parallel. Keep 1 on a laptop, because rendering is CPU-heavy. Only one job per project runs at a time either way. |
| `JOB_MAX_ATTEMPTS` | `3` | Retries for temporary failures (network, rate limits), with increasing delays. |
| `WORKER_POLL_INTERVAL` | `1.0` | Seconds between checks for new jobs. |
| `JOB_STALE_SECONDS` | `90` | A job whose worker has stopped sending heartbeats for this long is re-queued. |
| `STORAGE_DIR` | `./storage` | Projects, media, audio, renders and the music library. |
| `DATA_DIR` | `./data` | SQLite database (`app.db`). |
| `MODELS_DIR` | `./models` | Piper voices and Whisper models. |
| `DATABASE_URL` | `sqlite:///<DATA_DIR>/app.db` | |

## Ports

| Variable | Default | Notes |
|---|---|---|
| `BACKEND_PORT` | `8000` | The API listens on 127.0.0.1 only. |
| `FRONTEND_PORT` | `3000` | If the port is taken, `start.sh` uses the next free one and prints the URL. |
| `CORS_ORIGINS` | `http://localhost:3000,…` | Extra allowed origins. Any `localhost` or `127.0.0.1` port is always allowed. |

## Music

The library lives in `storage/music/`. `scripts/generate_music.py` creates five original tracks locally (CC0, so no permission is needed). To add your own track, use Voice & Audio → *Add track*. You must state its license and confirm that you have the rights to use it; the app never downloads music from the internet.
