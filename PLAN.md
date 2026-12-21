# Animation Builder: build plan

A local app for this laptop. It generates video with models that fit the hardware, monitors the GPU live, adds sound automatically when a model makes silent clips, and keeps every video and reference in a searchable library.

Written 18 November 2026. Model and memory figures come from the research in this session. Community figures are marked as such and need testing on this laptop.

---

## 1. Goals

| Goal | What "done" looks like |
|---|---|
| Use a compatible model | The app scans the hardware and shows each model as **Ready**, **Needs 32 GB RAM** or **Too heavy**. Only Ready models can be picked, and their settings are locked to values that fit. |
| Monitor the GPU | Live charts for video memory (VRAM), GPU load, temperature, power, system RAM and throttling. Warnings before a job runs out of memory. Peak usage is saved for every job. |
| Add sound automatically | After every render the app checks for an audio track. If there is none and "Auto sound" is on, it runs a video-to-audio model and merges the result. The silent original is kept as a version. |
| Impressive, easy UI | One prompt box, quality presets instead of raw numbers, live preview and progress, smooth animations, dark studio look, keyboard shortcuts, plain-language errors. |
| Store videos and references | Every video is saved with its prompt, settings, seed, model, timings and the references it used. Reference images, videos and sounds live on a board you can tag, search and reuse. |

**Out of scope for version 1:** cloud rendering, multi-user, training or fine-tuning, a node-graph editor (ComfyUI already has one).

---

## 2. Target hardware (scanned in this session)

| Part | Value | What it means for the app |
|---|---|---|
| GPU | RTX 5060 Laptop, 8 GB VRAM (Blackwell) | Needs compressed (GGUF/FP8/NVFP4) models and offloading. Blackwell needs a PyTorch built for CUDA 12.8 or newer. |
| NVIDIA driver | 577.02 | **Update to the latest Studio driver.** CUDA 13 builds of PyTorch need driver 580 or newer. |
| System RAM | 16 GB, a single stick, 1 of 2 slots used | Bigger models offload into RAM. Adding a 16 GB DDR5-5600 stick (32 GB, dual-channel) unlocks the 14B and LTX-2.3 packs. |
| CPU | Ryzen 9 9955HX | Plenty for encoding, thumbnails and the backend. |
| Disk | 634 GB free on C: | Enough. Model packs are about 10–30 GB each. |
| Dev tools | No Python (only the Store alias), Node, Git or ffmpeg | Installing these is step 1 of Phase 0. |

---

## 3. Key decisions

### 3.1 Engine: ComfyUI, run headless behind our own UI
- It already supports every model we need (Wan 2.2, LTX-2.3, HunyuanVideo 1.5), compressed GGUF files, the MMAudio and HunyuanVideo-Foley sound nodes, and SeedVR2 upscaling.
- Its memory management (`--lowvram`, `--reserve-vram`, model offloading) is what makes 8 GB workable. Writing our own model-loading code with diffusers would mean rebuilding all of that.
- It has a documented local API: `POST /prompt` to queue a job, `/ws` for live progress, `/history` and `/view` for outputs, `/interrupt` to cancel, `/free` to unload models, `/system_stats` for VRAM, and `/object_info` to list installed nodes.
- Our app never shows ComfyUI's node graph. Users see one clean UI. Power users can still open ComfyUI to build new workflows, which our app can import.

Alternatives considered:
- **Wan2GP:** excellent at low VRAM, but it's a Gradio app rather than an API, and it covers fewer audio models.
- **SwarmUI:** a ready-made ComfyUI frontend. It's a good reference for ideas, but a fixed design we can't make our own.
- **Pure diffusers:** worst memory behaviour on 8 GB.

### 3.2 App structure: a local web app first, a desktop wrapper later
- **Phases 1–6:** a FastAPI backend plus a React frontend, opened in the browser at `http://127.0.0.1:8787`. This is the fastest to build and debug.
- **Phase 7 (optional):** wrap it in **Tauri 2**, with the Python backend bundled as a sidecar (PyInstaller). Tauri has built-in sidecar process management and installers of a few MB, versus 120–200 MB for Electron.

