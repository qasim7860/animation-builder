"""Job queue: one GPU job at a time, with stages, progress, sound and saving.

Lifecycle (PLAN.md section 4):
  load -> sample -> decode -> [sound: free, MMAudio, merge] -> save -> done
"""
from __future__ import annotations

import asyncio
import random
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config, media, packs
from .comfy import ComfyError
from .db import Database
from .engine import Cancelled
from .events import hub
from .gpu import gpu

STAGES = ["load", "sample", "decode", "sound", "save"]
# Share of the progress bar per stage, from a real Quick sketch with sound on the RTX 5060
# Laptop (8 GB): load 30 s, sample 280 s, decode 133 s, sound ~160 s, save a few seconds.
WEIGHTS = {"load": 5, "sample": 50, "decode": 20, "sound": 20, "save": 5}
DECODE_SECONDS_PER_FRAME = 1.6   # VAE decode scales with frames, not steps (74-85 s for 49 frames)
FAST_DECODE_SECONDS_PER_FRAME = 0.2   # tiny lighttaew2_2_v2 decoder: 3-12 s for 49 frames
SOUND_SECONDS = 130       # MMAudio: free VRAM, load models, 25 steps, merge (113-145 s measured on CUDA 13)


def make_title(prompt: str) -> str:
    words = re.sub(r"[^\w\s'-]", " ", prompt).split()
    while words and words[0].lower() in {"a", "an", "the"}:
        words = words[1:]
    words = words[:5]
    # Don't end on a dangling small word ("Paper boat drifting down a").
    while len(words) > 2 and words[-1].lower() in {"a", "an", "the", "of", "in", "on", "at", "to", "and", "with", "down", "up", "into", "over", "through"}:
        words = words[:-1]
    title = " ".join(words) or "Untitled video"
    return title[0].upper() + title[1:]


