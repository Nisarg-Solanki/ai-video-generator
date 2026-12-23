# Handoff: continuing on the Mac and the Windows PC

The project moved from a Mac to a Windows PC on 2026-12-20. On 2026-12-22 work resumed on the Mac as well, on the local branch `mac`. This file records:
- what has been done;
- what is still left to do ([§0](#0-continuing-on-the-mac-branch-mac));
- what is waiting for a decision;
- what has to change for Windows.

Read it before anything else, then read [docs/UPGRADE_PLAN.md](docs/UPGRADE_PLAN.md).

🔶 marks a default that was chosen without asking; any of them can be changed.

---

## 0. Continuing on the Mac (branch `mac`)

### 0.1 Where things stand (2026-12-22)

- **App v1** (stock-footage videos) is finished and unchanged in behaviour.
- **Animated mode is built** on the local branch `mac`, and **not committed yet**. You asked for "animated video, not just slides with background video". Your answers to the plan's questions are in [UPGRADE_PLAN.md §17.1](docs/UPGRADE_PLAN.md#171-answers-and-what-was-built-2026-12-22):
  - personal use only, so `qwen2.5:3b` stays;
  - SDXL-Lightning for the art;
  - Painterly cinematic as the default style;
  - Blender skipped;
  - **7–8 minute videos later, not now**.
- **Tests:** 94 unit tests (55 from v1 plus 39 for animated mode) and 8 end-to-end tests pass. One of them renders a 1-minute animated video with the mock image model and the real compositor and FFmpeg. Frontend lint, type check and build pass.
- **Installed on this Mac for animated mode:**
  - PyTorch with MPS, diffusers, transformers, OpenCV, Apple Vision (pyobjc) and libraqm;
  - the models in `models/sdxl` and `models/depth`, about 7 GB, not in git.

  `./scripts/setup.sh --animation` reinstalls them on another Mac.

**Real runs on this Mac (2026-12-22),** with qwen2.5:3b, SDXL-Lightning, Piper and FFmpeg. Topic: a lighthouse cat who befriends a lost whale; 1 minute, 16:9, 720p, 6 pictures drawn.

| Stage | Run 1 | Run 2 |
|---|---|---|
| Script, scenes, directions | 102 s | 89 s |
| Art, including the model load | 325 s | 184 s |
| Voice and fit | 4 s | 4 s |
| Render | 45 s | 56 s |
| **Total** | **about 8 min** | **about 5.5 min** |

Both runs exposed problems that are now fixed and covered by tests:
- odd model choices, such as a flying lighthouse keeper, a missing cat and lightning in calm scenes. The director now checks the model's answer against the narration (`ground()` in `director.py`);
- scenery drawn into character pictures;
- night scenes that were too dark.

The corrected directions were checked by re-rendering run 2 with its existing art. The result is `storage/exports/animated-sample-moonlit-friendships.mp4` (local only, not in git). The Create, Characters & Places and Scenes pages were also opened in a browser with this data, but their buttons were not clicked through.

**How Animated mode works,** in short (the README's *Animated videos* section has more):
1. The LLM casts characters and places, then writes a direction for each scene.
2. SDXL-Lightning draws each character and place once, in a child process.
3. Apple Vision cuts out the characters.
4. A NumPy/OpenCV compositor animates each scene, with depth parallax, character actions, effects and a colour grade.
5. The existing pipeline adds voice, captions, music and transitions.

| Where | What |
|---|---|
| `backend/services/animation/` | presets, director, service, spec, compositor, motion, effects, depth, cutout |
| `backend/providers/image/` | the SDXL-Lightning provider and its runner process, plus a mock |
| `backend/api/routes_art.py` | the Characters & Places API |
| `frontend/app/projects/[id]/art/` | the Characters & Places tab |
| `frontend/components/direction-editor.tsx` | the scene's *Animation* card |
| `scripts/install_animation.py`, `backend/requirements-animation.txt` | the optional install |
| `backend/tests/unit/test_animation.py`, `test_animated_one_minute_landscape` in the e2e tests | the tests |

### 0.2 What is left, in order

**A. You**

| # | What | Why |
|---|---|---|
| A1 | **Add a free Pixabay API key** under **Settings → Stock media**, then press **Test**. | Still not set. Stock-footage videos need it, and animated videos use stock only when a place can't be drawn. Without a key, Openverse allows **about 10 searches a day**. |
| A2 | **Make one stock-footage video and check that the Media tab shows Pixabay results.** | Pixabay and Pexels have **never been called for real**, only against recorded responses. |
| A3 | ~~Decide on commercial use~~ | **Done:** personal use only, so `qwen2.5:3b` stays. |
| A4 | **Make one animated video in the app** and check the Characters & Places tab, the Scenes tab's *Animation* card and the result. | The real runs above were scripted, not clicked through. Tell Claude what looks wrong: art, motion, timing or the UI. |
| A5 | **Commit the work on `mac`** when you are happy with it (or ask Claude to commit). | It is all uncommitted. See E. |

**B. Decisions for later**

| # | What |
|---|---|
| B1 | **7–8 minute videos.** You said these come later. They need the plan's long-video parts: chaptered scripts, a larger LLM context and chunked assembly ([UPGRADE_PLAN.md §2](docs/UPGRADE_PLAN.md)). In Animated mode, art is drawn once per video, so a longer video costs mostly rendering time, measured at about 0.75× real time at 720p (45 s for a 60 s video). |
| B2 | The rest of the plan, **not approved**: Story Series, more and shorter scenes, smoother transitions. |

**C. Known gaps: Claude can fix these when you ask**

| # | Gap | Effect today | Fix | Size |
|---|---|---|---|---|
| C1 | **Hindi word count.** `words()` in `backend/utils/text.py` counts Devanagari about 1.8× too high. | Hindi scripts come out too short, and their timing estimates are wrong | Count words by splitting on spaces | S |
| C2 | **Speech-rate calibration uses English text for every voice** (`backend/services/voice/service.py`) | The Hindi voice's measured speed is wrong | Calibrate each voice with a sentence in its own language | S |
| C3 | ~~No complex-script shaping~~ | **Fixed on the Mac:** libraqm is installed and `features.check('raqm')` is True. `setup.sh` installs it. Windows still needs it (§5). | | |
| C4 | **2-minute scripts come out short** with `qwen2.5:3b` (86% of the target words in the last real run) | The fit step slows the narration and holds scenes | Add a third expansion round, or use a larger model | S |
| C5 | **Media relevance uses keywords only**, and duplicates are found only by provider ID | Off-topic but well-tagged images; the same photo twice from two providers | Small CLIP model on the CPU plus a perceptual hash | M |
| C6 | **Openverse without a key** is limited to about 10 searches a day | Weak fallback | Client-credentials authentication in `providers/media/openverse.py` | S |
| C7 | **Word-level caption timing is estimated** within a sentence | Captions can lag a little in long sentences | Optional `faster-whisper` | S |
| C8 | **Stale worker heartbeats** pile up in `app_settings` | Harmless rows | Delete rows older than a day when the worker starts | S |
| C9 | **Test-only warning** from Starlette about `httpx` | Noise in pytest output | Follow the warning when upgrading dependencies | S |
| C10 | **Animated: characters are flat cut-outs.** There are no limb rigs and no lip sync, and each character has a single front-facing pose. | It reads as a motion comic. *Turn* mirrors the picture. | Pose variants per character (more SDXL images), or rigged parts. Large. | L |
| C11 | **Animated: direction quality is limited by the 3B model.** Rules correct what the narration contradicts, but they match English words only, so they miss pronouns, synonyms and other languages. | Scenes can feel samey | Edit directions on the Scenes tab, or use a larger model | S–M |
| C12 | **Animated mode on Windows is untested.** Apple Vision is Mac-only, so cut-outs use the colour key there. PyTorch needs CUDA or runs on the CPU (minutes per picture). | See §6 | Test on the PC; consider rembg for cut-outs | M |

**D. Limits by design.** These are not bugs. Change them only if you want to.

- **Music:** only the 5 locally generated tracks (CC0), plus anything you upload with its licence. One track loops for the whole video.
- **Editing:** there is no timeline editor. Edits are made per scene.
- **Length:** videos are 1 or 2 minutes only. 7–8 minute videos come later (B1).
- **Users:** there is a single user and no login. The API listens only on 127.0.0.1.

**E. Git (you)**

- The **`mac`** branch was created from `main` at `98284dc` and is local only. On 2026-12-22, GitHub also had only `main` at `98284dc`.
- **Everything above is uncommitted on `mac`:**
  - 37 changed files;
  - new: `backend/services/animation/`, `backend/providers/image/`, `backend/api/routes_art.py`, `backend/requirements-animation.txt`, `backend/tests/unit/test_animation.py`, `frontend/app/projects/[id]/art/`, `frontend/components/direction-editor.tsx`, `scripts/install_animation.py`.

  `models/` (about 7 GB) is ignored by git and must stay that way.
- If you work on both machines, they will diverge. Merge `mac` and the Windows work yourself when you are ready.
- **`handoff/remaining-work`** is a leftover local branch, identical to `main`. To remove it, run `git branch -d handoff/remaining-work`.

### 0.3 A first message for Claude on the Mac

```text
Read HANDOFF.md §0 and docs/UPGRADE_PLAN.md §17.1. We are on the Mac, branch `mac`.
Git: only create local branches, and commit only when I ask. Never push, delete or update anything.

1. Start the app with ./start.sh. I made an animated video; here is what looks wrong: ...
2. Fix these from HANDOFF.md §0.2 C: ...
3. (Later) Plan 7–8 minute videos: ...
```

---

## 1. Where things stand

| Work | Status |
|---|---|
| **App v1** (topic or script → narrated 1–2 minute video, entirely local) | **Done.** Built and used on the Mac. [docs/PLAN.md](docs/PLAN.md) has the build log and design decisions, and records 55 unit and 7 end-to-end tests passing on 2026-12-19. The tests were not re-run before this handoff. |
| **Upgrade:** Animated Storytelling | **Built on the Mac** (branch `mac`, uncommitted, 2026-12-22). See [§0](#0-continuing-on-the-mac-branch-mac) and [UPGRADE_PLAN.md §17.1](docs/UPGRADE_PLAN.md#171-answers-and-what-was-built-2026-12-22). |
| **Upgrade:** Story Series, more scenes, better transitions, 7–8 minute videos | **Planned, not started.** [docs/UPGRADE_PLAN.md](docs/UPGRADE_PLAN.md). Long videos come later; the rest waits for your approval. |
| **Windows support** | **Not done.** The app was only ever run on macOS. [§5](#5-code-that-needs-to-change-for-windows) lists what has to change. |
| **Git** | The repo was set up on the Mac on 2026-12-20. Added at the same time: this file, `CLAUDE.md` (project guide for Claude Code), `.gitignore`, `.gitattributes` and a README update. On 2026-12-22 the local branch `mac` was created for continuing on the Mac ([§0](#0-continuing-on-the-mac-branch-mac)). **Claude only creates local branches, and commits only when asked. It never pushes, deletes or updates anything in git.** |

**Approval rule from the brief:** do not implement the rest of the upgrade (code, packages, model downloads, schema or configuration changes) until you approve it. Animated mode was approved on 2026-12-22. The Windows fixes in [§5](#5-code-that-needs-to-change-for-windows) are separate. Make them when you ask for them.

---

## 2. What the inspection found

These are the main findings from the Mac inspection. The plan's §2 has the full list with line numbers.

- **Scenes:** the scene count is fixed at 6 (videos up to 75 s) or 10. Each scene shows one image or clip for 9–14 s. This is the "too few scenes" problem.
- **Narration gaps:** every scene boundary adds about 0.8 s of silence. More scenes needs a timeline change, not just more scenes.
- **Durations:** only 60 or 120 s. The script is one LLM call, so long scripts aren't possible yet.
- **Long input:** input text is capped at 20,000 characters and Ollama runs with a 4,096-token context, so a long story can't be read yet.
- **Assembly:** all clips are encoded together in one FFmpeg run, which won't scale to long videos.
- **Hindi bugs:**
  - **Word count:** `words()` in `backend/utils/text.py:28` counts "राम, सीता और लक्ष्मण वन को गए।" as 20 words instead of 11, because `\w` does not match Devanagari vowel signs. This throws off script length and timing.
  - **Speech rate:** it is calibrated with English text for every voice (`backend/services/voice/service.py:20`).
  - **Burned-in captions:** they need Pillow with libraqm to shape conjuncts such as क्ष correctly. The `.srt` file is fine.
- **Series jobs:** `generation_jobs.project_id` is NOT NULL, so series-level jobs need a real migration. The plan includes one, with an automatic database backup.

---

## 3. What is not in the repository, and how to recreate it

| Ignored | What it is | On the Windows PC |
|---|---|---|
| `.env` | Local settings | `copy .env.example .env`. No keys were set on the Mac. |
| `data/` | SQLite database: projects, jobs **and settings saved in the UI, including API keys** | Created on first start. **Don't copy the Mac's `app.db`:** it stores absolute macOS file paths. Re-enter your Pixabay key under Settings. |
| `storage/` | Downloaded media, clips, renders, generated music, caches | Run `scripts/generate_music.py`. Everything else is created when you use the app. |
| `models/` | Piper voices (about 300 MB) | Run `scripts/install_voices.py`. It installs the same 5 voices, including Hindi `hi_IN-priyamvada-medium`. |
| `.venv/`, `frontend/node_modules/`, `frontend/.next/` | Dependencies and build output | Recreated by the setup steps below |
| `logs/`, `run/` | Log files and process IDs from `start.sh` | Not needed |

The 4 test projects made on the Mac (honey bees, cats, rainbows, Earth) are not carried over. `docs/samples/` keeps one sample output, about 12 MB, which is committed.

---

## 4. Set up and run on Windows

🔶 These steps run the app **natively in PowerShell**. WSL2 also works, but `scripts/setup.sh` uses Homebrew, so you would install FFmpeg, Python and Node with `apt` instead.

### 4.1 Install the tools

```powershell
winget install Git.Git
winget install Python.Python.3.12
winget install OpenJS.NodeJS.LTS
winget install Gyan.FFmpeg
winget install Ollama.Ollama
```

Open a **new** terminal so the PATH updates, then check that each tool runs:

```powershell
git --version; python --version; node -v; ffmpeg -version; ollama --version
```

### 4.2 Set up the project

```powershell
git clone <your-remote-url> ai-video-generator
cd ai-video-generator

# Required on Windows until §5.1 is fixed: read and write text files as UTF-8
[Environment]::SetEnvironmentVariable("PYTHONUTF8", "1", "User")
$env:PYTHONUTF8 = "1"

py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\pip install -r backend\requirements.txt
copy .env.example .env

ollama pull qwen2.5:3b
.\.venv\Scripts\python scripts\install_voices.py
.\.venv\Scripts\python scripts\generate_music.py

cd frontend; npm install; cd ..
```

`piper-tts` should install from a prebuilt wheel. If pip starts compiling it, see [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) and ask Claude to sort it out.

### 4.3 Run it

`start.sh` and `stop.sh` are bash scripts, so for now start each part in its own terminal. Run them from the repo folder; after installation, Ollama runs from the system tray.

```powershell
# Terminal 1: API
.\.venv\Scripts\uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Terminal 2: job worker
.\.venv\Scripts\python -m backend.workers.worker

# Terminal 3: web UI
cd frontend; npm run dev -- -p 3000
```

Open http://localhost:3000. Under **Settings → Stock media**, add a free Pixabay key. Without one, only Openverse is used, and it allows about 10 searches a day.

### 4.4 Run the tests

```powershell
.\.venv\Scripts\python -m pytest backend\tests\unit
.\.venv\Scripts\python -m pytest -m e2e        # renders real videos, about 2 min
cd frontend; npm run lint; npx tsc --noEmit; npx next build
```

The tests have never run on Windows. Treat the first run as a Windows check and fix whatever fails.

---

## 5. Code that needs to change for Windows

None of these changes have been made yet.

| # | Problem | Where | Effect on Windows | Fix | Until it's fixed |
|---|---|---|---|---|---|
| 5.1 | **Text files are read and written without `encoding="utf-8"`**, and Python on Windows defaults to cp1252 | `providers/tts/piper.py:38`, `utils/http.py:68,94,121,129`, `services/music/service.py:37`, `services/renderer/service.py:169,182,324`, `services/renderer/text_render.py:218` (the `captions.ffconcat` write), `api/routes_system.py:171`, `scripts/install_voices.py:57`, `scripts/generate_music.py:232`, and `utils/ffmpeg.py:56`. In `ffmpeg.py`, `Popen(text=True)` decodes FFmpeg's output with the code page, so it needs `encoding="utf-8", errors="replace"`. (Full list rechecked on 2026-12-22.) | **Voices fail to load.** I tested it: the Hindi voice config and `voices.json` raise `'charmap' codec can't decode`. | Add `encoding="utf-8"` to every `read_text`, `write_text` and `open` call | Set `PYTHONUTF8=1` (§4.2) |
| 5.2 | **Font list has only macOS and Linux paths** | `services/renderer/text_render.py:18-32` | Captions, titles and cards fall back to Pillow's default font, and Hindi text shows as boxes | Add `C:\Windows\Fonts` candidates: `ariblk.ttf`, `impact.ttf`, `arialbd.ttf`, `verdanab.ttf`, `trebucbd.ttf`, `georgiab.ttf`, `arial.ttf`, `verdana.ttf`. For Devanagari: `Nirmala.ttc` or `Nirmala.ttf` (Nirmala UI), then `mangal.ttf`. | None |
| 5.3 | **Setup, start and stop scripts are bash with Homebrew** | `scripts/setup.sh`, `start.sh`, `stop.sh` | Can't run natively | Add `scripts\setup.ps1`, `start.ps1` and `stop.ps1`: check tools with winget, use `.venv\Scripts`, start processes with `Start-Process`, store PIDs in `run\`, check ports with `Get-NetTCPConnection`, wait for health with `Invoke-WebRequest` | Manual steps in §4 |
| 5.4 | **Sleep prevention is macOS-only** (`caffeinate`) | `workers/worker.py:112-131` | The PC may go to sleep during a long render | Call `SetThreadExecutionState(ES_CONTINUOUS \| ES_SYSTEM_REQUIRED)` through `ctypes` while a job runs | Set **Power → Sleep: Never** while rendering |
| 5.5 | **Binary lookup falls back to Homebrew paths** | `config.py:19`, `scripts/generate_music.py:228` | Works if FFmpeg is on PATH (winget adds it) | Also try `%LOCALAPPDATA%\Microsoft\WinGet\Links` | Set `FFMPEG_BIN` and `FFPROBE_BIN` in `.env` if needed |
| 5.6 | **Replacing a file that another program has open fails on Windows** | `providers/render/ffmpeg.py` (`tmp.replace(...)`) and similar | Re-rendering a scene clip while the browser is playing it can fail with `WinError 32` | Retry with a short delay, or write versioned file names | Close the preview before re-rendering |
| 5.7 | **Docs and error messages say `.venv/bin/...`** | `main.py`, `workers/worker.py`, `providers/subtitles/whisper.py`, README | Cosmetic | Mention `.venv\Scripts\...` too | – |
| 5.8 | **macOS `say` voices** | `providers/tts/macos_say.py:25` | Hidden automatically on Windows (fine) | Optional: a Windows SAPI voice provider. Piper is enough. | – |
| 5.9 | **VideoToolbox encoder is macOS-only** | `services/renderer/service.py` (falls back to libx264) | Fine, just slower | Optional: add `h264_nvenc` (NVIDIA), `h264_qsv` (Intel) and `h264_amf` (AMD) | – |
| 5.10 | **libraqm** (Hindi shaping for burned-in text) | Pillow | Unknown on Windows | Check with `.\.venv\Scripts\python -c "from PIL import features; print(features.check('raqm'))"`. If it prints False, see UPGRADE_PLAN §16. | `.srt` subtitles are correct regardless |

`.gitattributes` keeps `*.sh` files on LF line endings, so the bash scripts still work from WSL or Git Bash.

---

## 6. How the upgrade plan changes on Windows

[docs/UPGRADE_PLAN.md](docs/UPGRADE_PLAN.md) was written for **this Mac**: an Apple M4 with 10 cores, 16 GB RAM, **no dedicated GPU** and 33 GB free disk. The architecture, data model, API, UI, testing strategy and phases don't change. The machine-specific parts do:

| Plan section | Mac assumption | On Windows |
|---|---|---|
| §1.1, §11 | Machine table and time estimates for the M4 | **Measure again.** Phase 0 benchmarks must run on the Windows PC. |
| §3.5, §4 cut-outs | Apple Vision foreground mask | Not available. Use **rembg** on onnxruntime: the CPU, `onnxruntime-directml` on any DirectX 12 GPU, or CUDA. |
| §4 image generation | Metal (MPS) on the integrated GPU; SDXL 15–30 s per image | **NVIDIA GPU:** PyTorch with CUDA. SDXL takes a few seconds per image, and FLUX.1-schnell is realistic with 12–16 GB of VRAM. **AMD or Intel GPU:** DirectML or ONNX (experimental). **CPU only:** SD 1.5 with LCM at most, or skip image generation. |
| §4 AI video models | "Not viable on 16 GB with no dedicated GPU" | With an NVIDIA GPU with 12–16 GB of VRAM or more, Wan 2.1 1.3B (Apache-2.0) may be viable for a few hero shots. Reconsider it. |
| §4, Phase 7 Blender | Eevee on Metal, 2–8 min per 10 s shot | Much faster with an NVIDIA GPU (Cycles with OptiX, or Eevee) |
| §10.4 heavy-work lock | Free memory read from `vm_stat` | Use `psutil` (cross-platform) |
| §10 sleep prevention | `caffeinate` | `SetThreadExecutionState` (see 5.4) |
| §7.9 Hindi fonts | Devanagari Sangam MN / Kohinoor | Nirmala UI (see 5.2) |
| LLM speed | Ollama on Metal: about 45 tokens/s with the 3B model | Ollama uses CUDA or ROCm automatically when a supported GPU is present. A 7B model then becomes cheap, which helps Hindi and story analysis. |
| Encoding | VideoToolbox | NVENC, QSV or AMF (see 5.9) |

The rest of the plan applies unchanged:
- the 2.5D compositor as the default engine
- the Story Bible and Series model
- shot planning, transition director and segmented assembly
- the faithfulness guard
- Remotion not recommended

---

## 7. Decisions still open

These come from UPGRADE_PLAN §17, plus two new ones for Windows.

**Update 2026-12-22:** items 1–5 were answered on the Mac ([UPGRADE_PLAN.md §17.1](docs/UPGRADE_PLAN.md#171-answers-and-what-was-built-2026-12-22)): personal use only, SDXL-Lightning, Blender skipped, the Phase 0 tools installed and Painterly cinematic as the style. For the Windows PC, only the machine-specific parts are still open: whether its GPU can run SDXL-Lightning, rembg in place of Apple Vision, and items 6–7.

1. **Commercial use?** The default LLM, `qwen2.5:3b`, is licensed for non-commercial use only. If you'll publish commercially, switch to `qwen2.5:7b` (Apache-2.0) or `llama3.2:3b`.
2. **Local image generation** for character and place art (plan Phase 5)? It now depends on the Windows PC's GPU (see §6).
3. **Blender hero shots** (plan Phase 7): include or skip?
4. **Phase 0 downloads:**
   - OpenCV (`opencv-python-headless`)
   - rembg, which replaces Apple Vision on Windows
   - Depth Anything V2 Small (about 100 MB)
   - `qwen2.5:7b` (4.7 GB) and `llama3.2:3b` (2.0 GB) for the Hindi comparison
5. **Defaults to confirm:**
   - Narrate your own story text as written (no rewriting)
   - 5-minute parts
   - A "Previously…" recap from Part 2
   - Strict character consistency
   - Balanced pacing (4–7 s shots)
   - A 30-minute cap per video
   - Painterly cinematic visual style
6. **New, for Windows:** run natively in PowerShell (🔶 recommended) or in WSL2?
7. **New, for Windows:** should Claude make the Windows fixes in §5 first, before any upgrade work? (🔶 Recommended: yes, so that the existing app is known to work on the new PC before it changes.)

---

## 8. Continuing with Claude Code on Windows

Claude's memory stays on the Mac and does not travel with the repository. Instead, [CLAUDE.md](CLAUDE.md) in the repo root carries the working rules, commands, architecture map and conventions. Claude Code loads it automatically in every session. The two rules that matter most:

- **Defaults over questions.** When something is ambiguous, pick a sensible default, record it in the docs with a 🔶 flag, and keep going. Ask only when a wrong guess would be expensive to undo.
- **Approval gate.** No upgrade work until the plan is approved.

A first message you can paste into Claude Code on the Windows PC (fill in the answers):

```text
Read HANDOFF.md and docs/UPGRADE_PLAN.md. The project has moved to this Windows PC.

1. Inspect this machine: CPU, RAM, GPU and VRAM, free disk, and installed tools.
2. Get the existing app running natively on Windows. Make the fixes listed in HANDOFF.md §5,
   then run the existing tests and report the results.
3. Update the machine-specific parts of docs/UPGRADE_PLAN.md (§1.1, §4, §11, §12, §17)
   for this PC, as described in HANDOFF.md §6.

My answers to the open decisions (HANDOFF.md §7):
1. Commercial use: ...
2. Local image generation: ...
3. Blender: ...
4. Phase 0 downloads: ...
5. Defaults: ...
6. Native or WSL2: ...

Then stop and show me the updated plan before starting Phase 0.
```