### 3.3 Separate Python environments
- ComfyUI runs on its **own bundled Python** (the portable build).
- Our backend runs in a **separate venv**.
- Custom-node installs are known to swap out PyTorch, so we never mix the two, and we pin ComfyUI and custom-node versions.

---

## 4. Architecture

```
┌──────────────────────────── Your laptop ────────────────────────────┐
│                                                                     │
│  React UI  (browser now, Tauri window later)                        │
│     │  REST  +  one WebSocket (/api/events)                         │
│     ▼                                                               │
│  Studio backend  — FastAPI on 127.0.0.1:8787                        │
│   ├─ Hardware probe + compatibility engine                          │
│   ├─ Model-pack registry + downloader (Hugging Face, sha256 check)  │
│   ├─ Job queue + orchestrator (one GPU job at a time)               │
│   ├─ ComfyUI process manager (start / health check / restart)       │
│   ├─ ComfyUI client (REST + /ws, workflow templating)               │
│   ├─ GPU monitor (NVML + psutil, 1 sample/sec)                      │
│   ├─ Sound pipeline (ffprobe → video-to-audio → ffmpeg mux)         │
│   └─ Library (SQLite + files: videos, versions, references)         │
│     │  REST + WS on 127.0.0.1:8188 (never exposed to the network)   │
│     ▼                                                               │
│  ComfyUI portable  (--lowvram --reserve-vram 1, pinned version)     │
│   └─ custom nodes: ComfyUI-GGUF, ComfyUI-MMAudio, LTXVideo, …       │
│                                                                     │
│  Disk:  engine/ (ComfyUI + models)   library/ (your videos + DB)    │
└─────────────────────────────────────────────────────────────────────┘
```

### Lifecycle of one render

```
User clicks Generate
  → pre-flight check: model fits? free VRAM / RAM / disk OK? plugged in?
  → fill workflow template → POST /prompt → stream /ws progress to UI
  → execution_success → copy output into library → thumbnails + hover preview
  → ffprobe: does the file have an audio stream?
        yes ─────────────────────────────────────────────┐
        no + Auto sound on → POST /free (unload video model)
                           → run sound workflow (MMAudio)
                           → ffmpeg mux (copy video, encode AAC)
                           → save as new version "with sound" ┘
  → mark done, save timings and peak VRAM/RAM, notify user
```

---

## 5. Model packs: the "compatible model" system

Each model is a **pack**: a YAML file that describes everything the app needs to know. Adding a model means adding a pack, with no code changes.

```yaml
# backend/model_packs/wan22-5b-q4.yaml
id: wan22-5b-q4
name: "Wan 2.2 TI2V-5B"
tagline: "Native 720p, text or image to video"
tasks: [t2v, i2v]
has_audio: false              # → triggers the sound pipeline
license: Apache-2.0
requirements:
  min_vram_gb: 8
  min_ram_gb: 16
  disk_gb: 12                 # approximate, measured at install
files:
  - repo: QuantStack/Wan2.2-TI2V-5B-GGUF
    file: Wan2.2-TI2V-5B-Q4_K_M.gguf
    dest: models/unet
    sha256: "<fill at install>"
  # + text encoder and VAE entries
workflow: workflows/wan22_5b.api.json
bindings: workflows/wan22_5b.bindings.yaml
presets:
  draft:    { width: 1280, height: 704, frames: 49,  steps: 20 }
  balanced: { width: 1280, height: 704, frames: 73,  steps: 30 }
  best:     { width: 1280, height: 704, frames: 121, steps: 40 }
fps: 24
frame_rule: "4n+1"            # Wan needs frame counts like 49, 73, 121
aspects: { "16:9": [1280, 704], "9:16": [704, 1280] }
```

### Planned packs for this laptop

