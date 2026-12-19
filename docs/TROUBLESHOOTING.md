# Troubleshooting

Logs are in `logs/`:

| File | What writes to it |
|---|---|
| `backend.log` | the API |
| `worker.log` | the job worker; most generation problems show up here |
| `frontend.log`, `frontend-build.log` | the web UI |
| `ollama.log` | Ollama, if `start.sh` started it |

The dashboard's **System status** panel and **Settings → Test** buttons check each component.

## Starting and stopping

**"Port 8000 is in use".** Another program, or an API left running from earlier, holds the port. Run `./stop.sh`. If the port is still busy, see which program holds it with `lsof -nP -iTCP:8000 -sTCP:LISTEN`, or set `BACKEND_PORT` in `.env`.

**The UI opens on port 3001 (or similar).** Port 3000 was taken by another program, so `start.sh` moved to the next free port. The URL it prints is the right one.

**"Cannot reach the backend" in the UI.** The API is not running, or the UI was built for a different API URL. Check `logs/backend.log`, then run `./stop.sh && ./start.sh`. `start.sh` rebuilds the UI whenever the API URL changes.

**The UI build failed.** Read `logs/frontend-build.log`. Delete `frontend/.next` and run `./start.sh` again. Node 20+ is required (`node -v`).

## Jobs

**A job stays "Waiting for the worker…".** The worker is not running; the Progress page says so. Check `logs/worker.log` and restart with `./stop.sh && ./start.sh`. Jobs persist in the database and continue after a restart.

**A job failed.** The Progress page shows the error and a **Retry** button. Retrying resumes from the failed step; finished work (script, media, voice-overs, rendered scenes) is reused.

**"A job is running for this project".** Edits are blocked while a job processes the project, so its output stays consistent. Wait for the job, or cancel it on the Progress page. Cancelling takes effect after the current step.

**The computer was shut down during a render.** The worker re-queues interrupted jobs on the next start (after `JOB_STALE_SECONDS`).

## Script writing (Ollama)

**"Ollama is not reachable".** Run `ollama serve`, or run `./start.sh`, which starts it. Check that `OLLAMA_URL` is right in Settings.

**"model not found".** Run `ollama pull qwen2.5:3b`, or the model named in Settings.

**Writing is slow.** The first request after a start loads the model into memory, which takes about 5–10 s. After that a 1-minute script takes roughly 20–40 s on an Apple M-series CPU, and a 2-minute script about twice that. Close other heavy apps, or choose a smaller model.

**The script is too short or too long.** Small local models often miss word targets. The app asks for a rewrite, then expands short paragraphs one at a time or trims the last sentences of overlong ones. If the result is still off, it adjusts the narration speed (0.85–1.2×) and the scene timing, and shows a note on the project. You can also edit the text in the **Script** tab.

## Stock media

**Scenes show a title card marked "needs review".** No sufficiently relevant media was found, so the app used a generated card rather than unrelated footage. Open the scene, click **Choose media**, then search with other keywords, upload your own file, or keep the card.

**"usage limit reached … resets in about N h".** A free API's quota is used up. The app stops calling that API until the quota resets. Anonymous Openverse allows only about **10 searches per day**. A free Pixabay key avoids this: about 100 requests/minute, plus a 24 h response cache.

**"rejected the request (HTTP 401/403)".** The API key is wrong or revoked. Paste it again in Settings and click **Test**.

**No video clips, only images.** Only Pixabay and Pexels provide videos, and both need a (free) key.

## Voice and subtitles

**"No Piper voices installed".** Run `.venv/bin/python scripts/install_voices.py`, or install voices in Settings → Voices.

**No neural voice for my language.** Install one in Settings → Voices (filter by language), or pick a macOS system voice.

**A word is pronounced wrongly.** Add it in Settings → Pronunciation, for example `GIF` → `jif`.

**Hindi, Arabic or other complex-script captions look wrong.** The bundled Pillow build cannot shape complex scripts (it lacks libraqm). The narration is correct and the `.srt` file is correct; only burned-in captions are affected. Turn off **Burn captions** for those languages and upload the `.srt` with the video.

**faster-whisper is not used.** Install it with `.venv/bin/pip install -r backend/requirements-optional.txt`, then select it in Settings → Subtitles. Without it, script-based timing is used.

## Rendering

**"FFmpeg not found".** Run `brew install ffmpeg`, or set `FFMPEG_BIN` in `.env`.

**Rendering is slow or the computer gets hot.** Lower `FFMPEG_THREADS`, use 720p, or switch the encoder to `h264_videotoolbox` in Settings → Rendering. Unchanged scenes are cached, so re-renders after small edits are much faster.

**The video is longer or shorter than the target.** Narration length drives the duration. Check the notes on the project, shorten or lengthen the script, or set **Fit to target duration** in Voice & Audio. The final length is usually within ±10%.

**Disk space.** Each project keeps its last three renders. Delete old projects in My Videos to free space under `storage/projects/`.

## Starting fresh

```bash
./stop.sh
rm -rf data/ storage/projects/ storage/cache/   # deletes every project; keeps voices and music
./start.sh
```