class JobManager:
    def __init__(self, db: Database, engine: Any) -> None:
        self.db = db
        self.engine = engine
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.jobs: dict[str, dict] = {}
        self.current: str | None = None
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    # -- public --------------------------------------------------------------
    def list(self) -> list[dict]:
        return [self._public(j) for j in self.jobs.values()]

    async def submit_video(self, req: dict) -> dict:
        pack = packs.PACKS.get(req.get("pack_id") or "") or packs.default_video_pack()
        look_id = req.get("look") if req.get("look") in pack["looks"] else "great"
        look = pack["looks"][look_id]
        if config.ENGINE_MODE != "fake" and packs.look_missing(pack, look_id):
            raise ValueError(f"The {look['label']} look needs a model file that isn't downloaded yet.")
        shape = req.get("shape") if req.get("shape") in pack["shapes"] else "wide"
        width, height = pack["shapes"][shape]
        prompt = (req.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("Describe the video first.")
        ref = self.db.get_reference(req["reference_id"]) if req.get("reference_id") else None
        if req.get("reference_id") and not ref:
            raise ValueError("That picture is no longer in your references.")
        self._preflight()
        seed = req.get("seed") if isinstance(req.get("seed"), int) else random.randint(0, 2**31 - 1)
        asset = self.db.create_asset(
            title=make_title(prompt), prompt=prompt,
            negative=req.get("negative") or pack["defaults"]["negative"],
            pack_id=pack["id"], look=look_id, shape=shape,
            width=width, height=height, frames=look["frames"], fps=pack["fps"],
            seed=seed, steps=int(req.get("steps") or look["steps"]),
            cfg=float(req.get("cfg") or look.get("cfg") or pack["defaults"]["cfg"]),
            sound_mode="auto" if req.get("sound", True) else "off",
            sound_prompt=(req.get("sound_prompt") or "").strip() or None,
            reference_id=ref["id"] if ref else None,
        )
        job = {
            "id": asset["id"], "kind": "video", "asset_id": asset["id"], "title": asset["title"],
            "look": look["label"], "shape": shape, "sound": asset["sound_mode"] == "auto" and not pack.get("has_audio"),
            "status": "queued", "stage": "queued", "step": 0, "steps": asset["steps"], "frames": asset["frames"],
            "decode_per_frame": FAST_DECODE_SECONDS_PER_FRAME if look.get("overrides", {}).get("decoder")
                                else DECODE_SECONDS_PER_FRAME,
            "pct": 0, "eta": None, "error": None, "queued_at": time.time(),
            "est_minutes": look["est_minutes"], "thumb": None,
        }
        self.jobs[job["id"]] = job
        await self.queue.put(job["id"])
        await self._emit(job)
        return job

    async def submit_sound(self, asset_id: str, prompt: str | None) -> dict:
        asset = self.db.get_asset(asset_id)
        if not asset or not asset["versions"]:
            raise ValueError("That video doesn't exist.")
        original = next((v for v in asset["versions"] if v["label"] == "original"), asset["versions"][0])
        job = {
            "id": f"{asset_id}-s{int(time.time())}", "kind": "sound", "asset_id": asset_id,
            "title": asset["title"], "look": "Sound only", "shape": asset["shape"], "sound": True,
            "sound_prompt": (prompt or "").strip() or asset.get("sound_prompt") or asset["prompt"],
            "source": original["path"], "status": "queued", "stage": "queued", "step": 0, "steps": 0,
            "pct": 0, "eta": None, "error": None, "queued_at": time.time(), "est_minutes": 1, "thumb": None,
        }
        self.jobs[job["id"]] = job
        await self.queue.put(job["id"])
        await self._emit(job)
        return job

    async def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if not job or job["status"] not in ("queued", "running"):
            return False
        if job["status"] == "queued":
            job["status"] = "cancelled"
            if job["kind"] == "video":
                self.db.update_asset(job["asset_id"], status="cancelled")
            await self._emit(job)
            return True
        job["cancel_requested"] = True
        await self.engine.cancel()
        return True

    # -- worker --------------------------------------------------------------
    async def _worker(self) -> None:
        while True:
            job_id = await self.queue.get()
            job = self.jobs.get(job_id)
            if not job or job["status"] == "cancelled":
                continue
            self.current = job_id
            try:
                if job["kind"] == "video":
                    await self._run_video(job)
                else:
                    await self._run_sound(job)
            except Exception as exc:  # last-resort safety net
                await self._fail(job, f"Something went wrong: {exc}")
            finally:
                self.current = None
                gpu.stage = None
                self._prune()

    async def _progress(self, job: dict, stage: str, step: int, steps: int) -> None:
        if stage == "sample":
            if steps:
                job["steps"] = steps
            if step and step != job.get("step"):
                job.setdefault("step_times", []).append(time.time())
            job["step"] = step
        if stage == "sound" and steps:
            job["sound_step"], job["sound_steps"] = step, steps
        job["stage"] = stage
        gpu.stage = stage
        self._update_pct(job)
        await self._emit(job)

    def _update_pct(self, job: dict) -> None:
        stages = [s for s in STAGES if s != "sound" or job["sound"]]
        if job["kind"] == "sound":
            stages = ["sound", "save"]
        total = sum(WEIGHTS[s] for s in stages)
        cur = job["stage"]
        done = 0.0
        for s in stages:
            if s == cur:
                frac = 0.0
                if s == "sample" and job.get("steps"):
                    frac = job["step"] / job["steps"]
                elif s == "sound" and job.get("sound_steps"):
                    frac = job.get("sound_step", 0) / job["sound_steps"]
                done += WEIGHTS[s] * frac
                break
            done += WEIGHTS[s]
        job["pct"] = min(99, round(100 * done / total)) if cur != "done" else 100
        # ETA from measured seconds per step
        times = job.get("step_times", [])
        if cur == "sample" and len(times) >= 2:
            per_step = (times[-1] - times[0]) / (len(times) - 1)
            remaining = (per_step * (job["steps"] - job["step"])
                         + job.get("decode_per_frame", DECODE_SECONDS_PER_FRAME) * job.get("frames", 49) + 10
                         + (SOUND_SECONDS if job["sound"] else 0))
            job["eta"] = round(remaining)
            job["sec_per_step"] = round(per_step, 1)

    def _preflight(self) -> None:
        config.ensure_dirs()
        free_gb = shutil.disk_usage(config.LIBRARY_DIR).free / 1024**3
        if free_gb < config.MIN_FREE_DISK_GB:
            raise ValueError(f"Only {free_gb:.1f} GB of disk space left. Free up some space first.")

    def _asset_dir(self, asset_id: str) -> Path:
        d = datetime.now()
        return config.VIDEOS_DIR / f"{d:%Y}" / f"{d:%m}" / asset_id

    async def _run_video(self, job: dict) -> None:
        asset = self.db.get_asset(job["asset_id"])
        pack = packs.PACKS[asset["pack_id"]]
        job.update(status="running", stage="load", started_at=time.time())
        self.db.update_asset(asset["id"], status="running")
        gpu.begin_tracking()
        await self._emit(job)
        values = {
            "prompt": asset["prompt"], "negative": asset["negative"], "width": asset["width"],
            "height": asset["height"], "frames": asset["frames"], "seed": asset["seed"],
            "steps": asset["steps"], "cfg": asset["cfg"], "fps": asset["fps"],
        }
        # A look can swap in its own model and sampler settings (e.g. the 4-step Turbo model).
        values.update(pack["looks"].get(asset["look"], {}).get("overrides", {}))
        start_image = None
        if asset["reference_id"]:
            ref = self.db.get_reference(asset["reference_id"])
            start_image = config.LIBRARY_DIR / ref["path"] if ref else None
        try:
            out = await self.engine.generate(pack, values, start_image,
                                             lambda st, s, n: self._progress(job, st, s, n))
            folder = self._asset_dir(asset["id"])
            folder.mkdir(parents=True, exist_ok=True)
            original = folder / "original.mp4"
            shutil.copy2(out, original)
            info = await media.probe(original)
            thumb = await media.thumbnail(original, folder / "thumb.jpg", at=min(0.5, info["duration"] / 2))
            job["thumb"] = self._rel(thumb)
            has_audio = info["has_audio"]
            self.db.add_version(asset["id"], "original", self._rel(original), self._rel(thumb),
                                has_audio, info["duration"])
            if job["sound"] and not has_audio:
                await self._add_sound(job, asset, original, info["duration"], thumb)
            await self._progress(job, "save", 0, 0)
            peaks = gpu.end_tracking()
            self.db.update_asset(
                asset["id"], status="done", finished_at=datetime.now().isoformat(timespec="seconds"),
                render_seconds=round(time.time() - job["started_at"], 1),
                peak_vram=peaks["vram"], peak_ram=peaks["ram"], max_temp=peaks["temp"],
            )
            job.update(status="done", stage="done", pct=100, eta=0,
                       render_seconds=round(time.time() - job["started_at"], 1))
            await self._emit(job)
            await hub.broadcast("asset", self.public_asset(self.db.get_asset(asset["id"])))
        except Cancelled:
            gpu.end_tracking()
            self.db.update_asset(asset["id"], status="cancelled")
            job.update(status="cancelled", stage="cancelled")
            await self._emit(job)
        except (ComfyError, media.MediaError, ValueError, OSError) as exc:
            peaks = gpu.end_tracking()
            self.db.update_asset(asset["id"], status="failed", error=str(exc),
                                 peak_vram=peaks["vram"], peak_ram=peaks["ram"], max_temp=peaks["temp"])
            await self._fail(job, str(exc))

    async def _add_sound(self, job: dict, asset: dict, video: Path, duration: float, thumb: Path) -> None:
        await self._progress(job, "sound", 0, 0)
        prompt = job.get("sound_prompt") or asset.get("sound_prompt") or asset["prompt"]
        pack = packs.sound_pack()
        audio = await self.engine.add_sound(video, duration, prompt, pack["defaults"]["negative"],
                                            asset["seed"], lambda st, s, n: self._progress(job, st, s, n))
        out = video.parent / f"with_sound_{int(time.time())}.mp4"
        await media.merge_sound(video, audio, out)
        info = await media.probe(out)
        self.db.add_version(asset["id"], "with_sound", self._rel(out), self._rel(thumb), True, info["duration"])

    async def _run_sound(self, job: dict) -> None:
        asset = self.db.get_asset(job["asset_id"])
        job.update(status="running", stage="sound", started_at=time.time())
        await self._emit(job)
        source = config.LIBRARY_DIR / job["source"]
        thumb = source.parent / "thumb.jpg"
        try:
            info = await media.probe(source)
            await self._add_sound(job, asset, source, info["duration"], thumb)
            await self._progress(job, "save", 0, 0)
            job.update(status="done", stage="done", pct=100, eta=0)
            await self._emit(job)
            await hub.broadcast("asset", self.public_asset(self.db.get_asset(asset["id"])))
        except Cancelled:
            job.update(status="cancelled", stage="cancelled")
            await self._emit(job)
        except (ComfyError, media.MediaError, ValueError, OSError) as exc:
            await self._fail(job, str(exc))

    async def _fail(self, job: dict, message: str) -> None:
        job.update(status="failed", stage="failed", error=message)
        await self._emit(job)

    def _prune(self) -> None:
        finished = [j for j in self.jobs.values() if j["status"] in ("done", "failed", "cancelled")]
        for j in finished[:-20]:
            self.jobs.pop(j["id"], None)

    @staticmethod
    def _rel(path: Path) -> str:
        return path.resolve().relative_to(config.LIBRARY_DIR.resolve()).as_posix()

    async def _emit(self, job: dict) -> None:
        await hub.broadcast("job", self._public(job))

    @staticmethod
    def _public(job: dict) -> dict:
        return {k: v for k, v in job.items() if k not in ("step_times", "source")}

    @staticmethod
    def public_asset(asset: dict | None) -> dict | None:
        if not asset:
            return None
        versions = []
        for v in asset.get("versions", []):
            versions.append({**v, "url": f"/media/{v['path']}", "thumb_url": f"/media/{v['thumb']}" if v.get("thumb") else None})
        main = next((v for v in versions if v["is_main"]), versions[-1] if versions else None)
        return {
            **{k: v for k, v in asset.items() if k != "versions"},
            "versions": versions,
            "main": main,
            "has_audio": any(v["has_audio"] for v in versions),
            "duration": main["duration"] if main else None,
        }