| Pack | Status on this laptop | Output | Sound | Notes |
|---|---|---|---|---|
| **Wan 2.2 TI2V-5B** (GGUF Q4_K_M) | **Ready now** | 1280×704, 24 fps, up to 5 s | No → auto sound | First pack built. Fits 8 GB per ComfyUI docs. |
| **Wan 2.2 14B + Lightx2v 4-step** (GGUF Q3/Q4) | Needs 32 GB RAM | 832×480, 16 fps, 5 s | No → auto sound | Better motion and detail. About 2–3 min per clip on an 8 GB RTX 4060 (community test). |
| **LTX-2.3 distilled** (GGUF Q4_K_M / NVFP4) | Needs 32 GB RAM, experimental | Up to ~720p | **Yes, built in** | Sound skipped automatically. NVFP4 runs natively on Blackwell. The 8 GB claim comes from the community. |
| **HunyuanVideo 1.5 720p distilled** (GGUF) | Experimental | 720p | No | Official minimum is 14 GB. Only add it if a test passes. |

### Sound packs

| Pack | Status | Notes |
|---|---|---|
| **MMAudio** (kijai/ComfyUI-MMAudio, fp16) | Default | Lighter than the video models. Uses the video plus a text prompt. Trained on ~8 s clips, which fits our 2–5 s videos. |
| **HunyuanVideo-Foley XL** | Optional | About 8 GB with offload (official), so it's right at the limit. Higher quality sound effects. |

### Upscale packs (Phase 6)

| Pack | Notes |
|---|---|
| **SeedVR2 3B** (INT8/GGUF, built into ComfyUI) | 480p → 720p. Reported 3–10 min per clip on a 6 GB laptop GPU. |
| **RTX Video upscaling** | To evaluate. Reported as very fast on an RTX 5080 laptop. |

### Compatibility engine
1. **Probe:** GPU name and VRAM (NVML), RAM and free disk space (psutil), driver version, CUDA version reported by ComfyUI's `/system_stats`.
2. **Grade each pack:**
   - **Ready:** every requirement is met.
   - **Needs upgrade:** show the reason, e.g. "Needs 32 GB RAM. You have 16 GB, and the free slot can take one more stick."
   - **Too heavy:** the model can't fit this laptop at all.
3. **Learn over time:** after each job, store the peak VRAM, peak RAM and seconds per step. Then show real estimates ("~6 min on your laptop") and warn when a setting combination has failed before.
4. **Lock settings:** the UI only offers resolutions, frame counts and durations from the pack's presets. Users can't pick a combination that will crash.

---

## 6. Workflow templating (how the app talks to ComfyUI)

1. Build or open the official template in ComfyUI, then use **File → Export Workflow (API)** to get `*.api.json`.
2. Write a small **bindings** file that maps app fields to node inputs:
   ```yaml
   # node IDs below are examples — read the real ones from the exported JSON
   inputs:
     prompt:      { node: "6",  field: "text" }
     negative:    { node: "7",  field: "text" }
     width:       { node: "55", field: "width" }
     height:      { node: "55", field: "height" }
     frames:      { node: "55", field: "length" }
     seed:        { node: "3",  field: "seed" }
     steps:       { node: "3",  field: "steps" }
     start_image: { node: "56", field: "image", optional: true }
   outputs:
     video: { node: "58" }
   ```
3. At startup, call `GET /object_info` and check that every node class each workflow uses is installed. A pack with missing nodes shows "Repair needed" instead of crashing mid-render.
4. Reference images are uploaded with `POST /upload/image` before the prompt is queued.
5. Live progress comes over `/ws?clientId=…` with these messages: `execution_start`, `executing`, `progress` (step x of y), `executed`, `execution_success`, `execution_error` and `execution_interrupted`. Binary preview frames are forwarded to the UI when ComfyUI sends them.
6. **Cancel** calls `POST /interrupt`. **Remove from queue** calls `POST /queue`. **Between stages**, `POST /free` unloads models so the sound model gets the full 8 GB.

---

## 7. GPU and system monitoring

