# Animation Builder

A local video studio for this laptop. You type an idea, it renders a video on your own GPU, adds matching sound if the model made a silent clip, and saves everything to a library. A live "Laptop health" screen shows GPU memory, temperature and load.

The design and reasoning are in [PLAN.md](PLAN.md).

## Screenshots

**Create**: type an idea, pick a look, and render.

![Create page](docs/screenshots/create.png)

**Library**: every video you've made, with or without sound.

![Library page](docs/screenshots/library.png)

**Laptop health**: live GPU memory, load and temperature.

![Laptop health page](docs/screenshots/gpu.png)

## Run it (Docker)

You need Docker Desktop with the WSL2 backend, and an NVIDIA driver 580 or newer (the engine uses PyTorch for CUDA 13, which turns on ComfyUI's optimized CUDA kernels). On a 570–579 driver, build the engine with `docker compose build --build-arg TORCH_VARIANT=cu128 engine` instead; it works, just slower.

```bash
docker compose run --rm models-sync
docker compose up -d --build
```

Then open http://localhost:8787.

`models-sync` copies the model files from the Windows folder into a Docker volume on Docker's own Linux disk. The engine can't load them straight from the Windows folder: ComfyUI's fast loader (comfy-aimdo) fails on Windows bind mounts, and the Linux disk is much faster anyway. Run it again after you add or update model files; it only copies files that changed.

The first start takes a while: the engine image is large (PyTorch + ComfyUI), and the first render loads about 11 GB of model files.

If the engine build fails on a slow or flaky connection (hash mismatches or read timeouts while pip downloads PyTorch), run `.\docker\engine\fetch-wheels.ps1` first. It downloads the 2.5 GB of PyTorch and NVIDIA wheels on Windows with resume and checksum checks, and the build then installs them from disk. See [docker/engine/wheels/README.md](docker/engine/wheels/README.md).

| Container | What it does | Port |
|---|---|---|
| `engine` | ComfyUI v0.45.0 with the GGUF and MMAudio add-ons, on the GPU | 127.0.0.1:8188 |
| `app` | FastAPI backend and the React UI | 127.0.0.1:8787 |

Both ports listen on your laptop only, not your network.

### Where things live

| What | Where |
|---|---|
| Your videos, references and the database | `%USERPROFILE%\AnimationBuilder\library` |
| Model files, original download (about 16 GB) | `engine\ComfyUI_windows_portable\ComfyUI\models` |
| Model files the engine uses | Docker volume `animation-builder_models` (filled by `models-sync`) |
| Engine logs | `docker compose logs -f engine` |

### Give Docker more memory (recommended)

By default WSL2 gets half your RAM, so Docker sees only about 8 GB of your 16 GB. The video models offload part of themselves into RAM, so that is tight. Create `%USERPROFILE%\.wslconfig` with:

```ini
[wsl2]
memory=12GB
swap=16GB
```

Then restart WSL so it takes effect:

```bash
wsl --shutdown
```

## Models in use

| Pack | Files | Notes |
|---|---|---|
| Wan 2.2 TI2V-5B (Q4_K_M GGUF) | unet, umt5 fp8 text encoder, Wan 2.2 VAE | 1280×704 or 704×1280, 24 fps, silent |
| Wan 2.2 TI2V-5B Turbo (Q4_K_M GGUF) | one extra unet file; shares the text encoder and VAE | Used only by the **Fast draft** look: 4 steps, no CFG |
| LightX2V tiny decoder `lighttaew2_2_v2` | one 44 MB file in `models\vae` | Used only by **Fast draft** to decode; ComfyUI loads it natively |
| MMAudio large 44k v2 (fp16) | model, VAE, Synchformer, DFN5B CLIP | Adds sound to silent clips |

The Turbo model is a 4-step distilled Wan 2.2 5B ([quanhaol/Wan2.2-TI2V-5B-Turbo](https://huggingface.co/quanhaol/Wan2.2-TI2V-5B-Turbo), Apache-2.0), as a GGUF from [hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF](https://huggingface.co/hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF). Put `Wan2_2-TI2V-5B-Turbo-Q4_K_M.gguf` (3.44 GB) in `models\unet` and `lighttaew2_2_v2.safetensors` (44 MB, from [lightx2v/Autoencoders](https://huggingface.co/lightx2v/Autoencoders)) in `models\vae`, then run `models-sync`. Without them, the Fast draft card is greyed out and the other looks work as usual. `lighttaew2_2.safetensors` in `models\vae_approx` is optional; ComfyUI uses it for live previews.

The first sound render also downloads NVIDIA's BigVGAN v2 vocoder (about 2 GB, `nvidia/bigvgan_v2_44khz_128band_512x`) into `models/mmaudio/nvidia` inside the models volume. That adds about 8 minutes once; later renders reuse it.

### Measured speed (RTX 5060 Laptop, 8 GB, driver 621)

A Quick sketch (49 frames, 1280×704, 15 steps, same prompt and seed on both engines):

| Stage | CUDA 13 engine (now) | CUDA 12.8 engine (before) |
|---|---|---|
| Loading | 27 s | 30 s |
| Sampling | 10.9 s per step | 18.7 s per step |
| Decoding | 74 s | 133 s |
| Video total | about 4.8 min | about 7.5 min |
| Adding sound | about 1.9 min | about 2.7 min |
| Peak GPU memory / temperature | 6.8 GB / 87 °C | 7.9 GB / 84 °C |

Both engines make the same scene; only small details differ.

**Fast draft** (same prompt and seed, Turbo model, 4 steps, CUDA 13 engine): sampling 5.5 s per step, 22 s in total instead of about 165 s.

Decoding uses LightX2V's tiny `lighttaew2_2_v2` decoder instead of the official Wan 2.2 VAE. On the same latent it took 3 s instead of 43 s. Its output scored 38.9 dB PSNR and 0.985 SSIM against the official decoder, and the frames look the same side by side; 1:1 crops are only marginally softer. The older `lighttaew2_2` scored 36.4 dB and 0.977.

A whole Fast draft video takes about **80 seconds** through the app: model loading and sampling about 61 s, decoding and saving about 18 s. Adding sound takes another 2–2.4 minutes, so for quick drafts it's faster to turn sound off and add it later to the clip you keep. Turbo frames a scene differently from the full model, even with the same seed. Its colours are a little softer and it follows the prompt a little more loosely (the "red" fox came out golden), which is why it's offered as a draft look.

The Looks great and Movie magic times are scaled from these runs, not measured yet.

Pack definitions are in `backend/model_packs/`, and the ComfyUI workflows they fill in are in `backend/workflows/`.

## Development

Run the backend tests inside the app image (they use a fake engine, so no GPU is needed):

```bash
docker compose run --rm --no-deps app python -m pytest -q tests
```

Run the UI with hot reload against a running backend:

```bash
cd frontend
npm install
npm run dev
```

## Project layout

```
backend/      FastAPI app (jobs, GPU monitor, library, ComfyUI client), tests, model packs, workflows
frontend/     React + Vite UI
docker/       Dockerfiles for the engine and the app
engine/       ComfyUI portable + model files (not in git)
PLAN.md       Build plan
```
