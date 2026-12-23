# Upgrade plan: Animated Storytelling, Story Series, more scenes and smoother transitions

**Status (2026-12-22): Animated mode is approved and built** on the local branch `mac`. It follows §3 in a smaller form. The rest of this plan (Story Series, more scenes, smoother transitions, longer videos) is still a proposal. Your answers to §17 and what was built are in [§17.1](#171-answers-and-what-was-built-2026-12-22).

*Original status (2026-12-19): proposal, waiting for your approval. Nothing was implemented at that point.*

Written on 2026-12-19, after reading the backend, frontend, tests and docs, and checking this Mac. File paths are relative to `ai-video-generator/`.

🔶 marks a default I chose, as in [PLAN.md](PLAN.md). You can change any of them when you approve. The decisions I can't make for you are listed in [§17](#17-decisions-needed-at-approval).

---

## Contents

0. [Summary](#0-summary)
1. [Existing architecture and current video-generation flow](#1-existing-architecture-and-current-video-generation-flow)
2. [Current limitations and identified problems](#2-current-limitations-and-identified-problems)
3. [Proposed architecture for Animated Storytelling mode](#3-proposed-architecture-for-animated-storytelling-mode)
4. [Tool comparison](#4-tool-comparison)
5. [Recommended animation technology and justification](#5-recommended-animation-technology-and-justification)
6. [Improvements to the traditional scene pipeline (and transitions for both modes)](#6-improvements-to-the-traditional-scene-pipeline-and-transitions-for-both-modes)
7. [Multi-part story architecture and continuity](#7-multi-part-story-architecture-and-continuity)
8. [Database and API changes](#8-database-and-api-changes)
9. [Frontend changes and user workflow](#9-frontend-changes-and-user-workflow)
10. [Background worker and rendering changes](#10-background-worker-and-rendering-changes)
11. [CPU and RAM on this Mac](#11-cpu-and-ram-on-this-mac)
12. [Licensing and cost](#12-licensing-and-cost)
13. [File-by-file implementation breakdown](#13-file-by-file-implementation-breakdown)
14. [Testing strategy](#14-testing-strategy)
15. [Implementation phases and complexity](#15-implementation-phases-and-complexity)
16. [Risks, limitations and fallbacks](#16-risks-limitations-and-fallbacks)
17. [Decisions needed at approval](#17-decisions-needed-at-approval)

---

## 0. Summary

**What exists today.** A topic or script becomes 6 or 10 sections. Each section becomes one scene with one stock image or clip, moved with a Ken Burns zoom or pan. Piper narrates, Pillow draws the captions, and FFmpeg crossfades the clips together. The job system, per-scene render cache, review gate and honest failure handling work well, and I keep all of them.

**What I propose.**

| Area | Proposal |
|---|---|
| **Animated Storytelling** | A new **2.5D animation engine** that builds each scene from layers. Backgrounds are split by depth, so camera moves produce parallax. Characters are cut-outs with puppet-style motion. Procedural effects (rain, embers, petals, fog, light rays, divine glow) and a keyframed camera move over them. Python with NumPy and OpenCV renders the frames on the CPU and pipes them into FFmpeg. The engine replaces only the step that renders one scene clip. Voice, captions, timeline, music, assembly and the cache are reused unchanged. |
| **Character consistency** | A **series-wide asset library**. Each character and place gets approved art once, either uploaded by you or made by an optional local image model. Every scene and every part reuses that art. |
| **Traditional mode** | Scenes become **shots of 1–3 sentences**, about 4–7 s each by default, grouped into sections. Narration flows continuously across cuts. A rules-based **transition director** picks each transition from the content; today the LLM picks from a fixed list. |
| **Story Series** | A **Series** holds the source text, a **Story Bible** (characters, places, events, summaries and the current position in the story) and the series' parts. Each part is an ordinary project, so the existing pipeline renders it. Automatic splitting (Workflow A) and *Generate next part* (Workflow B) share one splitter. |
| **Rendering** | Segmented assembly for long videos. One lock for heavy work, so that only one of the image model, Blender or a render runs at a time. Automatic checks for black frames, frozen video and gaps in narration. |
| **Hindi** | Fixes for three Hindi bugs found during inspection: wrong word counts, English-only speech-rate calibration, and unshaped burned-in text ([§2](#2-current-limitations-and-identified-problems), items 12–14). |

**Engines.**
- **Default:** the Python 2.5D compositor plus FFmpeg.
- **Optional, later:** Blender (Eevee) for a few hero shots per part.
- **Not recommended for now:** Remotion. It needs a paid licence for companies with more than 3 employees, and its Chromium-based rendering is slower and heavier than a native compositor.
- **Adapter slot only:** Manim. It is built for diagrams, not storytelling.

**Phases.** Eight phases after a benchmark phase (Phase 0). Traditional mode stays working, with its tests passing, at the end of every phase.

---

## 1. Existing architecture and current video-generation flow

### 1.1 This Mac (checked today)

| | |
|---|---|
| CPU / GPU | Apple M4, 10 cores. Integrated GPU only, no dedicated GPU. |
| RAM | 16 GB |
| Free disk | **33 GB** (the disk is 82% full) |
| OS | macOS 15.7.2 |
| FFmpeg 9.1 | Has `xfade` (including custom expressions), `zoompan`, `displace`, `perspective`, `maskedmerge`, `alphamerge`, `gblur`, `lut3d`, `blackdetect`, `freezedetect`, `silencedetect`, `ebur128`, `loudnorm`, libx264 and VideoToolbox. Still no `drawtext` or libass. |
| Python venv | 3.12, with NumPy, Pillow 13 (**built without libraqm**), onnxruntime 1.32 (installed for Piper) and piper-tts |
| Node | 20, 22 and 24 through nvm. Not on the default PATH; `start.sh` loads nvm. |
| LLM | Ollama with `qwen2.5:3b` only. The provider sets a 4,096-token context. |
| Voices | Five Piper voices, including `hi_IN-priyamvada-medium` |
| Not installed | Blender, Manim, PyTorch, OpenCV, any image model |
| Existing data | 4 projects. All are 60 s with exactly 6 scenes: 9.2 s per scene on average and up to 13.9 s. A render takes about 11 s. |

### 1.2 Architecture

```
 Next.js 16 UI ──REST + SSE──▶ FastAPI ──▶ SQLite (WAL)  ◀── worker process (claims jobs atomically)
                                  │                              │
                               /files ◀──── storage/projects/<id>/{media,audio,clips,exports}
                                                                 │
     Script (Ollama) → Scene planner (Ollama) → Media (Pixabay/Pexels/Openverse) → Voice (Piper)
       → Captions (script timing / faster-whisper) → Fit → Render (Pillow PNGs + FFmpeg)
```

Every capability sits behind an abstract base class in `backend/providers/*/base.py` and is built by `backend/providers/registry.py`. Services only use those interfaces.

### 1.3 How a video is made today

| # | Step | What happens | Code |
|---|---|---|---|
| 1 | Create | `POST /api/projects` takes a topic, or a script of up to 20,000 characters, and a duration of **60 or 120 s**. It queues a `prepare` job. | `backend/api/routes_projects.py`, `schemas.py:29` |
| 2 | Claim | The worker claims the job atomically and runs `Pipeline.run`. A job type maps to a list of weighted stages. | `backend/workers/worker.py`, `services/pipeline/orchestrator.py` |
| 3 | Script | Words per second are measured with Piper and cached. `plan_script` gives **6 scenes up to 75 s, otherwise 10**. One LLM call fills a JSON schema; the script is then rewritten, expanded or trimmed to fit. | `services/script/service.py:97` |
| 4 | Scenes | The hook, each section and the conclusion each become **exactly one scene**. One LLM call returns a title, visual description, keywords, media type, overlay and a transition from the style's list. If it fails, a heuristic plan is used. | `services/scenes/planner.py` |
| 5 | Media | Keyword search across providers, scored by token overlap (threshold 0.2), excluding media already used in the project. If nothing fits, the scene gets a generated title card and is flagged *needs review*. | `services/pipeline/steps.py:169`, `services/media/search.py` |
| 6 | Voice | Piper synthesises each sentence. Silences are trimmed, pauses inserted, and `atempo` adjusts the pace for the fit step. | `services/voice/service.py` |
| 7 | Captions | Cues are timed from the script, or by faster-whisper. | `services/subtitles/service.py` |
| 8 | Fit | Narration tempo is adjusted between 0.85× and 1.2×, and scenes are held longer, to land near the target length. | `steps.fit_to_duration` |
| 9 | Render | Builds the timeline: a 3 s intro, then for each scene a 0.35 s lead, the narration and a 0.45 s tail, with crossfade overlaps. Each scene clip is cached by a hash of its inputs and rendered as zoompan on a 2× image, or a looped or slowed video, with a colour grade, overlay PNGs and a caption PNG track. Adds intro and outro cards, a NumPy audio mix with ducking, and an SRT. **One FFmpeg graph** chains all clips with xfade, adds audio and soft subtitles, and encodes. Then it checks duration, streams and a full decode, and keeps the last 3 renders. | `services/renderer/service.py`, `timeline.py`, `providers/render/ffmpeg.py` |

**Review gate.** `prepare` stops after media, by default. You edit, then a `render` job runs. Editing one scene invalidates only that scene's clip hash.

### 1.4 Data model

The tables are `projects`, `scenes`, `media_assets`, `audio_assets`, `generation_jobs`, `rendered_videos`, `provider_configs` and `app_settings`. A partial unique index allows only one active job per project. Schema upgrades use `create_all` plus `_add_missing_columns`, which only adds **nullable** columns (`database/session.py:71`).

### 1.5 Frontend

Next.js 16, React 19 and Tailwind 4, all client components.
- **Pages:** Dashboard, Create, My Videos and Settings.
- **Project tabs:** Script, Scenes (edit, add, delete, reorder, regenerate, media picker), Voice & Audio, Progress (SSE) and Preview.
- **Rule from `frontend/AGENTS.md`:** this Next.js version has breaking changes, so read `node_modules/next/dist/docs/` before writing frontend code.

### 1.6 Tests

55 unit tests and 7 end-to-end tests. They use mock LLM, media and TTS providers but the real FFmpeg, and Piper when its voice is installed. The end-to-end tests check:
- duration, resolution and streams
- burned-in and embedded subtitles
- a full decode with no errors
- scene order, by sampling frame colours
- a single-scene re-render
- resume after an interrupted job

### 1.7 What I reuse, extend or replace

| Component | Plan |
|---|---|
| Job queue, worker, SSE, retries, resume, sleep prevention | **Reuse.** Add series jobs and a heavy-work lock. |
| Provider base classes + registry | **Reuse the pattern.** Add animation-engine, image-generation, cut-out and depth providers. |
| Script service (word budget, rewrite, expand, trim) | **Reuse** for videos up to 3 min. **Add** outline-then-sections writing for longer videos and parts. |
| Scene planner | **Extend.** Split into shots, add fields, and plan one section at a time. |
| Media search and download, relevance, placeholder cards | **Reuse.** Add near-duplicate detection and an illustration filter. |
| Voice, pronunciation lexicon, fit step | **Reuse.** Fix Hindi word counts and calibration. Add a pronunciation lexicon per series. |
| Captions (Pillow PNG track), SRT | **Reuse.** Turn on libraqm text shaping. |
| Per-scene clip cache | **Reuse.** The hash also covers the animation spec and the fingerprints of the art used. |
| Timeline maths | **Extend.** Per-boundary pauses and continuous narration. |
| FFmpeg clip renderer (Ken Burns) | **Keep** as the Traditional engine and as the last-resort fallback. |
| FFmpeg assembly | **Extend.** Segmented assembly and new transitions. |
| Music mixer | **Extend.** Mood cues, crossfades between tracks, and streaming for long videos. |
| Scenes UI | **Keep** every action. Group shots by section and add an animation panel. |

---

## 2. Current limitations and identified problems

1. **The scene count is fixed, not driven by the content.** It is 6 up to 75 s and 10 above (`script/service.py:97`). Every existing project has exactly 6 scenes of about 9 s each, some close to 14 s, each showing a single image or clip. This is the "too few scenes, repetitive" problem.
2. **One scene = one script section = one visual.** Visuals can only change at paragraph boundaries.
3. **Each scene boundary adds about 0.8 s of silence** (`LEAD` 0.35 + `TAIL` 0.45, `timeline.py:14-15`). With 6 scenes that is harmless. With 25 shots in a minute it would add 20 s of pauses. More scenes therefore needs a timeline change, not just a planner change.
4. **Durations are only 60 or 120 s** (`schemas.py:29`). The script comes from one LLM call capped at 2,500 tokens (`script/service.py:249`), so long scripts are impossible as is.
5. **A long story cannot be read.** Input is capped at 20,000 characters (`schemas.py:26,28`), and Ollama runs with a 4,096-token context (`providers/llm/ollama.py:16`).
6. **"Motion" means zoompan on a still, or a looped clip.** There is no layering, no characters, no effects and no camera system.
7. **Transitions ignore the content.** The LLM picks one from the style's list (`planner.py:106,155`). Nothing looks at what changes between scenes, such as the place, the time or the mood.
8. **Assembly does not scale.** It is one FFmpeg graph with every clip as an input (`ffmpeg.py:99-114`). It re-encodes the whole video on every render and opens one decoder per clip. That is fine for 8 clips and heavy for 150.
9. **The audio mix holds the whole timeline in memory** (`music/service.py:80`): about 1–1.5 GB for 30 minutes.
10. **De-duplication only compares provider IDs** (`steps.py:159`). The same photo from two providers, or a resized copy, gets through. Relevance is keyword overlap only.
11. **There is no concept of a series, characters, places or story memory.**
12. **Hindi word counts are wrong.** `words()` (`utils/text.py:28`) uses `\w`, which does not match Devanagari vowel signs. I tested "राम, सीता और लक्ष्मण वन को गए।": it counts 20 words instead of 11. Script budgets, expansion triggers and duration estimates are all about 1.8× off for Hindi. Captions are not affected, because they split on spaces.
13. **Speech-rate calibration always uses English text** (`voice/service.py:20`), so the measured speed of the Hindi voice is wrong.
14. **Burned-in Hindi text is not shaped.** I confirmed that Pillow in the venv lacks libraqm, so conjuncts such as क्ष render incorrectly in captions and titles. This blocks burned-in Hindi captions for Ramayan videos. The `.srt` file is fine.
15. **Music is a single looped track per video.** The library holds 5 synthesised tracks, none with Indian instruments.
16. **The render checks miss visual and audio gaps.** They check duration, streams and decode errors, but not black frames, frozen video or gaps in narration.
17. **Every job must belong to a project.** `generation_jobs.project_id` is NOT NULL (`entities.py:195`), so there is nowhere to run series-level work such as analysing a story. The schema upgrader only adds nullable columns, so this needs a real migration.

**Kept as is:** editing, adding, deleting, reordering and regenerating single scenes, single-scene re-renders through the cache, and resuming after a crash.

---

## 3. Proposed architecture for Animated Storytelling mode

### 3.1 What "animated" means here, and what it doesn't

In Animated Storytelling mode, each scene is a **moving composition**, not a picture with a zoom applied:

- **Background:** split into 2–3 depth layers, so a camera move produces real parallax.
- **Characters:** separate cut-outs that enter, walk, breathe, sway, turn, leap, fly or glow. They change expression where art for that expression exists.
- **Effects:** rain, embers, petals, dust, fog, light rays, flickering fire, shimmering water, lightning, arrows and a divine aura move over the scene.
- **Camera:** keyframed push-ins, pans, tracking moves, reveals and a slight handheld drift, all with easing. Far layers blur for depth of field.
- **Text:** titles and captions are animated.
- **Continuity:** connected scenes share backgrounds, camera direction, screen direction (the 180° rule), colour grade and music.

The look is a **motion comic, or 2.5D cut-out animation**, as used by many mythology and history channels. **It is not frame-by-frame character animation.** In version 1, characters do not move their limbs or lip-sync, because that needs rigged or layered character art. The scene spec already supports layered art, such as separate arms or mouth shapes, if you supply it later.

### 3.2 Flow

```
script or part text
   │
   ▼
Shot planner (shared with Traditional mode) → shots with narration, section, mood, place, characters
   │
   ▼
Director: the LLM describes the meaning, rules turn it into an AnimationSpec
   │   meaning (LLM): who is on screen, what they do, where, time of day, mood, effects, camera intent
   │   rules:         positions, depth, motion presets, camera keyframes, effect presets, timing from narration
   ▼
Asset resolver: approved Story Bible art → local image model (optional) → stock illustration → your upload
   │            → styled fallback card (flagged for review)
   │            plus cut-outs (Apple Vision) and depth layers (Depth Anything V2 Small)
   ▼
Animation engine, per scene, cached by spec hash
   │   compositor (default, CPU) │ Blender (optional hero shots) │ FFmpeg Ken Burns (fallback)
   ▼
scene clip .mp4 → existing pipeline: voice, captions, timeline, transitions, music, assembly, checks
```

### 3.3 AnimationSpec: one format for every engine

Each animated scene stores a JSON spec in `scenes.animation`. You can see and edit it through the animation panel. A hash of the spec plus the fingerprints of its art is the cache key. The spec is deterministic: effects use a seed, so the same spec always renders the same frames.

```json
{
  "version": 1, "duration": 6.4, "fps": 30, "size": [1280, 720],
  "camera": {"keys": [{"t": 0, "x": 0.50, "y": 0.55, "zoom": 1.00},
                      {"t": 6.4, "x": 0.56, "y": 0.50, "zoom": 1.12, "ease": "inOutSine"}],
             "drift": 0.15, "focus_depth": 0.4},
  "layers": [
    {"id": "bg_far",  "kind": "image", "asset": "loc_ayodhya#far",  "depth": 1.0, "blur": 1.5},
    {"id": "bg_near", "kind": "image", "asset": "loc_ayodhya#near", "depth": 0.6},
    {"id": "ram", "kind": "character", "asset": "char_ram#calm", "anchor": "feet",
     "slot": "center_left", "depth": 0.4, "facing": "right",
     "motion": [{"preset": "enter_from_left", "t0": 0.0, "t1": 1.2},
                {"preset": "idle_breathe",    "t0": 1.2, "t1": 6.4}]},
    {"id": "petals", "kind": "particles", "preset": "petals", "density": 0.4, "seed": 17, "depth": 0.2},
    {"id": "rays",   "kind": "light", "preset": "god_rays", "intensity": 0.3}
  ],
  "grade": "warm_dawn",
  "text": [{"kind": "title", "text": "अयोध्या", "t0": 0.5, "t1": 3.5, "anim": "fade_up"}]
}
```

`depth` runs from 1 (far, barely moves) to 0 (near, moves the most), so a camera offset makes each layer move by `(1 − depth) × parallax`.

**Version 1 presets.**

| Group | Presets |
|---|---|
| Character motion | `enter_from_left/right`, `exit_left/right`, `walk_across` (moves with a 2 Hz bob), `idle_breathe`, `sway`, `bow`, `kneel`, `leap` (arc), `fly` (float and tilt), `tremble`, `turn` (flip with squash), `appear_divine` (fade, glow, scale), and a sprite swap for expressions or blinking when that art exists |
| Effects | `rain`, `snow`, `petals`, `embers`, `sparks`, `dust`, `fog` (scrolling noise), `god_rays`, `fire_glow`, `lightning`, `water_shimmer` (displacement), `arrows`, `aura`, `film_grain`, `vignette_breathe` |
| Camera | `establishing_pan`, `slow_push_in`, `pull_out_reveal`, `track_subject`, `dolly_parallax`, `tilt_up_reveal`, `whip_to`, `handheld_subtle`, `static_breath` |
| Text | `fade_up`, `typewriter`, `word_pop`, `lower_third`, `chapter_card` |

### 3.4 The Director

- **What the LLM returns.** For each shot it fills a small schema, which keeps a 3B model reliable:
  - which characters are on screen, using Story Bible IDs
  - one action per character, from a fixed list
  - the location ID, time of day and mood
  - effects, from a list
  - the camera intent and the shot size
- **What the rules do with it:**
  - **Placement:** each character goes in a position (left, centre, right, far), with depth set by the shot size.
  - **Facing:** characters face the other character or their direction of travel, and keep the same screen side across consecutive shots (the 180° rule).
  - **Timing:** motion follows the narration. Entrances happen in the first 15%, actions in the middle, and the scene settles at the end.
  - **Camera:** the camera intent becomes keyframes, scaled by the animation intensity.
  - **Effects:** chosen by mood and location.
  - **Continuity:** the same location reuses the same background framing, and the camera continues in the same direction.
- **Validation.** Unknown IDs are dropped. A character with no art yet is queued for the asset resolver, or the scene falls back. If the LLM fails entirely, the scene uses a default spec: background, slow push-in and no characters. This mirrors today's heuristic planner fallback.

### 3.5 Assets: where the characters and places come from

**Kinds of asset:**
- **character:** a canonical image, plus variants for expressions or poses
- **location:** a background plate, plus depth layers and day or night variants
- **prop**
- **illustration:** a full-frame image for a complex moment, such as a battle crowd. It is animated with depth parallax and effects.
- **texture**

**Resolution order** for each asset a scene needs:
1. approved Story Bible art
2. a new image from the local image model, if one is installed. In Strict mode it is used only after you approve it.
3. a stock illustration: Pixabay with `image_type=illustration`, or Openverse, which includes public-domain paintings such as Raja Ravi Varma's Ramayana scenes
4. your upload
5. a styled fallback card, flagged *needs review* like today's title cards

**Processing:**
- **Cut-outs:** Apple Vision's foreground mask (macOS 14 and later, built in, runs on the Neural Engine, nothing to download). rembg is the fallback.
- **Depth:** Depth Anything V2 Small as an ONNX model (about 100 MB). It runs on the onnxruntime that Piper already installed.
- **Layering:** the depth map is split into bands with feathered alpha edges, and gaps behind near layers are filled with OpenCV inpainting.

**Consistency rules:**
1. Character prompts are always built from the Story Bible (appearance, clothing, colours, era), never written freshly for each scene.
2. **Style lock:** each series uses one model, sampler, style suffix and negative prompt. The model's hash is stored, and switching models shows a warning.
3. New poses are made from the canonical image (img2img or inpainting 🔶; IP-Adapter is optional and needs about 3 GB more) and must be approved.
4. 🔶 **Strict consistency** is on by default for series. Scenes only use approved art. A pose that doesn't exist yet uses the nearest approved pose plus a motion preset.
5. Assets belong to the **series**, not the part, so Part 2 shows the same Ram as Part 1.

### 3.6 Engines and fallback

All engines implement one interface, `AnimationEngine`: `render(spec, out_path)`, `health()`, `capabilities()` and `estimate_seconds(spec)`.

| Engine | Used for | Falls back to |
|---|---|---|
| `compositor` (default) | every animated scene | `ffmpeg_kenburns` |
| `blender` (optional, Phase 7) | scenes marked *cinematic*, by you or by the Director, which marks at most 🔶 3 per part | `compositor` |
| `ffmpeg_kenburns` (existing code) | Traditional mode, and the last resort | none |
| `remotion`, `manim`, `ai_video` | adapter slots only, not implemented | `compositor` |

An engine falls back when it is not installed, raises an error, or is estimated to exceed its time budget (🔶 4× the clip length for Blender).
- **Visible note:** the scene shows a note such as "Rendered with the compositor: Blender is not installed", and the job log records it.
- **No total failure:** one failing scene never fails the whole video, unless even the Ken Burns fallback fails.

### 3.7 Where it plugs into the existing code

- `projects.video_mode` is either `traditional` or `animated`.
- In animated mode the orchestrator adds an `assets` stage after `scenes`, in place of stock-media selection. Rendering a scene runs its animation engine.
- `RenderService._render_scene_clip` (`renderer/service.py:100`) chooses the engine. The clip hash includes the spec and the art fingerprints. The output is the same intermediate MP4 as today, so the timeline, assembly and cache don't change.
- The compositor draws the existing caption PNG states directly into each frame, so there is no second encode.
- A new `scene_preview` job renders one scene at 360p and 15 fps in seconds, for quick checks while editing.

### 3.8 Animation settings in plain language

| Setting | Choices | 🔶 Default | What it controls |
|---|---|---|---|
| Animation intensity | Subtle · Balanced · Lively | Balanced | How far the camera travels, how much characters move, effect density and cut rate |
| Camera movement | Gentle · Cinematic · Energetic | Cinematic | Which camera moves are used, the easing, and handheld drift |
| Transitions | Auto · Smooth · Dramatic · Minimal | Auto | Which transition families the director prefers ([§6.7](#67-transitions-and-cinematic-finish-both-modes)) |
| Visual style | Painterly cinematic · Storybook watercolour · Indian miniature painting · Anime · 3D cartoon look · Photo (stock) | Painterly cinematic | The style suffix for image generation, the colour grade and a texture overlay |
| Character consistency | Strict · Flexible | Strict | Whether art you haven't approved may be used |

---

## 4. Tool comparison

All speed figures are **estimates for this M4**. Phase 0 measures them before anything depends on them.

| Tool | Visual quality | CPU / RAM | Speed here (no dedicated GPU) | Integration | Licence | Maintainability |
|---|---|---|---|---|---|---|
| **FFmpeg** (already used) | Good for moving photos and video, and for transitions. Keyframed multi-layer animation becomes unmanageable filter strings. | Low | Real time or faster | Already in place | LGPL/GPL program run as a separate process. The output is unrestricted. | High, but long filter graphs are hard to debug |
| **Python 2.5D compositor** (NumPy + OpenCV, new code) | Good for layered 2.5D, sub-pixel motion and particles. No 3D lighting. | About 0.3 GB per process | About 25–50 frames/s per process at 720p with 6 layers, using 2–3 processes | Same language and process model as the app. Fits the existing `render_clip` interface. | NumPy BSD, OpenCV Apache-2.0, Pillow HPND | Our own code, about 2–3k lines. Deterministic and unit-testable. |
| MoviePy 2 | Similar to the compositor | Higher | Slower: Python callbacks and PIL resizes for every frame | Easy | MIT | Fine, but slower than the compositor |
| **Remotion** | Excellent motion graphics and typography. Chromium also shapes Hindi correctly. | A headless Chromium per render thread, about 300–600 MB each | Slower than a native compositor for image-heavy scenes, because it screenshots every frame in a browser | A separate Node project, a Chromium download and a JSON bridge | **Remotion License:** free for individuals and companies with up to 3 employees. Larger companies need a **paid company licence**. | Good, but a second rendering stack to keep in step |
| **Blender** (Eevee) | Best: a real 3D camera through layered cards, volumetric light, depth of field and particles | 1–3 GB | Eevee runs on the integrated GPU through Metal: about 0.3–1.5 s per 720p frame, so 2–8 min for a 10 s shot. Cycles on the CPU is much slower. | Headless `blender -b --python`, with JSON in and frames out. About a 1–1.5 GB install. | GPL-2.0+. Renders are yours. The scene script must be GPL-compatible if you ever distribute the app. | Pin a Blender version; its Python API changes between releases |
| **Manim** (Community) | Excellent for diagrams, equations and maps-as-diagrams. Not for characters or painted scenes. | Moderate | Fine | Python, but needs Cairo, Pango and optionally LaTeX | MIT | Good |
| AI image-to-video (Wan 2.x 1.3B, LTX-Video, Stable Video Diffusion, AnimateDiff) | Real generated motion, but faces and details drift, and clips are 2–5 s | 8–16 GB | Probably tens of minutes for a few seconds of video | Heavy: PyTorch plus very large models | Varies. Wan is Apache-2.0; others have their own terms, some non-commercial. | Moves fast and breaks often |
| Local image generation (for assets, not motion): SD 1.5, SDXL + Lightning/LCM, FLUX.1-schnell, through diffusers or mflux on Metal | SDXL good, FLUX better, SD 1.5 acceptable for stylised art | SD 1.5 about 3–4 GB, SDXL about 7–9 GB at peak, FLUX quantised 8 GB or more | SD 1.5 + LCM: 3–6 s per image. SDXL + Lightning: 15–30 s. FLUX schnell: 1–3 min. | A new provider with a PyTorch dependency (about 0.5 GB) | SD 1.5 CreativeML OpenRAIL-M and SDXL OpenRAIL++-M: commercial use allowed, with use restrictions. FLUX.1-schnell: Apache-2.0. **Avoid** SDXL-Turbo and FLUX.1-dev, which are non-commercial. | Stable APIs |
| Depth Anything V2 **Small** (ONNX) | Good depth for parallax | About 100 MB on disk, low RAM | Under 1 s per image on the CPU | onnxruntime is already installed | Apache-2.0. The Base and Large models are CC-BY-NC and are not used. | Stable |
| Cut-outs: **Apple Vision** / rembg | Vision is good on clear subjects. rembg's `isnet-anime` model suits illustrations. | Low | Under 1 s | Vision through pyobjc (MIT bindings); rembg through onnxruntime | Vision is part of the OS. rembg is MIT; its models are about 170 MB. | Stable |

---

## 5. Recommended animation technology and justification

**The recommended combination:**

1. **FFmpeg** for encoding, transitions, audio, Traditional clips, assembly and quality checks. It is already built and proven here.
2. **The Python 2.5D compositor** for every animated scene. It is the default animated engine.
3. **Depth Anything V2 Small and Apple Vision**, which turn any still image into parallax layers and cut-outs.
4. **An optional local image model**, to make character sheets, location plates and key illustrations once per series and reuse them.
5. **Optional Blender** for a handful of hero shots per part, such as an opening establishing shot of Lanka, behind a time budget with automatic fallback.

**Why:**

- **It fits this Mac.** Everything in the default path runs on the CPU and stays well within 16 GB. The heavy optional pieces never run at the same time as each other (see [§10.4](#104-memory-and-the-heavy-work-lock)).
- **It is real animation, not a zoom on a still.** Parallax, moving characters, effects and camera choreography are first-class parts of the spec.
- **Characters stay consistent because art is reused,** not regenerated for every scene. This is the only dependable way to keep Ram looking the same in Part 4 on local hardware.
- **It fits the existing code.** The engine produces the same scene clip the renderer already consumes, so the timeline, cache, assembly, captions and audio are reused.
- **The licences are clean** for both personal and commercial use, apart from the LLM default, which already carries a 🔶 note in the README.
- **It is modular.** Remotion, Manim or an AI video engine can be added later as another `AnimationEngine` that reads the same spec.

**What improves even without the image model:** depth parallax on stock photos, which Traditional mode also gets as a *Parallax* motion, plus effects, camera choreography, animated text and your uploaded character art.

**Why not Remotion or Blender as the default:** Remotion needs Node and Chromium for every render, is slower for image-heavy scenes, and needs a paid licence for companies with more than 3 employees. Blender takes minutes per shot on this Mac, and its strengths (a 3D camera, volumetric light) matter only for a few shots per part.

---

## 6. Improvements to the traditional scene pipeline (and transitions for both modes)

### 6.1 Shots instead of paragraphs

Pacing presets set the target length of a shot:

| Pacing | Shot length | Typical use |
|---|---|---|
| Calm | 6–10 s | Reflective stories, slow documentaries |
| **Balanced** 🔶 | 4–7 s | Default |
| Lively | 2.5–5 s | Social shorts, action |

The hook is planned one step faster and the conclusion one step calmer.

**The splitting algorithm** is deterministic and fully unit-tested:
- Walk each section's sentences, using estimated seconds (word count ÷ measured words per second).
- End a shot at a sentence end once its length is within the range.
- Split a sentence that is longer than the maximum at a clause boundary. `split_sentences` already breaks sentences over 220 characters at commas.
- Merge a trailing fragment shorter than the minimum into the previous shot.
- The LLM can mark a shot as `hold`, for a dense visual such as a map, which allows up to 2 s more. It can mark a shot as `list`, which gives one shot per item.

**Result at Balanced pacing:**

| Video length | Shots |
|---|---|
| 60 s | about 9–12 (today: 6) |
| 2 min | about 18–24 (today: 10) |
| 5-min part | about 45–60 |

The count follows the narration, not a fixed number, and the 🔶 minimum shot length stops it from being inflated.

### 6.2 Every shot has a purpose

For each shot, the planner returns:
- a `shot_type`: establishing, wide, medium, close-up, detail, aerial or abstract
- its subject and keywords
- the media type
- an optional overlay, at most one per section
- the mood, the location, and a `time_jump` flag

The planner runs **one section at a time, 5–8 shots per call**. This keeps a 3B model reliable, shows progress, and lets a job resume from the last finished section.

### 6.3 Variety without repetition

These rules run after the LLM and are deterministic:
- Adjacent shots must differ in shot type or main subject.
- No search query repeats within 3 shots.
- A **perceptual hash** (64-bit dHash with Pillow, no new dependency) rejects near-duplicates anywhere in the project: the same photo from two providers, or a resized copy.
- Media search keeps its top 5 candidates and picks the best one that isn't a duplicate.
- Picking the same media again on purpose (a callback) is allowed when you choose it by hand.

### 6.4 Continuous narration across cuts

This is a timeline change:

- **Inside a section:** the visual cut lands about 0.15 s before the next sentence starts, as an editor would cut. The narration gap is just the natural sentence pause (0.24 s).
- **Between sections:** a 0.6–0.9 s breath, and a larger transition.
- **Extra hold time** from the fit step goes only at section ends, never after every shot.
- The intro and outro are unchanged.

### 6.5 Editing

- **Grouping:** the Scenes tab groups shots into collapsible sections.
- **Actions:** edit, add, delete, reorder and regenerate still work on every shot. New actions are *Split shot here*, *Merge with next* and *Regenerate this section's visuals*.
- **Single-shot re-render:** still cheap, thanks to the cache and segmented assembly ([§10.3](#103-segmented-assembly)).

### 6.6 Longer videos

**Durations:**
- **Presets:** 1 min and 2 min.
- **Custom:** 0.5 to 30 min. 🔶 30 min is the cap for one video; anything longer becomes a series.

**Scripts longer than 3 min** use an outline first:
1. One LLM call writes the section titles and a one-line beat for each.
2. Then one call per section, given the outline and the last two sentences of the previous section.
3. Progress is saved per section, so a failed job resumes where it stopped.

### 6.7 Transitions and cinematic finish (both modes)

The **transition director** decides each boundary from:
- whether both sides are in the same section
- a change of place or a time jump
- a change of mood
- a flashback or dream flag
- the pacing, style and intensity
- the previous three transitions

| Situation | Family | Examples | Length |
|---|---|---|---|
| Same place, continuous action | Cut or motion-matched | Cut, short dissolve, or the camera continues in the same direction | 0–0.3 s |
| New section, same place | Soft | Dissolve, `smoothleft`/`smoothright` in the camera's direction | 0.4–0.6 s |
| Change of place | Scene change | Fade; mask wipe (ink, cloud, light); `fadeblack` in dark styles | 0.6–1.0 s |
| Time jump ("years later") | Through colour, with a title | `fadeblack` plus a caption card | 0.8–1.2 s |
| Flashback, dream, vision | Soft white | `fadewhite`, blur dissolve | 0.8 s |
| Action peak (battle, leap) | Motion | Whip pan (directional blur and slide), zoom-through | 0.25–0.4 s |
| Part opening | Cinematic open | Fade from black, slow push-in, music swell, title | 2–3 s |
| Part ending | Cinematic close | Slow fade to black, a "To be continued: Part N+1" card, music resolves | 2–3 s |

**Rules against monotony:**
- The same non-cut transition never appears 3 times in a row.
- At Balanced intensity, 🔶 at most 20% of boundaries use the dramatic families.

**New transitions:**
- **Mask transitions:** `xfade` custom expressions, or `maskedmerge` with procedurally generated luma mattes (ink spreading, smoke, light leaks).
- **Motion transitions:** whip pan and zoom-through.
- **Camera continuity:** the next shot's camera starts moving in the direction the previous shot's camera ended.

**Audio:**
- Every narration clip edge gets a 10 ms fade, so there are no clicks.
- Music crossfades between cues with a 2–3 s equal-power crossfade.
- The fade-in at the start and fade-out at the end are already in place.

**Music synchronisation:**
- Section moods produce a music cue sheet. The track can change at a section boundary, aligned to that boundary's transition.
- Ducking under narration is already in place.
- 🔶 I'll extend `scripts/generate_music.py` with procedural tanpura-drone, flute-like and light-percussion beds (released as CC0), so Ramayan videos don't rely on Western synth pads.
- Your own licensed tracks with mood tags are picked automatically.

---

## 7. Multi-part story architecture and continuity

### 7.1 Concepts

- **Series.** Holds:
  - the title and language
  - the source: your text or just a topic
  - the settings shared by all parts (the style lock)
  - the Story Bible
  - a **cursor**: the current position in the source
  - its parts
- **Part.** An **ordinary project** with a `series_id` and a `part_number`. Opening it, editing its scenes and rendering it work as they do today.
- **Story Bible.** The structured story memory ([§7.6](#76-story-bible-schema)). The series holds the latest version. Each part stores the **snapshot** it was generated from, so regenerating Part 2 later never sees Part 4's events.
- **Source span.** The paragraphs a part covers. Spans never overlap and always run in order.

### 7.2 Input and narration modes

| Input | Narration | Notes |
|---|---|---|
| **Your story text** (recommended) | 🔶 **Narrate as written:** the LLM does not rewrite the narration, it only plans the visuals | Safest for the Ramayan: nothing is invented |
| Your story text | Retell to fit the part length | The LLM condenses each section, with the faithfulness checks in [§7.7](#77-faithfulness-guard-do-not-invent) |
| A topic only, e.g. "Ramayan" | The LLM first writes a series outline. You edit it, then parts are written from it. | A banner says *Generated retelling: check it against a trusted source*. Small local models will get details wrong. |

**Ingestion:**
- **Input:** paste, or upload `.txt` or `.md`. 🔶 Up to 1.5 MB, about 250,000 words.
- **Normalisation:** Unicode NFC.
- **Script detection:** Devanagari or Latin.
- **Headings:** Chapter, Part, Kand/Kanda, काण्ड, अध्याय and markdown `#` count as strong boundaries.
- **Paragraph index:** a numbered list of paragraphs.

### 7.3 Workflow A: split automatically

1. **Analyse.** A series job runs the analysis ([§7.4](#74-reading-a-long-story-with-a-small-local-model)). Results are cached.
2. **Propose parts** ([§7.5](#75-splitting-algorithm)). Each part has a title, a description, its source span, an estimated duration, and its opening and closing lines.
3. **Edit.** You can:
   - rename a part, or edit its description or its text
   - move a boundary by whole paragraphs
   - merge two parts, or split one at a paragraph
   - reorder parts, with a warning that this breaks chronology
4. **Approve.** One draft project is created per part, along with Story Bible v1. In animated mode, the assets are queued.
5. **Generate** one part, several, or "all remaining". Parts are queued one after another. 🔶 If one fails, the queue continues with the next, and you can retry the failed part on its own.

### 7.4 Reading a long story with a small local model

- **Chunks:** about 900 words each, cut at paragraph boundaries. Analysis calls use a context of 8,192 tokens 🔶; the provider default stays at 4,096.
- **Per chunk, the model returns JSON with:**
  - paragraph summaries
  - a 0–1 score for how good a break is after each paragraph
  - events: title, paragraph range, characters and location
  - characters: name, aliases, role, and appearance only where the text states it, each with a short quote as evidence
  - locations and time markers
- **Evidence check:** any item whose quote is not actually in the chunk is dropped. This is a cheap guard against invented details.
- **Merging:**
  - Characters are merged by normalised name and an alias table (Ram, Rama, Shri Ram, राम, श्रीराम). The LLM is asked only about ambiguous pairs.
  - Events are ordered by paragraph.
  - Relationships come from characters who appear in the same events.
- **Speed (estimate):**
  - about 10 s per chunk with `qwen2.5:3b`, about 25 s with a 7B model
  - a 50,000-word story: about 9 min (3B) or 25 min (7B), run once and cached per chunk
  - editing the text re-analyses only the chunks that changed
  - Workflow B analyses only the next window

### 7.5 Splitting algorithm

The splitter is deterministic and tested.

- **Target length:** 🔶 5 min per part; you can choose 3–15. The word target is the minutes × the measured words per second (verbatim), or × your compression ratio (retelling).
- **Where it may cut:**
  - **Candidates:** paragraph ends.
  - **Forbidden:** anywhere inside an event.
  - **Bonus:** headings and high break scores.
- **How it chooses:** dynamic programming minimises the deviation from the target length plus a penalty for weak break points. Hard limits are 0.6× to 1.5× the target.
- **Result:** spans that are chronological, don't overlap, and start and end at event boundaries. Each part therefore has a beginning, middle and end, and no important event is cut in half.
- **Titles and descriptions:** one small LLM call per part, from the paragraph summaries, e.g. "Part 2: The Exile Begins".

### 7.6 Story Bible schema

The Story Bible is JSON, validated with Pydantic and editable in the UI.

```yaml
characters:
  - id: char_ram
    name: Ram
    aliases: [Rama, Shri Ram, राम]
    role: protagonist
    description: Prince of Ayodhya, eldest son of King Dasharath
    appearance: …          # source: text | suggested | you
    clothing: …
    colours: […]
    first_part: 1
    status: in exile
    pronunciation: Raam      # feeds the voice lexicon
    assets: {canonical: ast_…, variants: {calm: ast_…, resolute: ast_…}}
    locked: true             # automatic updates never change locked fields
locations:      [{id, name, description, era, palette, default_time_of_day, assets, first_part}]
relationships:  [{a: char_ram, b: char_sita, relation: wife}]
events:         [{id, part, order, title, summary, characters, location, source_span}]
part_summaries: [{part, title, summary, ended_with}]
position:       {paragraph: 412, last_event: ev_…, next_direction: "…"}
open_threads:   ["Bharat learns of the exile"]
style:          {visual_style, animation_style, palette, costume_notes, music_palette, voice, caption_style}
glossary:       {Lakshman: "Luck-shmun"}
```

- **Suggested details.** An appearance the source doesn't describe is marked *suggested* and needs your confirmation. For mythology, the suggestion can follow traditional iconography, but you decide.
- **Updates after each part.** An update step adds:
  - the part's events and summary
  - new characters and places
  - open threads and the new position

  It never changes locked fields. 🔶 Changes are applied immediately and listed in a *Story Bible changes* panel, where each one can be undone.

### 7.7 Faithfulness guard ("do not invent")

- **Narrate as written:** the narration is your text, so there is nothing to check.
- **Retold or generated narration** is checked section by section:
  1. **Names:** every name must exist in the Story Bible or the source span, matched through the transliteration-aware alias table. Unknown names are flagged.
  2. **Dialogue:** quoted speech must closely match a quote in the source span. Otherwise it is flagged, with a *convert to reported speech* action.
  3. **Coverage:** each event in the span should be mentioned. Missing events are flagged.
  4. **Order:** events must be mentioned in source order.
  5. **Repetition:** high word-sequence overlap with earlier parts' narration is flagged as *may repeat Part 1*.
- **Fixing:** flags appear on the Script tab with the sentence highlighted, and one click either reverts the section to the source text or regenerates it.

### 7.8 Workflow B: generate the next part

1. **Proposed parts exist (Workflow A):** *Generate next part* starts the next proposed part.
2. **One part at a time (no proposal):**
   1. Analyse only the window from the cursor to 1.6× the target length.
   2. Choose the best cut with the same scorer as [§7.5](#75-splitting-algorithm).
   3. Create part N+1 for that span and move the cursor forward.
   4. Generate the part with:
      - the Story Bible snapshot
      - the previous part's summary and closing lines
      - the list of events already told, so nothing is repeated
3. **Topic-only series:** the next part takes the next beats of the outline.
4. **Openings and endings:**
   - **Opening:** 🔶 a 10–20 s *Previously…* recap built from the part summaries. It is on by default for Part 2 onwards, and you can turn it off.
   - **Ending:** a *To be continued* card, naming the next part when its title is known.
5. **Regenerating an earlier part** uses that part's stored snapshot. If the Story Bible has changed since, you are asked whether to refresh it.

### 7.9 Ramayan and other mythological or historical stories

- **Faithfulness:** narration is verbatim by default. In retelling mode the guard applies, and no dialogue is invented.
- **Names:**
  - **Pronunciation:** the series glossary is merged into the voice lexicon.
  - **Hindi:** Sanskrit names stay in Devanagari.
  - **English:** names are transliterated consistently through the alias table.
- **Visuals:**
  - **Story Bible style:** costume notes and a palette for the era and region.
  - **Style presets:** *Indian miniature painting*, *Storybook watercolour* and *Painterly cinematic*.
  - **Reused locations:** places such as Ayodhya, Panchavati and Lanka are reused across parts.
- **Hindi fixes:**
  - a Unicode-aware word count that includes Devanagari vowel signs
  - calibration text in the narration language
  - libraqm shaping for captions and titles
- **Hindi output:**
  - **Narration:** the `hi_IN-priyamvada` voice.
  - **Subtitles:** in the narration language, as both an `.srt` file and burned-in captions.
- **Which LLM for Hindi:** `qwen2.5:3b` is weak in Hindi. Phase 0 compares it with `qwen2.5:7b` (Apache-2.0) and `llama3.2:3b` (Hindi is an officially supported language) on a Hindi Ramayan excerpt. Verbatim narration does not depend on this choice.
- **Sensitivity:** depictions of deities matter. Generated character art always needs your approval before it is used, and it is never approved automatically.

---

## 8. Database and API changes

### 8.1 Migration approach

- **Runner:** a new `backend/database/migrations.py` holds numbered migration steps and stores the version as `schema_version` in `app_settings`.
- **Backup:** before any pending step runs, it checkpoints the WAL and copies `data/app.db` to `data/backups/app-<timestamp>-v<N>.db`.
- **Step 1** rebuilds `generation_jobs` with:
  - a nullable `project_id`
  - a new `series_id`
  - a partial unique index for active series jobs

  SQLite cannot drop NOT NULL in place, so the step creates a new table, copies the rows and swaps the tables, all in one transaction.
- **New columns** are declared nullable with Python-side defaults, so the existing `_add_missing_columns` upgrades older databases automatically.
- **Testing:** the migration is tested against a copy of an old database, like the existing test for added columns.

### 8.2 New tables

**`story_series`**

| Field | Contents |
|---|---|
| `id`, `title`, `language` | |
| `source_kind` | `text` or `topic` |
| `source_text`, `source_hash`, `source_meta` | Paragraph offsets and detected headings |
| `split_mode` | `auto` or `incremental` |
| `part_target_seconds` | |
| `narration_mode` | `verbatim` or `adapt` |
| `adapt_ratio` | |
| `defaults` (JSON) | Video mode, aspect ratio, style, voice, rate, music, captions, animation settings, pacing and resolution |
| `analysis` (JSON) | The per-chunk analysis cache |
| `proposal` (JSON) | Proposed parts |
| `bible` (JSON), `bible_version` | |
| `cursor` (JSON) | |
| `status` | `draft`, `analyzing`, `proposed`, `active`, `completed` or `failed` |
| `error`, `warnings` | |
| `created_at`, `updated_at`, `edited_at` | |

**`visual_assets`**

| Field | Contents |
|---|---|
| `id`, `series_id`, `project_id` | Both owner IDs are nullable |
| `kind` | `character`, `location`, `prop`, `illustration` or `texture` |
| `entity_key` | The Story Bible ID, e.g. `char_ram` |
| `variant` | |
| `source` | `generated`, `upload`, `stock` or `builtin` |
| `status` | `pending`, `ready`, `approved`, `rejected` or `failed` |
| `local_path`, `cutout_path`, `depth_path`, `layers` (JSON), `thumbnail_path` | |
| `prompt`, `negative_prompt`, `seed`, `model`, `model_hash` | |
| `width`, `height` | |
| `license`, `attribution` | |
| `meta` (JSON) | |
| `created_at`, `approved_at` | |

### 8.3 Changed tables

All new columns are nullable.

| Table | New columns |
|---|---|
| `projects` | `video_mode`, `animation` (JSON settings), `pacing`, `series_id`, `part_number`, `source_span` (JSON), `story_context` (JSON: the Story Bible snapshot plus the previous part's summary used), `part_summary`, `narration_mode`, `checks` (JSON: the latest quality-check results). `duration_target` stays an integer; only the API validation changes. |
| `scenes` | `section_index`, `shot_type`, `mood`, `location_key`, `characters` (JSON), `animation` (JSON spec), `engine` (`auto`, `ffmpeg`, `compositor` or `blender`), `engine_used`, `engine_note`, `preview_path`, `visual_hash` (dHash of the chosen media) |
| `generation_jobs` | `project_id` becomes nullable; new `series_id` and an active-job index per series. New job types: `series_analyze`, `series_next_part`, `series_bible_update`, `assets`, `scene_preview`. |

### 8.4 API

**New endpoints**

| Endpoint | Purpose |
|---|---|
| `POST /api/series` | Create a series: title, language, text or topic, split mode, part length, narration mode, defaults |
| `GET /api/series` · `GET /api/series/{id}` | List series; get one with its parts, proposal, Story Bible version, cursor and active job |
| `PATCH /api/series/{id}` · `DELETE /api/series/{id}` | Edit settings (optionally applying them to existing parts); delete the series, and its parts with `?with_parts=true` |
| `PUT /api/series/{id}/source` | Replace or append source text; only changed chunks are re-analysed |
| `POST /api/series/{id}/analyze` | Job: analyse the text and propose parts |
| `GET`/`PUT /api/series/{id}/proposal` · `POST …/proposal/approve` | Read or edit the proposed parts; approve them, which creates the part projects |
| `POST /api/series/{id}/parts/next` | Job: create and prepare the next part (Workflow B) |
| `POST /api/series/{id}/generate` | Queue selected or all remaining parts, with an optional render |
| `GET`/`PUT /api/series/{id}/bible` · `PATCH …/bible/{section}/{item_id}` | Read or replace the Story Bible (validated, returns a diff); edit one character, location or event |
| `POST /api/series/{id}/bible/update-from-part/{n}` | Job: extract updates from a part again |
| `GET /api/series/{id}/events` | Server-sent progress events, the same pattern as for projects |
| `GET /api/series/{id}/assets` · `POST …/assets/generate` | List art by character or place; generate missing or selected art |
| `POST /api/assets/{id}/approve` · `/reject` · `/regenerate` · `POST /api/assets/upload` | Asset review |
| `POST /api/scenes/{id}/preview` | Job: a low-resolution animated preview |
| `POST /api/scenes/{id}/split` · `/merge-next` · `POST /api/projects/{id}/sections/{n}/regenerate` | Shot editing |
| `GET /api/projects/{id}/checks` | The latest quality-check results |

**Changed endpoints**

| Endpoint | Change |
|---|---|
| `POST /api/projects`, `PATCH /api/projects/{id}` | Add `video_mode`, `pacing` and `animation`. `duration_target` becomes any integer from 30 to 1,800. `input_mode` gains `story`. |
| `PATCH /api/scenes/{id}` | Add the animation fields, `engine`, `section_index`, `shot_type`, `mood`, `location_key` and `characters` |
| `GET /api/options` | Add video modes, pacing, animation presets, camera moves, effects, visual styles, transition families and the duration range |
| `GET /api/health` | Add animation engines, depth, cut-out, image model, Blender, libraqm and free memory |
| `GET /api/projects` | Add `series_id` and `part_number`. New filter `?series_id=`. |

---

## 9. Frontend changes and user workflow

The existing design is kept: the dark zinc theme and the `Card`, `Field`, `Segmented` and `Toggle` components.

| Where | Change |
|---|---|
| **Create** (`app/create/page.tsx`) | Step 1 asks *What are you making?*: **Single video** or **Story series**. Next comes **Video style**, as two cards: Traditional or Animated Storytelling. The input choices become Topic, Script, or **My story** (long text or a file). Duration offers 1 min, 2 min and Custom; for a series it becomes the part length. **Fine-tune animation** is collapsed and pre-filled with the defaults in [§3.8](#38-animation-settings-in-plain-language). The summary card gives an estimated generation time based on the Phase 0 measurements. |
| **Story series list** (`app/series/page.tsx`, new) | Cards showing the title, part count, progress and next action |
| **Series layout** (`app/series/[id]/…`, new) | Tabs: **Parts**, **Story & split**, **Story Bible**, **Characters & places**, **Settings** |
| **Parts** | A table of number, title, length and status (Planned, Script ready, Scenes ready, Rendering x%, Rendered, Failed). Each row has Open, Generate, Render and Retry. The page has **Generate next part** and **Generate all remaining** buttons and shows the queue. |
| **Story & split** | The source text with part boundaries marked, and a proposal editor. Each part is a card with its title, description and text, buttons to move a boundary up or down, and Merge and Split. There is an **Approve parts** button. |
| **Story Bible** | Editable tables for characters, locations, relationships and timeline (events by part). Also part summaries, open threads, style and glossary. Each item has a lock toggle, and a *changes* panel offers undo. |
| **Characters & places** | For each character or place: the canonical image and its variants, with approve, regenerate, upload and cut-out preview. It also shows the image model's status. |
| **Part project pages** | A breadcrumb (*Ramayan › Part 2*) and links to the previous and next parts. The Preview tab gets **Generate next part**. |
| **Scenes tab** | Shots grouped by section. Split and merge actions. For animated projects, an **animation panel** (characters, place, camera, effects, engine, intensity) and a **Preview animation** button. |
| **Settings** | A new *Animation* section: the health of each engine; install buttons that show each download's size and licence; the status of the heavy-work lock; the Blender path; a low-memory mode |
| **Sidebar** | Add **Story series** |
| `lib/types.ts`, `lib/api.ts`, `lib/hooks.ts` | New types and calls, and a series SSE hook |

**Walk-through: a Ramayan series**

1. Click New → **Story series**. Paste the Ramayan text, or upload it. Choose Hindi, Animated Storytelling, Indian miniature painting, 9:16, 5-minute parts, and the Hindi voice.
2. Click **Analyse**. The Progress view shows the chunks being read.
3. On **Story & split**, review the proposed parts, rename *Part 3*, and move one boundary down two paragraphs. Click **Approve**.
4. On **Story Bible**, confirm Ram, Sita and Lakshman's appearance and clothing, and lock them.
5. On **Characters & places**, approve the art for each, or upload your own.
6. Under **Parts**, open Part 1 and generate it. Review the scenes, preview a few, then render.
7. Click **Generate next part** whenever you're ready. Part 2 starts with a short recap, uses the same characters and places, and continues from where Part 1 ended.

---

## 10. Background worker and rendering changes

### 10.1 Jobs and stage plans

**New stages:**

| Mode | Stages |
|---|---|
| `prepare`, animated | script → shots → visual plan → **assets** (art, cut-outs, depth) |
| `render`, animated | voice → fit → **animate** (engine per scene) → assembly → checks |
| Traditional | unchanged, plus a **checks** stage |

**New job types:**

| Job type | Does |
|---|---|
| `series_analyze` | Analyse the source text and propose parts |
| `series_next_part` | Create and prepare the next part |
| `series_bible_update` | Update the Story Bible from a part |
| `assets` | Make or refresh art |
| `scene_preview` | Render a low-resolution preview of one scene |

### 10.2 Series orchestration

- **Concurrency:** one active job per series, and one per project (that rule already exists).
- **Generate all:** builds a queue. Each part is a separate job, and when it finishes, the next part is queued.
- **Failures:** a failed part is marked failed, the queue continues 🔶, and you retry that part alone.
- **Worker changes:** `run_job` dispatches series jobs to a new `SeriesPipeline`. The failure handling copes with series jobs, which have no project.

### 10.3 Segmented assembly

**How it works:**
- Each shot's clip is cut to its body: the part outside the transitions.
- Each transition is rendered as its own short clip, from the tail of one shot and the head of the next.
- The bodies and transitions are encoded with identical settings and joined with FFmpeg's concat demuxer **without re-encoding**.
- The audio is mixed once and muxed in at the end.

**Gains:**
- **Memory:** bounded, whatever the number of shots.
- **Editing one shot** re-renders that shot, its two transitions and the join, which takes seconds.

**Rollout:** it ships behind a flag. Once it matches the current output in the existing end-to-end tests, it becomes the only path.

### 10.4 Memory and the heavy-work lock

- **The lock:** a `ResourceGovernor` lets only one heavy task run at a time, across worker threads: the image model, Blender, the compositor or the final encode.
- **Before the image model loads,** Ollama is asked to unload its model (`keep_alive: 0`), which frees 2–5 GB.
- **Free memory** is read from `vm_stat` before each heavy step. If it is too low, the job waits, then fails with a clear message.
- **The compositor** uses 🔶 at most 3 processes and a bounded frame queue. It never holds a whole video in memory.
- **The audio mix** is processed in blocks for videos over 10 minutes.
- **`WORKER_CONCURRENCY`** stays 1.
- **Low-memory mode:** 480p previews, one compositor process, and the image model never runs during a render.

### 10.5 Quality checks after every render

The checks that exist today stay: duration against the timeline, streams, a full decode, and missing media.

**New checks:**

| Check | Flagged when |
|---|---|
| `blackdetect` | 0.3 s or more of black, outside intentional fades |
| `freezedetect` | 🔶 2 s or more of frozen frames |
| `silencedetect` | A gap of 0.8 s or more inside a section's narration |
| `ebur128` loudness | 🔶 Outside −16 LUFS ±2 for web |
| Peak level | Above −1 dBFS |
| Format | Resolution or aspect ratio not as requested |
| Subtitles | Cues out of order, or outside the video's length |

- **Recording:** results are stored in `projects.checks`.
- **Soft problems** become warnings that carry timestamps and a jump-to link in Preview.
- **Hard problems** fail the job with a clear error.

### 10.6 Caching and storage

- **Cache keys:**

  | Cached item | Keyed by |
  |---|---|
  | Generated images | prompt, seed, model hash and size |
  | Depth maps and cut-outs | the source image's hash |
  | Scene clips | spec plus art fingerprints |
  | Story analysis | chunk hash |
  | Transition clips | the hashes of both neighbours |
- **Storage clean-up:**
  - The last 3 renders are kept, as now.
  - 🔶 Intermediate clips of parts not edited for 14 days are deleted; the cache rebuilds them on demand.
  - Settings shows disk usage.

### 10.7 Resume

- **Within a part:** steps were already idempotent. In addition, script writing and planning save progress per section, and each asset has its own status. A failed part resumes where it stopped.
- **Across the series:** other parts are never touched.

---

## 11. CPU and RAM on this Mac

**Memory budget (16 GB):**

| Consumer | Typical |
|---|---|
| macOS, browser, Next.js | 4–6 GB |
| Ollama: 3B model / 7B model | 2.5 GB / 5 GB, unloaded before the image model loads |
| API and worker | 0.5 GB |
| Compositor (3 processes) | 1 GB |
| FFmpeg | 0.3–0.6 GB |
| SDXL image model (optional) | 7–9 GB, only while nothing else heavy runs |

**Time estimates** (Phase 0 measures these):

| Work | M4 estimate |
|---|---|
| Analysing a 50,000-word story | 9 min (3B) / 25 min (7B), once, then cached |
| Script for a 5-minute part | Verbatim: seconds. Retelling: 2–4 min. |
| Visual planning for a 5-minute part (about 55 shots) | 2–4 min (3B) |
| Art for Part 1 (6 characters, 5 places, 8 illustrations) | 5–12 min with SDXL + Lightning. Later parts mostly reuse it. |
| Voice for 5 minutes of narration | Under 1 min |
| Animated render of a 5-minute part at 720p | 3–8 min |
| Assembly and checks | 1–2 min |
| **Total for Part 1 / later parts** | **About 20–35 min / 10–20 min** |
| Traditional 1-minute video | As today, plus about 20–40 s for the extra shots' media searches |

**Media search limits.** More shots mean more searches. Pixabay allows 100 requests a minute and its searches are cached. Openverse without a key allows about 10 a day. So a free Pixabay key becomes necessary for videos of 2 minutes or more, and the app will say so.

---

## 12. Licensing and cost

| Component | Licence | Commercial use | Disk |
|---|---|---|---|
| FFmpeg (Homebrew) | GPL build, run as a separate program | Yes; the output is yours | Installed |
| NumPy · OpenCV (headless) · Pillow | BSD · Apache-2.0 · HPND | Yes | About 50 MB (OpenCV) |
| pyobjc (Apple Vision bindings) | MIT | Yes | About 20 MB |
| Depth Anything V2 **Small** | Apache-2.0 | Yes. The Base and Large models are non-commercial and are not used. | About 100 MB |
| rembg and its u2net/isnet models | MIT / Apache-2.0 | Yes | About 170 MB, fallback only |
| PyTorch · diffusers | BSD-3 · Apache-2.0 | Yes | About 0.5 GB, only if you approve image generation |
| SD 1.5 · SDXL 1.0 · SDXL-Lightning | CreativeML OpenRAIL-M · OpenRAIL++-M | Yes, with the licences' use restrictions | About 2 GB · about 7 GB · about 0.4 GB |
| FLUX.1-schnell | Apache-2.0 | Yes | 8–12 GB quantised; not recommended at 33 GB free |
| SDXL-Turbo, FLUX.1-dev | Non-commercial | **No.** Not used. | – |
| Blender (optional) | GPL-2.0+ | Yes; renders are yours. The scene script must be GPL-compatible if you distribute the app. | About 1–1.5 GB |
| Remotion (not planned) | Remotion License | Free up to 3 employees; larger companies need a paid licence | – |
| Manim (adapter slot only) | MIT | Yes | – |
| `qwen2.5:3b` (current default) | Qwen Research License | **No** (already noted in the README) | Installed |
| `qwen2.5:7b` | Apache-2.0 | Yes | 4.7 GB |
| `llama3.2:3b` | Llama 3.2 Community License | Yes, with a "Built with Llama" attribution | 2.0 GB |
| Piper and its voices | Unchanged from today | Unchanged; each voice has its own licence on its model card | Installed |
| Music | Synthesised locally, CC0 | Yes | Small |
| Raja Ravi Varma paintings (through Openverse) | Public domain | Yes | – |

**Cost:** no paid APIs and no subscriptions. The only costs are disk space and rendering time. Every model is opt-in, and its size and licence are shown before it downloads. **Disk is tight at 33 GB free:** the full optional set (SDXL, PyTorch and Blender) needs about 9–10 GB.

---

## 13. File-by-file implementation breakdown

### Backend: new

| File | Purpose |
|---|---|
| `backend/database/migrations.py` | Versioned migrations, backup, rebuild of `generation_jobs` |
| `backend/services/story/ingest.py` | Normalisation, paragraphs, headings, script detection |
| `backend/services/story/analysis.py` | Per-chunk analysis, evidence check, merging, aliases |
| `backend/services/story/splitter.py` | Dynamic-programming splitter for Workflows A and B |
| `backend/services/story/bible.py` | Story Bible schema, updates, locks, snapshots, diffs and undo |
| `backend/services/story/continuity.py` | Context for prompts, events already told, recap text, repetition check |
| `backend/services/story/faithfulness.py` | Name, dialogue, coverage and order checks |
| `backend/services/story/series_service.py` | Approving proposals into parts, next part, cursor, applying settings to parts |
| `backend/services/pipeline/series_pipeline.py` | Runs series jobs |
| `backend/services/script/long_form.py` | Outline-then-sections scripts; turning a part's text into a script (verbatim or retold) |
| `backend/services/scenes/shots.py` | Pacing presets and shot splitting |
| `backend/services/scenes/variety.py` | Diversity rules and the near-duplicate media filter |
| `backend/services/transitions/director.py` | Transition rules and new transition definitions |
| `backend/services/animation/spec.py` | AnimationSpec models and hashing |
| `backend/services/animation/director.py` | Shot plus Story Bible → spec; continuity and screen direction |
| `backend/services/animation/presets/{camera,motion,fx,text}.py` | Preset libraries |
| `backend/services/animation/compositor/{engine,layers,camera,particles,effects,easing,encoder}.py` | The 2.5D compositor, which pipes raw frames to FFmpeg |
| `backend/services/animation/layering.py` | Depth bands, feathering, inpainting |
| `backend/services/assets/service.py`, `prompts.py` | Asset lifecycle, prompts built from the Story Bible, approval, cache |
| `backend/services/resources.py` | The heavy-work lock, memory check, Ollama unload |
| `backend/providers/animation/{base,compositor,ffmpeg_kenburns,blender}.py` | Engine interface and implementations (Blender in Phase 7) |
| `backend/providers/imagegen/{base,diffusers_mps,mock}.py` | Optional image generation |
| `backend/providers/cutout/{base,apple_vision,rembg,mock}.py` | Cut-outs |
| `backend/providers/depth/{base,depth_anything_onnx,mock}.py` | Depth maps |
| `backend/utils/imagehash.py` | dHash and Hamming distance |
| `backend/api/routes_series.py`, `routes_assets.py` | New endpoints |
| `backend/blender/scene_builder.py` | Runs inside Blender: JSON spec → scene (Phase 7, GPL-compatible) |

### Backend: changed

| File | Change |
|---|---|
| `backend/models/entities.py` | `StorySeries` and `VisualAsset`; new columns on projects, scenes and jobs |
| `backend/database/session.py` | Call the migration runner from `init_db` |
| `backend/services/pipeline/orchestrator.py`, `steps.py` | Animated stage plans, the assets stage, long-form scripts, shot planning, checks stage |
| `backend/services/script/service.py` | Duration-based plans, and a hand-off to `long_form` for long videos |
| `backend/services/scenes/planner.py` | Planning per section, new fields, mood and location labels |
| `backend/services/renderer/service.py` | Engine dispatch in `_render_scene_clip`, segmented assembly, new checks |
| `backend/services/renderer/timeline.py` | Pauses per boundary, continuous narration, opening and closing sequences |
| `backend/services/renderer/styles.py` | Transition families, pacing presets, animation visual styles, a *Parallax* motion |
| `backend/services/renderer/text_render.py` | Use the libraqm layout when it's available; warn when it isn't |
| `backend/providers/render/ffmpeg.py` | Segment and transition clips, concat without re-encoding, mask, whip and zoom transitions, parallax motion |
| `backend/utils/ffmpeg.py` | Black, freeze, silence and loudness detection helpers |
| `backend/utils/text.py` | Unicode-aware `words()` that includes Devanagari vowel signs (Unicode categories Mn and Mc) |
| `backend/services/voice/service.py` | Calibration text per language; series lexicon merged with the global one; edge fades |
| `backend/services/music/service.py` | Cue sheet, crossfades between tracks, mixing in blocks for long videos |
| `backend/services/media/search.py`, `download.py`, `providers/media/pixabay.py` | Near-duplicate filter, top-5 candidates, illustration search option |
| `backend/services/jobs/service.py` | Job types, series jobs, an active job per series |
| `backend/workers/worker.py` | Dispatch series jobs, the heavy-work lock, failure handling for jobs without a project |
| `backend/providers/registry.py` | Animation, image-generation, cut-out and depth providers |
| `backend/providers/llm/ollama.py` | Context size per call; an `unload()` method |
| `backend/api/schemas.py`, `serializers.py`, `routes_projects.py`, `routes_scenes.py`, `routes_system.py`, `main.py` | New fields, endpoints, options and health checks; register the new routers |
| `backend/config.py`, `services/settings_service.py` | Settings: animation engine, image model, depth and cut-out providers, Blender path, analysis context size, part limits, low-memory mode |
| `backend/requirements.txt` | Add `opencv-python-headless` and `pyobjc-framework-Vision` (macOS only) |
| `backend/requirements-imagegen.txt` (new) | `torch`, `diffusers`, `transformers`, `accelerate`, `safetensors`; optional |

### Frontend

| File | Change |
|---|---|
| `app/create/page.tsx` | Single video or series, video style, story input, custom duration, animation settings |
| `app/series/page.tsx` (new), `app/series/[id]/{layout,page}.tsx` (new) | Series list and layout |
| `app/series/[id]/{parts,story,bible,assets,settings}/page.tsx` (new) | The series tabs |
| `app/projects/[id]/layout.tsx` | Series breadcrumb, previous and next part |
| `app/projects/[id]/scenes/page.tsx` | Section grouping, split and merge, animation panel, preview |
| `app/projects/[id]/preview/page.tsx` | *Generate next part*; quality-check warnings with jump-to links |
| `app/settings/page.tsx` | Animation and engines section |
| `components/animation-panel.tsx`, `series-bits.tsx`, `bible-editor.tsx`, `asset-card.tsx` (new) | Shared UI |
| `components/sidebar.tsx` | Add *Story series* |
| `lib/types.ts`, `lib/api.ts`, `lib/hooks.ts` | Types, API calls, series SSE hook |

### Scripts and docs

| File | Change |
|---|---|
| `scripts/install_models.py` (new) | Downloads the depth model, the optional image model and optional Blender, after showing each one's size and licence and asking for confirmation |
| `scripts/bench_animation.py` (new) | Phase 0 benchmarks; can be re-run at any time |
| `scripts/generate_music.py` | Indian-instrument beds (CC0) |
| `scripts/setup.sh` | Optional steps for the animation extras |
| `README.md`, `docs/CONFIGURATION.md`, `docs/TROUBLESHOOTING.md`, `docs/PLAN.md` | Updated |
| `docs/ANIMATION.md`, `docs/STORY_SERIES.md` (new) | Engine architecture, spec format, how to add an engine, series workflow |

---

## 14. Testing strategy

**Principles.** The same as today: mock providers for the LLM, media, TTS and the new image, cut-out and depth providers, with the real FFmpeg, so tests need no network and no models. New mocks:

| Mock | Behaviour |
|---|---|
| `MockImageGen` | Draws a flat shape in a colour unique to each Story Bible entity, so sampling frame colours can check that a character looks the same across parts |
| `MockCutout` | Uses a colour key |
| `MockDepth` | Returns a vertical gradient |

**Unit tests (new files)**

| File | Asserts |
|---|---|
| `test_migrations.py` | Old database → new schema with data kept; backup created; active-job index per series works |
| `test_text_hindi.py` | Devanagari word count (the example in §2 gives 11); calibration text per language; caption shaping when libraqm is present |
| `test_shots.py` | Pacing bounds, cuts only at sentence or clause boundaries, short fragments merged, count grows with duration, `hold` and `list` markers |
| `test_variety.py` | Adjacent shots differ; dHash rejects near-duplicates, including a resized copy |
| `test_timeline_continuous.py` | Gaps inside a section ≈ the sentence pause; breaths between sections; the existing ≤45% transition rule still holds |
| `test_transition_director.py` | The rule table; never 3 identical transitions in a row; dramatic ratio; opening and closing |
| `test_assembly_segments.py` | Segmented output matches the current path (duration, sampled frame colours); one-shot edit re-renders 1 clip and 2 transitions |
| `test_quality_checks.py` | Synthetic videos with a black gap, a freeze or a silence are caught; a clean video passes |
| `test_music_cues.py` | Track changes at section boundaries with a crossfade; edge fades remove clicks |
| `test_story_ingest.py` | Headings in English and Hindi, paragraphs, NFC |
| `test_story_analysis.py` | Unsupported items dropped by the evidence check; aliases merged |
| `test_story_splitter.py` | Never cuts inside an event; chronological; within length limits; respects headings; deterministic |
| `test_story_bible.py` | Validation; locked fields survive updates; snapshots; undo |
| `test_faithfulness.py` | An invented name, an invented quote, a missing event and a repeated passage are each flagged |
| `test_series_api.py` | Create → analyse → edit the proposal → approve → parts; *next part* moves the cursor without overlap; series SSE |
| `test_animation_spec.py` | Validation, hashing, determinism |
| `test_compositor.py` | A marker pixel lands where the transforms say; parallax scales with depth; easing; particles are the same for the same seed; captions are drawn; frame count, fps and size are correct |
| `test_director.py` | Mock LLM output → spec; consistent screen direction; unknown IDs dropped; intensity scaling |
| `test_engine_fallback.py` | Blender missing → compositor; compositor error → Ken Burns, with a note |
| `test_assets.py` | Resolution order; Strict mode refuses unapproved art; cache by prompt, seed and model |
| `test_resources.py` | The heavy-work lock serialises work; Ollama unloads before image generation; waits when memory is low |

**End-to-end tests (new)**

| Test | Checks |
|---|---|
| Traditional, 2 min | Shot count within the expected range; no narration gap over 0.5 s inside a section (`silencedetect`); no duplicate media; varied transitions; existing duration, stream and subtitle checks |
| Animated, 1 min, 16:9 and 9:16 | **Real motion:** the mean difference between consecutive frames stays above a threshold in every scene, so no scene is a still; no black frames; duration within ±10%; aspect ratio; each mock character's colour appears in the expected scenes |
| Series | A synthetic 3,000-word story with Kand headings becomes 3 parts. Render Part 1, then *Generate next part*. Check: the same art IDs and the same character colour in Part 1 and Part 2; spans don't overlap; Part 2 has a recap. A failure injected into Part 2's render is retried and resumes without touching Part 1. |
| Hindi | A verbatim Hindi part: SRT in Devanagari; burned-in captions shaped; duration estimate within ±15% |

**How your quality checklist maps to checks**

| Your item | How it's checked |
|---|---|
| Correct story sequence | Spans ordered and non-overlapping; source paragraphs increase scene by scene; frame-colour order (already exists) |
| Correct narration | Verbatim narration equals the source text after normalisation; flags in retelling mode |
| Visual continuity | Director continuity rules (unit tests); the same place keeps the same background |
| Character consistency | Same art IDs across parts; mock colour markers in sampled frames |
| Scene timing | Timeline tests; shot lengths within the pacing bounds |
| Subtitle sync | Cues inside the narration intervals; SRT against the timeline (already exists) |
| Audio quality | Peak and loudness limits, edge fades, `silencedetect` |
| Smooth transitions | `blackdetect`, `freezedetect`, director rules |
| Missing media | Render refuses missing media (already exists); fallback art is flagged |
| Rendering failures | Engine fallback tests; retry and resume tests |
| Final duration | Probe against the timeline (already exists), plus tolerance against the target |
| Aspect ratio | Probed width and height against the request |

**Every phase:** the existing 55 unit and 7 end-to-end tests must pass, together with `npm run lint`, `tsc --noEmit` and `next build`.

**Manual review.** Some things no check can judge: whether the story reads correctly, whether the visuals match the narration, and how the characters look. For each phase demo I will watch the output and note those points.

---

## 15. Implementation phases and complexity

Complexity scale: S = small, M = medium, L = large, XL = very large.

| Phase | Scope | Demo at the end | Complexity |
|---|---|---|---|
| **0. Benchmarks** | Install the approved extras ([§17](#17-decisions-needed-at-approval)). Measure:<br>• a compositor prototype<br>• depth and cut-out speed<br>• image generation per model<br>• Eevee frame time<br>• Hindi quality of three LLMs<br>• libraqm with Pillow<br>No product code. | A table of measured numbers, added to `docs/PLAN.md`, with any defaults adjusted. **I stop and report before Phase 1.** | S–M |
| **1. Foundations** | Migration runner and backup, new tables and columns, custom durations, the three Hindi fixes, render checks, heavy-work lock | Old database upgrades; a Hindi caption renders correctly; all existing tests pass | M |
| **2. Better Traditional mode** | Shot splitter and pacing, planning per section, variety and dHash, continuous-narration timeline, transition director and new transitions, segmented assembly, music cues and edge fades, long-form scripts, Scenes tab grouping, split and merge | A 2-minute video with about 20 shots and no gaps; a 10-minute video | L |
| **3. Story series** | Series model, ingestion, analysis, splitter, proposal editor, approve, Story Bible and editor, snapshots, *Generate next part*, faithfulness guard, recap and *to be continued* cards, series pages. Works with Traditional mode. | A long sample story → 3 parts, then Part 4 through *Generate next part* | XL |
| **4. Animation engine v1** | AnimationSpec, Director, compositor (layers, camera, parallax, character motion, effects, animated text, captions), depth layering, cut-outs, engine registry and fallback, previews, animation panel, settings. Art comes from stock illustrations and uploads. | A 1-minute animated video from uploaded character art | XL |
| **5. Local character and place art** (optional) | Image-generation provider, character sheets, location plates, illustrations, approval UI, variants, style lock, Ollama unloading | Ramayan Parts 1 and 2 with identical characters | L |
| **6. Cinematic polish** | Refined mask, whip and zoom transitions, opening and closing sequences, Indian-instrument music beds, loudness normalisation | Before-and-after comparison videos | M |
| **7. Blender hero shots** (optional) | Blender engine, scene builder, time budget, fallback | One hero shot per part | M–L |
| **8. Hardening and docs** | Performance tuning for 15-minute parts, storage clean-up, docs, full test pass, sample videos | A full sample series | M |

**Why this order:**
- **Traditional first:** its timeline and assembly changes are prerequisites for everything else, and they improve all videos immediately.
- **Series second:** you called it the most important part, and it works with Traditional mode.
- **Animation third:** it can then rely on the Story Bible and the asset library.

Each phase can be used on its own when it is done.

---

## 16. Risks, limitations and fallbacks

| Risk | Mitigation / fallback |
|---|---|
| **Small local LLMs** miss things in long-story analysis, Hindi and visual planning | Small schemas, chunking, evidence checks, deterministic merging, review gates, verbatim narration by default, and a recommendation to use a 7B model for series |
| **"Animated" expectations.** 2.5D cut-out animation is not Pixar. | The style is stated plainly in the UI. Previews come early. Layered art is supported later. Blender handles hero shots. |
| **Generated characters drift** | Approved cut-outs are reused; Strict mode; variants are made from the canonical image; characters are never generated afresh per scene |
| **Inaccurate or inappropriate depictions** (especially of deities) | Mandatory approval, negative prompts, and your own uploads preferred |
| **RAM pressure** (16 GB) | Heavy-work lock, Ollama unloading, memory checks, one job at a time, low-memory mode |
| **Disk** (33 GB free) | Models are opt-in, with their sizes shown; clean-up policy; 🔶 a warning below 10 GB free |
| **Long render times** for long parts | Caching, segmented assembly, previews, an overnight queue with sleep prevention (already exists) |
| **Thin stock media for mythology** | Illustration search, public-domain paintings through Openverse, uploads, generated art |
| **SQLite migration** | Automatic backup, one transaction, tested on a copy of an old database |
| **Size of the work** | Each phase is usable on its own; Traditional-mode regression tests run in every phase |
| **libraqm may not load** into the venv's Pillow | Phase 0 tests this. Fallbacks: build Pillow against Homebrew's libraqm, or shape text with `uharfbuzz` (Apache-2.0) and draw the glyphs. |
| **Next.js 16 breaking changes** | Read the bundled docs before frontend work, as `frontend/AGENTS.md` requires |
| **Remotion and Blender licence terms** | Remotion is deferred; Blender's scene script is kept GPL-compatible |
| **More media searches** hit provider limits | Search cache and throttling; a Pixabay key is required for videos of 2 minutes or more, with a warning |

**Fallback chain summary:**

| If this fails | It falls back to |
|---|---|
| Blender | the compositor, then Ken Burns |
| Image model | stock illustration, then upload, then a styled card flagged for review |
| LLM visual planner | the heuristic planner (exists) and a default animation spec |
| Depth map | a flat layer with Ken Burns |
| Cut-out | the whole image, used as an illustration |
| A part in a series | the other parts continue, and the failed part can be retried alone |
| A quality check | a warning, or a failed job with a clear message |

---

## 17. Decisions needed at approval

1. **Commercial use?** If you will publish commercially, I'll switch the default LLM away from `qwen2.5:3b`, which is non-commercial only, and keep every model on a commercial-friendly licence. Remotion stays out either way.
2. **Local image generation (Phase 5).** May I install PyTorch and diffusers (about 0.5 GB) and one model: SDXL with Lightning (about 7.5 GB) or SD 1.5 (about 2 GB)? Phase 0 picks between them by measured speed. Without image generation, animated mode uses stock or uploaded art, and character consistency then depends on your uploads.
3. **Blender (Phase 7).** Include it (about 1–1.5 GB) or skip it?
4. **Phase 0 downloads.** May I download:
   - `opencv-python-headless` and `pyobjc-framework-Vision` (about 70 MB)
   - Depth Anything V2 Small (about 100 MB)
   - `libraqm` from Homebrew
   - `qwen2.5:7b` (4.7 GB) and `llama3.2:3b` (2.0 GB), for the Hindi comparison

   Plus the models from items 2 and 3 if you approve those.
5. **Defaults to confirm, or change:**
   - Narrate your own text as written
   - 5-minute parts
   - *Previously…* recap on from Part 2
   - Strict character consistency
   - Balanced pacing (4–7 s shots)
   - 30-minute cap on a single video
   - Painterly cinematic visual style

Your approval of this plan starts Phase 0 only. I will report the measured numbers before writing any product code, and I'll ask before any download not listed above.

### 17.1 Answers and what was built (2026-12-22)

**Your answers:**

| # | Question | Answer |
|---|---|---|
| 1 | Commercial use? | **No, personal use only.** `qwen2.5:3b` stays the default. |
| 2 | Local image generation | **SDXL-Lightning** (4-step UNet, fp16-fix VAE). PyTorch and diffusers installed; about 7 GB of models in `models/sdxl`. |
| 3 | Blender | **Skipped for now.** It was only for optional hero shots; it can be added later. |
| 4 | Phase 0 downloads | **Approved and installed:** OpenCV, Apple Vision (pyobjc), Depth Anything V2 Small (ONNX), libraqm. **Not downloaded:** `qwen2.5:7b` and `llama3.2:3b`, so the Hindi comparison is not done. |
| 5 | Defaults | **Painterly cinematic** confirmed. **7–8 minute videos: later, not now.** The Story Series defaults (5-minute parts, recaps, 30-minute cap) wait until then. |

**Phase 0 numbers (M4, 16 GB):**

| Step | Time |
|---|---|
| SDXL-Lightning model load (cold) | 99 s |
| One 832×1216 character | 37 s |
| One 1344×768 place | 27 s |
| Apple Vision cut-out | 1.2 s |
| Depth Anything V2 Small (CPU, ONNX) | 0.8 s |
| Compositor, 720p frame | about 26 ms (an 8 s scene in 4.7 s) |

**What was built (Animated mode only), and how it differs from §3:**
- A per-video **cast** (up to 3 characters, 2–8 places) and a per-scene **direction** (characters with one action each, place, time, mood, up to 3 effects, camera, shot), written by the LLM with enum-checked JSON and a rule-based fallback.
- **Art drawn once per video** in a separate process; Ollama is unloaded first. Characters are cut out with Apple Vision, or a colour key elsewhere.
- A **NumPy/OpenCV compositor** (`backend/services/animation/`): depth-parallax background, characters with 16 actions, 14 effects, a grade per mood and time of day, and cuts at sentence boundaries. Its output goes through the existing captions, transitions and assembly.
- **Not built:** limb rigs and lip sync, Blender, the Story Series, the density and transition changes from the other sections, and anything for long videos.
- Code map, tests and limits: [HANDOFF.md §0](../HANDOFF.md#0-continuing-on-the-mac-branch-mac) and the README's *Animated videos* section.