**Source:** `nvidia-ml-py` (imported as `pynvml`, NVIDIA's official bindings) plus `psutil`, sampled once per second in a background task.

| Metric | NVML / psutil call | Shown as |
|---|---|---|
| VRAM used / total | `nvmlDeviceGetMemoryInfo` | Big gauge + chart |
| GPU load % | `nvmlDeviceGetUtilizationRates` | Chart |
| Temperature | `nvmlDeviceGetTemperature` | Gauge, coloured by heat |
| Power draw | `nvmlDeviceGetPowerUsage` | Chart (hidden if the laptop reports N/A) |
| Clocks + throttle reasons | `nvmlDeviceGetClockInfo`, clock event reasons | "Throttling: thermal" badge |
| System RAM, pagefile | `psutil.virtual_memory`, `swap_memory` | Gauge (important: offloading lives here) |
| On battery? | `psutil.sensors_battery` | Warning: "Plug in. The GPU is slower on battery." |
| Free disk | `psutil.disk_usage` | Shown in Models and Settings |

**Behaviour:**
- Samples go to the UI over the shared WebSocket. The backend keeps the last 10 minutes in memory.
- Each job stores a summary: peak VRAM, peak RAM, average and maximum temperature, duration and throttle time. The full timeline is downsampled to one point every 5 seconds.
- **Pre-flight check** before each job: enough free VRAM after `/free`, enough free RAM, at least 5 GB of free disk space, and whether the laptop is plugged in.
- **Live alerts:**
  - VRAM above 95%
  - RAM above 90% (offloading is thrashing the pagefile)
  - GPU above 87 °C
  - Thermal throttling detected
- **Out-of-memory recovery:** if ComfyUI crashes or reports an OOM, restart it, mark the job failed with a plain message ("Ran out of video memory. Try Draft or a shorter clip.") and offer **Retry with lower settings** in one click.
- Windows often doesn't report VRAM per process, so the app shows totals only.

---

## 8. Sound pipeline

1. **Detect:** run `ffprobe` on the output to check for an audio stream. The pack's `has_audio` flag is used as a hint, but the file check decides.
2. **Decide:**
   - **Auto sound** (default): add sound only when the clip is silent.
   - **Off:** keep the clip silent.
   - **Always:** replace even built-in sound.
3. **Sound prompt:**
   - The app pre-fills it from the video prompt, e.g. "waves crashing, seagulls, wind". The user can edit it.
   - Negative prompt defaults to "speech, music, distortion" when the user wants sound effects only.
4. **Run:**
   - Call `/free` to unload the video model.
   - Run the MMAudio workflow with the video, prompt, duration equal to the clip length, and a seed.
   - Optionally make 2–3 variants.
5. **Merge:** `ffmpeg -i video.mp4 -i sound.wav -c:v copy -c:a aac -shortest out.mp4`. The video stream is copied, so there's no quality loss or re-encode.
6. **Save:** the result becomes the version **"with sound"**. The silent original stays as **"original"**. In the detail view the user can switch between sound variants with a waveform display, and pick one as the main version.
7. **Re-run later:** any library video, including imported ones, gets an **Add / redo sound** button.

---

## 9. Library and references

### Folder layout (outside the code, so reinstalling never touches it)
```
%USERPROFILE%\AnimationBuilder\
  library\
    db.sqlite                     ← index (WAL mode, FTS5 search)
    videos\2026\11\<asset_id>\
        original.mp4
        with_sound.mp4
        upscaled_720p.mp4
        thumb.jpg                 ← poster frame
        hover.webp                ← short animated preview for the grid
        meta.json                 ← full copy of prompt/settings (survives DB loss)
    references\<sha256>.<ext>     ← deduplicated by content hash
    trash\                        ← 30-day restore, nothing is hard-deleted
  engine\                         ← ComfyUI portable + models
```

### Database tables (SQLite through SQLModel)

| Table | Key fields |
|---|---|
| `projects` | id, name, cover, created_at |
| `assets` | id, project_id, title, kind (video/image/audio), favorite, rating, created_at, deleted_at |
| `asset_versions` | id, asset_id, label (original / with_sound / upscaled), path, width, height, fps, duration, has_audio, size |
| `generations` | id, asset_id, pack_id, task (t2v/i2v/sound/upscale), prompt, negative, params JSON, seed, workflow hash, status, error, queued/started/finished times, peak_vram, peak_ram, sec_per_step |
| `references` | id, sha256, path, kind, width, height, source note/URL, created_at |
| `asset_references` | asset_id, reference_id, role (start frame / end frame / style / sound) |
| `tags`, `asset_tags`, `reference_tags` | Free-form tags |
| `gpu_samples` | generation_id, t, vram, util, temp, power, ram (downsampled) |
| `prompts_fts` | FTS5 index over prompt, title, tags and notes |

### Library features
- **Grid:** masonry layout, hover to play, filter chips (model, has sound, resolution, project, favourite, date) and full-text search.
- **Detail drawer:**
  - Player with frame stepping and a version switcher
  - Sound waveform
  - The exact settings used, plus the references used as thumbnails
- **Actions:**
  - **Remix** (reopen in Create with the same settings), **Same seed, new prompt**
  - **Use last frame as a new start image** (to continue the shot)
  - **Add sound**, **Upscale**
  - **Export** (with or without sound), **Copy prompt**
  - **Compare:** two or four videos side by side, playing in sync

### Reference board
- Drag and drop images, videos or sound files. Paste from the clipboard. Grab a frame from any library video.
- Tags, notes and source URL. Content-hash deduplication.
- One click to use a reference as the start image for image-to-video. The app shows which videos each reference was used in.

### Backup
- Export or import a project as a `.zip` (files plus `meta.json`).
- The `meta.json` files let the database be rebuilt from scratch.

---

## 10. UI and UX design

### Look and feel
- Dark-first "studio" theme: deep neutral background, glass panels, one vivid accent gradient, high contrast for text. A light theme comes for free from design tokens.
- Motion: page and panel transitions, a progress ring, number counters on the gauges, cards that lift on hover. Respects the Windows "reduce motion" setting.
- Skeleton loaders instead of spinners, optimistic updates, and toast notifications. A Windows notification fires when a render finishes.
- **Command palette** (Ctrl+K) and shortcuts:
  - Ctrl+Enter: generate
  - Space: play/pause
  - F: favourite
  - Delete: move to trash

### Screens
1. **First-run wizard**
   - Hardware scan with animated results
   - "Here's what your laptop can make" cards
   - One-click install of ComfyUI and the first model pack, with per-file progress
   - Test render
2. **Create** (home)
   - Large prompt box with a Text→Video / Image→Video toggle and a reference drop zone
   - Model cards with Ready / Needs upgrade badges
   - **Quality:** Draft · Balanced · Best. **Shape:** 16:9 · 9:16. **Length** slider limited by the model.
   - **Sound:** Auto / Off / Custom prompt
   - Advanced drawer (seed, steps, CFG, negative prompt), closed by default
   - Footer: "≈ 6 min · Fits in 8 GB ✓"
3. **Render panel** (slides in)
   - Stage timeline: Loading model → Sampling 12/30 → Decoding → Adding sound → Saving
   - Live preview frames when available
   - Mini GPU gauges, ETA, Cancel
   - The queue of upcoming jobs
4. **Library:** grid, filters and detail drawer (section 9).
5. **References:** the reference board.
6. **GPU monitor**
   - Full-screen live charts with job start/end markers on the timeline
   - Per-job history, comparing runs by peak VRAM, time and temperature
7. **Models**
   - Installed and available packs, with size, licence, compatibility and download/remove buttons
   - Disk usage, plus a "Repair" action when nodes are missing
8. **Settings:** library and engine paths, ComfyUI flags, defaults, theme, notifications, and Open ComfyUI (advanced).

### Easy-to-use rules
- No raw numbers on the main screen. Presets are shown in plain words.
- Every error says what happened and what to do, with a one-click fix where possible.
- Nothing is ever lost: every render, failed or not, is recorded with its settings.

---

## 11. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Frontend | React + TypeScript + Vite | Fast dev loop, huge ecosystem |
| Styling / components | Tailwind CSS + shadcn/ui (Radix) | Polished, accessible components you own and can restyle |
| Animation | Motion (Framer Motion) | Smooth, declarative transitions |
| Data / state | TanStack Query + Zustand | Server cache plus a small client state |
| Live charts | uPlot (streaming) or Recharts | uPlot handles 1-second streaming updates cheaply |
| Audio waveform | wavesurfer.js | Waveform plus variant A/B |
| Extras | cmdk (palette), react-dropzone, lucide icons, sonner (toasts) | |
| Backend | Python 3.12+, FastAPI, uvicorn, httpx, websockets | Async, simple, same language as the AI tools |
| Database | SQLite (WAL, FTS5) through SQLModel | Zero setup, a single file, fast search |
| GPU monitoring | nvidia-ml-py, psutil | NVIDIA's official bindings |
| Media | ffmpeg / ffprobe (bundled static build), Pillow | Probing, muxing, thumbnails, hover previews |
| Downloads | huggingface_hub (resume + checksum) | Model-pack installs |
| Engine | ComfyUI portable (NVIDIA build), pinned | See section 3.1 |
| Desktop (later) | Tauri 2 + PyInstaller sidecar | Small installer, managed backend process |
| Tests | pytest, Vitest, Playwright | Backend, unit UI, end-to-end |

### Repository layout
```
animation builder/
  PLAN.md
  backend/
    app/
      main.py                 FastAPI app, routes, WebSocket hub
      api/                    jobs.py, assets.py, references.py, models.py, system.py
      core/
        comfy_process.py      start/stop/health/restart ComfyUI
        comfy_client.py       /prompt, /ws, /history, /view, /free, /interrupt
        workflows.py          load api.json + bindings, fill params, validate
        jobs.py               queue, state machine, retries
        gpu_monitor.py        NVML/psutil sampler, alerts, job summaries
        sound.py              ffprobe detect, sound workflow, ffmpeg mux
        library.py            files, versions, thumbnails, trash, export
        compat.py             hardware probe + pack grading
        downloads.py          huggingface_hub installs with progress
      db/                     models.py (SQLModel), migrations
    model_packs/*.yaml
    workflows/*.api.json, *.bindings.yaml
    tests/                    fake ComfyUI server, unit + integration tests
  frontend/
    src/  app/ pages/ components/ features/{create,render,library,references,gpu,models,settings}/ lib/
  desktop/                    Tauri project (Phase 7)
  engine/                     ComfyUI portable + models (git-ignored)
```

### Backend API (local only)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/system` | Hardware, driver, engine status, compatibility summary |
| GET | `/api/packs` | All model/sound/upscale packs with grade and install state |
| POST / DELETE | `/api/packs/{id}/install` | Install or remove a pack (progress over WebSocket) |
| POST | `/api/jobs` | Start a generation `{pack, task, prompt, preset, aspect, length, sound, references, seed?}` |
| GET | `/api/jobs`, `/api/jobs/{id}` | Queue and history |
| POST | `/api/jobs/{id}/cancel` | Cancel or interrupt |
| POST | `/api/assets/{id}/sound` | Add or redo sound `{prompt, negative, variants}` |
| POST | `/api/assets/{id}/upscale` | Upscale |
| GET / PATCH / DELETE | `/api/assets`, `/api/assets/{id}` | Search, edit (title, tags, favourite), move to trash |
| POST / GET | `/api/references` | Upload or list references |
| GET | `/media/...` | Serve files with HTTP range support (smooth seeking) |
| WS | `/api/events` | Job progress, preview frames, GPU samples, download progress, alerts |

---

## 12. Build phases

Each phase ends with something you can run and see. The durations are rough, for part-time work.

### Phase 0: Environment and engine spike (1–2 days)
1. Update the NVIDIA Studio driver (580+). Install Python 3.12+ (python.org, not the Store alias), Node.js LTS, Git and ffmpeg.
2. Download ComfyUI portable (NVIDIA build). Check that it reports the RTX 5060 and a CUDA 12.8+/13 PyTorch.
3. Install the ComfyUI-GGUF and ComfyUI-MMAudio custom nodes. Re-check the PyTorch build after each install.
4. Run the official **Wan 2.2 5B** template at 1280×704 in ComfyUI's own UI. Note the time, peak VRAM and peak RAM.
5. Export the API JSON. Write a 50-line Python script that queues it, streams progress and downloads the result.
6. Run MMAudio on that clip and merge it with ffmpeg.

**Exit:** a 720p clip with sound, made by a script. Real timings are recorded for this laptop.

### Phase 1: Backend core (3–5 days)
- FastAPI skeleton, settings and SQLite models
- ComfyUI process manager (launch with `--lowvram --reserve-vram 1 --listen 127.0.0.1`, health check, auto-restart)
- ComfyUI client, workflow templating and `/object_info` validation
- Job queue and state machine; library storage (copy output, thumbnail, hover preview, `meta.json`)
- GPU monitor and the WebSocket event hub

**Exit:** `POST /api/jobs` produces a library entry, and progress and GPU samples stream over the WebSocket.

### Phase 2: Frontend core (4–6 days)
- Vite + React + Tailwind + shadcn setup, theme tokens, app shell with sidebar and command palette
- Create page with presets, render panel with live progress and mini gauges, basic Library grid with the detail drawer

**Exit:** the full prompt → watch → play loop works in the browser.

### Phase 3: Sound pipeline (2–3 days)
- ffprobe detection, Auto/Off/Always modes, the MMAudio workflow with `/free` between stages, and the ffmpeg merge
- Versions, sound variants with waveforms, and an "Add sound" button on any video

**Exit:** silent clips come out with sound automatically, and the original is kept.

### Phase 4: Library and references (3–4 days)
- Search (FTS5), filters, tags, projects, favourites and trash
- Reference board, reference roles in image-to-video, "last frame as start image"
- Remix, compare view, export and project zip

**Exit:** you can find any past video by its words, see exactly how it was made, and reuse it.

### Phase 5: Compatibility engine, setup wizard and model manager (3–4 days)
- Hardware probe and pack grading, plus learned estimates from past jobs
- Pack installer: huggingface_hub downloads with resume, sha256 checks and progress
- First-run wizard

**Exit:** on a clean machine, the wizard gets from zero to a first render.

### Phase 6: More packs, after the RAM upgrade (2–4 days)
- Wan 2.2 14B + Lightx2v (480p)
- LTX-2.3 with built-in sound
- SeedVR2 upscale to 720p
- HunyuanVideo-Foley as an alternative sound engine
- Benchmark each pack and save the presets that work

### Phase 7: Desktop app (2–3 days, optional)
- Tauri 2 wrapper with the backend as a PyInstaller sidecar
- Start and stop ComfyUI with the app, tray icon, Windows installer

### Phase 8: Hardening (ongoing)
- Tests (below), crash and OOM recovery drills, long-run memory-leak checks, and an accessibility pass

**Total:** roughly 4–6 weeks of part-time work for phases 0–6.

---

## 13. Testing

| Level | What | How |
|---|---|---|
| Unit | Workflow templating, pack grading, frame-rule maths, ffprobe parsing, library paths | pytest |
| Integration | Job state machine against a **fake ComfyUI server** that replays real `/ws` message sequences (success, error, interrupt, crash) | pytest + a fake aiohttp server |
| Real engine | One tiny "smoke" render per installed pack (short clip, Draft) plus a sound pass | Manual or scripted, before each release |
| UI | Components and state | Vitest + Testing Library |
| End-to-end | Wizard → create → render → library → add sound → export | Playwright against the fake engine |
| Performance | Time, peak VRAM, peak RAM per preset, saved to a benchmarks file | Run after every engine, driver or node update |

---

## 14. Risks and how the plan handles them

| Risk | Mitigation |
|---|---|
| Out of memory on 8 GB VRAM / 16 GB RAM | Locked presets, pre-flight check, `/free` between stages, `--reserve-vram`, one-click retry at lower settings, a system-managed pagefile on the SSD, the RAM upgrade |
| ComfyUI or custom-node updates break workflows | Pin versions, validate with `/object_info` at startup, keep a known-good engine snapshot, never auto-update |
| A custom-node install swaps PyTorch for a CPU or old-CUDA build | Install nodes one at a time and re-check `torch.version.cuda` and that the GPU is detected after each |
| Laptop overheating / throttling | Live temperature and throttle display, plugged-in check, suggest the laptop's performance mode, optional cool-down pause between queued jobs |
| Community 8 GB figures turn out wrong | Each pack only becomes "Ready" after a smoke test passes on this laptop. Unproven packs stay "Experimental" |
| Model licences | Each pack stores and shows its licence. Wan 2.2 is Apache 2.0. **Check the LTX-2.3, MMAudio and HunyuanVideo-Foley licences before any commercial use** (not checked yet) |
| Security | Both servers bind to 127.0.0.1 only. Only pinned Hugging Face repos with sha256 checks. Custom nodes and imported workflows can run code, so only install trusted ones |
| Losing the library | Files are kept apart from the app, `meta.json` sidecars, trash instead of delete, project zip export |

---

## 15. Later ideas (not version 1)
- Prompt helper: a small local LLM rewrites short ideas into detailed video prompts.
- Storyboard mode: several shots in sequence, each starting from the previous shot's last frame, then joined with a sound bed.
- Voice-over: text-to-speech plus lip-sync for talking characters.
- Music bed generation for longer edits.
- Optional cloud-GPU pack for "Best" renders that won't fit on the laptop.

---

## 16. Sources
- ComfyUI server routes: https://docs.comfy.org/development/comfyui-server/comms_routes
- ComfyUI WebSocket messages: https://docs.comfy.org/development/comfyui-server/comms_messages
- ComfyUI Wan 2.2 tutorial (5B fits 8 GB): https://docs.comfy.org/tutorials/video/wan/wan2_2
- ComfyUI SeedVR2: https://docs.comfy.org/tutorials/utility/seedvr2.md
- ComfyUI on RTX 50 / Blackwell: https://github.com/Comfy-Org/ComfyUI/discussions/6643 · https://comfyui-wiki.com/install/install-comfyui/install-comfyui-on-windows · https://lilting.ch/en/articles/comfyui-blackwell-gpu-compatibility
- Wan 2.2 5B GGUF: https://huggingface.co/QuantStack/Wan2.2-TI2V-5B-GGUF
- Wan 2.2 14B on RTX 4060 8 GB: https://lilting.ch/en/articles/wan22-comfyui-rtx4060-i2v
- LTX-2.3 GGUF / 8 GB guide: https://huggingface.co/unsloth/LTX-2.3-GGUF · https://aistudynow.com/how-to-run-ltx-2-3-on-an-8gb-gpu-without-oom-errors/
- LTX ComfyUI nodes: https://docs.ltx.video/open-source-model/integration-tools/ltx-comfy-ui-nodes
- MMAudio ComfyUI nodes: https://github.com/kijai/ComfyUI-MMAudio
- HunyuanVideo-Foley: https://github.com/Tencent-Hunyuan/HunyuanVideo-Foley
- NVIDIA NVML Python bindings: https://pypi.org/project/nvidia-ml-py/
- Tauri sidecar with a Python backend: https://evilmartians.com/chronicles/making-desktop-apps-with-revved-up-potential-rust-tauri-sidecar
- Tauri vs Electron 2026: https://tech-insider.org/tauri-vs-electron-2026/
- SwarmUI vs ComfyUI (reference for frontend ideas): https://offlinecreator.com/compare/swarmui-vs-comfyui
