"""Engines that actually make videos and sound.

ComfyEngine drives the real ComfyUI install; FakeEngine simulates the same
stages with ffmpeg test clips so the app can be built and tested without a GPU.
"""
from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Awaitable, Callable

from . import config, media, packs
from .comfy import ComfyClient, ComfyError, ComfyInterrupted, ComfyProcess, output_files

# progress(stage, step, steps)
ProgressFn = Callable[[str, int, int], Awaitable[None]]

VIDEO_EXT = {".mp4", ".webm", ".mov", ".mkv"}
AUDIO_EXT = {".flac", ".wav", ".mp3", ".ogg", ".opus"}


class Cancelled(RuntimeError):
    pass


class ComfyEngine:
    mode = "comfy"

    def __init__(self) -> None:
        self.client = ComfyClient()
        self.process = ComfyProcess(self.client)

    async def status(self) -> dict:
        return {"mode": self.mode, "installed": self.process.installed(), "running": await self.client.alive()}

    async def ensure_ready(self) -> None:
        await self.process.start()

    async def _run(self, graph: dict, sampler: str, stage: str, steps: int, progress: ProgressFn) -> list[Path]:
        seen = {"sampler": False}

        async def on_event(kind: str, data: dict) -> None:
            node = str(data.get("node"))
            if kind == "node":
                if node == sampler:
                    seen["sampler"] = True
                    await progress(stage, 0, steps)
                elif seen["sampler"]:
                    await progress("decode" if stage == "sample" else stage, 0, 0)
                elif stage == "sample":
                    await progress("load", 0, 0)
            elif kind == "progress" and node == sampler:
                await progress(stage, int(data.get("value", 0)), int(data.get("max", steps)))

        try:
            outputs = await self.client.run(graph, on_event)
        except ComfyInterrupted as exc:
            raise Cancelled() from exc
        return output_files(outputs)

    async def generate(self, pack: dict, values: dict, start_image: Path | None, progress: ProgressFn) -> Path:
        await progress("load", 0, 0)
        await self.ensure_ready()
        name = await self.client.upload(start_image) if start_image else None
        graph = packs.build_workflow(pack, values, name)
        files = await self._run(graph, pack["sampler_node"], "sample", values["steps"], progress)
        videos = [f for f in files if f.suffix.lower() in VIDEO_EXT]
        if not videos:
            raise ComfyError("The engine finished but didn't save a video.")
        return videos[0]

    async def add_sound(self, video: Path, duration: float, prompt: str, negative: str,
                        seed: int, progress: ProgressFn) -> Path:
        pack = packs.sound_pack()
        await progress("sound", 0, pack["defaults"]["steps"])
        await self.ensure_ready()
        await self.client.free()  # unload the video model so the sound model gets the GPU
        name = await self.client.upload(video)
        graph = packs.build_workflow(pack, {
            "video": name, "duration": round(max(duration, 1.0), 2), "prompt": prompt,
            "negative": negative, "seed": seed,
            "steps": pack["defaults"]["steps"], "cfg": pack["defaults"]["cfg"],
        })
        files = await self._run(graph, pack["sampler_node"], "sound", pack["defaults"]["steps"], progress)
        audio = [f for f in files if f.suffix.lower() in AUDIO_EXT]
        if not audio:
            raise ComfyError("The sound model finished but didn't save any audio.")
        return audio[0]

    async def cancel(self) -> None:
        try:
            await self.client.interrupt()
        except Exception:
            pass

    async def free(self) -> None:
        try:
            await self.client.free()
        except Exception:
            pass


class FakeEngine:
    """Simulated engine for tests and UI work. No GPU needed."""

    mode = "fake"

    def __init__(self, step_delay: float = 0.12) -> None:
        self.step_delay = step_delay
        self._cancel = asyncio.Event()
        self.tmp = config.LIBRARY_DIR / "_tmp"

    async def status(self) -> dict:
        return {"mode": self.mode, "installed": True, "running": True}

    async def ensure_ready(self) -> None:
        return None

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._cancel.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return
        self._cancel.clear()
        raise Cancelled()

    async def generate(self, pack: dict, values: dict, start_image: Path | None, progress: ProgressFn) -> Path:
        self._cancel.clear()
        await progress("load", 0, 0)
        await self._sleep(self.step_delay * 4)
        steps = values["steps"]
        for i in range(1, steps + 1):
            await self._sleep(self.step_delay)
            await progress("sample", i, steps)
        await progress("decode", 0, 0)
        fps = values.get("fps", 24)
        out = self.tmp / f"fake_{random.randint(0, 1_000_000)}.mp4"
        return await media.make_test_clip(out, values["frames"] / fps, values["width"] // 2, values["height"] // 2,
                                          fps, hue=values["seed"] % 360)

    async def add_sound(self, video: Path, duration: float, prompt: str, negative: str,
                        seed: int, progress: ProgressFn) -> Path:
        self._cancel.clear()
        for i in range(1, 11):
            await self._sleep(self.step_delay)
            await progress("sound", i, 10)
        return await media.make_test_sound(self.tmp / f"fake_{seed}.wav", duration)

    async def cancel(self) -> None:
        self._cancel.set()

    async def free(self) -> None:
        return None


def make_engine():
    return FakeEngine() if config.ENGINE_MODE == "fake" else ComfyEngine()
