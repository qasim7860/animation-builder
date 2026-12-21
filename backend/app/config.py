"""Paths and settings for the Animation Builder backend.

Everything can be overridden with environment variables so tests can run
against a temporary library and the fake engine.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
PACKS_DIR = BACKEND_DIR / "model_packs"
WORKFLOWS_DIR = BACKEND_DIR / "workflows"
FRONTEND_DIST = ROOT / "frontend" / "dist"

# Engine (ComfyUI portable)
ENGINE_DIR = Path(os.environ.get("AB_ENGINE_DIR", ROOT / "engine"))
COMFY_DIR = ENGINE_DIR / "ComfyUI_windows_portable"
COMFY_PYTHON = COMFY_DIR / "python_embeded" / "python.exe"
COMFY_MAIN = COMFY_DIR / "ComfyUI" / "main.py"
# Root that holds ComfyUI's models/ folder (used to check that model files exist).
COMFY_ROOT = Path(os.environ.get("AB_COMFY_ROOT", COMFY_DIR / "ComfyUI"))
COMFY_OUTPUT = Path(os.environ.get("AB_COMFY_OUTPUT", COMFY_DIR / "ComfyUI" / "output"))
# "1" when ComfyUI runs elsewhere (its own Docker container): the app waits for it instead of starting it.
ENGINE_EXTERNAL = os.environ.get("AB_ENGINE_EXTERNAL", "0") == "1"
COMFY_HOST = os.environ.get("AB_COMFY_HOST", "127.0.0.1")
COMFY_PORT = int(os.environ.get("AB_COMFY_PORT", "8188"))
COMFY_LOG = ENGINE_DIR / "comfyui.log"
# Flags that make 8 GB of VRAM workable (see PLAN.md section 4).
COMFY_ARGS = os.environ.get(
    "AB_COMFY_ARGS", "--lowvram --reserve-vram 1 --preview-method none"
).split()

# "comfy" runs the real engine, "fake" simulates renders with ffmpeg (tests, UI work).
ENGINE_MODE = os.environ.get("AB_ENGINE", "comfy")

# Library lives outside the code so reinstalling never touches it.
LIBRARY_DIR = Path(
    os.environ.get("AB_LIBRARY_DIR", Path.home() / "AnimationBuilder" / "library")
)
VIDEOS_DIR = LIBRARY_DIR / "videos"
REFERENCES_DIR = LIBRARY_DIR / "references"
TRASH_DIR = LIBRARY_DIR / "trash"
DB_PATH = LIBRARY_DIR / "db.sqlite"

HOST = os.environ.get("AB_HOST", "127.0.0.1")
PORT = int(os.environ.get("AB_PORT", "8787"))

MIN_FREE_DISK_GB = 5.0
# Both the Docker engine and the Windows portable engine use CUDA 13 PyTorch: driver 580+.
# (An engine built with TORCH_VARIANT=cu128 runs on 570+; set AB_REQUIRED_DRIVER=570 then.)
REQUIRED_DRIVER_MAJOR = int(os.environ.get("AB_REQUIRED_DRIVER", "580"))
IN_DOCKER = Path("/.dockerenv").exists()


def find_tool(name: str) -> str:
    """Locate ffmpeg/ffprobe on PATH or in the usual winget location."""
    found = shutil.which(name)
    if found:
        return found
    links = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"
    if links.exists():
        return str(links)
    packages = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if packages.exists():
        for exe in packages.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"):
            return str(exe)
    return name


FFMPEG = find_tool("ffmpeg")
FFPROBE = find_tool("ffprobe")


def ensure_dirs() -> None:
    for d in (LIBRARY_DIR, VIDEOS_DIR, REFERENCES_DIR, TRASH_DIR):
        d.mkdir(parents=True, exist_ok=True)
