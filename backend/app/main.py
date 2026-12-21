"""Animation Builder backend: FastAPI app serving the API, media and the UI."""
from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, packs
from .db import Database, now
from .engine import make_engine
from .events import hub
from .gpu import gpu
from .jobs import JobManager

config.ensure_dirs()
db = Database(config.DB_PATH)
engine = make_engine()
jobs = JobManager(db, engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    gpu.start()
    jobs.start()
    if config.ENGINE_MODE == "comfy" and os.environ.get("AB_AUTOSTART_ENGINE", "1") == "1" \
            and engine.process.installed():
        asyncio.create_task(_warm_engine())
    yield
    await jobs.stop()
    await gpu.stop()
    if config.ENGINE_MODE == "comfy":
        await engine.process.stop()


async def _warm_engine() -> None:
    try:
        await engine.ensure_ready()
        await hub.broadcast("engine", await engine.status())
    except Exception as exc:
        await hub.broadcast("engine", {"mode": "comfy", "running": False, "error": str(exc)})


app = FastAPI(title="Animation Builder", lifespan=lifespan)


# -- system -------------------------------------------------------------------
@app.get("/api/system")
async def system() -> dict:
    hw = gpu.info()
    major = 0
    try:
        major = int(hw["driver"].split(".")[0]) if hw["driver"] else 0
    except ValueError:
        pass
    free_gb = shutil.disk_usage(config.LIBRARY_DIR).free / 1024**3
    return {
        "gpu": hw,
        "latest": gpu.latest(),
        "driver_ok": major >= config.REQUIRED_DRIVER_MAJOR if major else True,
        "required_driver": config.REQUIRED_DRIVER_MAJOR,
        "in_docker": config.IN_DOCKER,
        "engine": await engine.status(),
        "disk_free_gb": round(free_gb, 1),
        "library_dir": str(config.LIBRARY_DIR),
        "counts": db.counts(),
    }


@app.get("/api/gpu/history")
async def gpu_history() -> list[dict]:
    return list(gpu.history)


@app.get("/api/packs")
async def list_packs() -> list[dict]:
    return packs.describe(gpu.info(), config.ENGINE_MODE)


@app.post("/api/engine/start")
async def engine_start() -> dict:
    try:
        await engine.ensure_ready()
    except Exception as exc:
        raise HTTPException(503, str(exc))
    return await engine.status()


@app.post("/api/engine/free")
async def engine_free() -> dict:
    await engine.free()
    return {"ok": True}


# -- jobs ---------------------------------------------------------------------
class VideoRequest(BaseModel):
    prompt: str
    look: str = "great"
    shape: str = "wide"
    sound: bool = True
    sound_prompt: str | None = None
    negative: str | None = None
    seed: int | None = None
    steps: int | None = None
    cfg: float | None = None
    reference_id: str | None = None
    pack_id: str | None = None


class SoundRequest(BaseModel):
    prompt: str | None = None


@app.get("/api/jobs")
async def list_jobs() -> list[dict]:
    return jobs.list()


@app.post("/api/jobs")
async def create_job(req: VideoRequest) -> dict:
    try:
        return await jobs.submit_video(req.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str) -> dict:
    if not await jobs.cancel(job_id):
        raise HTTPException(404, "That job isn't running or queued.")
    return {"ok": True}


# -- library ------------------------------------------------------------------
class AssetPatch(BaseModel):
    favorite: bool | None = None
    title: str | None = None


@app.get("/api/assets")
async def list_assets(q: str = "", filter: str = "all", limit: int = 200) -> dict:
    items = [jobs.public_asset(a) for a in db.list_assets(q, filter, limit)]
    return {"items": items, "counts": db.counts()}


@app.get("/api/assets/failed")
async def failed_assets(limit: int = 20) -> list[dict]:
    return [jobs.public_asset(a) for a in db.list_assets(limit=limit, statuses=("failed",))]


@app.get("/api/assets/{asset_id}")
async def get_asset(asset_id: str) -> dict:
    asset = db.get_asset(asset_id)
    if not asset:
        raise HTTPException(404, "Video not found.")
    return jobs.public_asset(asset)  # type: ignore[return-value]


@app.patch("/api/assets/{asset_id}")
async def patch_asset(asset_id: str, patch: AssetPatch) -> dict:
    fields = {}
    if patch.favorite is not None:
        fields["favorite"] = int(patch.favorite)
    if patch.title:
        fields["title"] = patch.title.strip()[:120]
    asset = db.update_asset(asset_id, **fields)
    if not asset:
        raise HTTPException(404, "Video not found.")
    return jobs.public_asset(asset)  # type: ignore[return-value]


@app.delete("/api/assets/{asset_id}")
async def trash_asset(asset_id: str) -> dict:
    """Move to trash (kept on disk, hidden from the library)."""
    asset = db.update_asset(asset_id, deleted_at=now())
    if not asset:
        raise HTTPException(404, "Video not found.")
    return {"ok": True}


@app.post("/api/assets/{asset_id}/sound")
async def add_sound(asset_id: str, req: SoundRequest) -> dict:
    try:
        return await jobs.submit_sound(asset_id, req.prompt)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/assets/{asset_id}/last-frame")
async def last_frame_reference(asset_id: str) -> dict:
    """Save the video's last frame as a reference, to continue the shot."""
    from . import media

    asset = db.get_asset(asset_id)
    if not asset or not asset["versions"]:
        raise HTTPException(404, "Video not found.")
    video = config.LIBRARY_DIR / asset["versions"][0]["path"]
    tmp = config.REFERENCES_DIR / f"_last_{asset_id}.png"
    await media.last_frame(video, tmp)
    return _store_reference(tmp.read_bytes(), f"{asset['title']} (last frame).png", move_from=tmp)


# -- references -----------------------------------------------------------------
ALLOWED_IMAGES = {".png", ".jpg", ".jpeg", ".webp"}


def _store_reference(data: bytes, name: str, move_from: Path | None = None) -> dict:
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_IMAGES:
        raise HTTPException(400, "Use a PNG, JPG or WebP picture.")
    sha = hashlib.sha256(data).hexdigest()
    dest = config.REFERENCES_DIR / f"{sha}{'.jpg' if ext == '.jpeg' else ext}"
    if not dest.exists():
        dest.write_bytes(data)
    if move_from and move_from.exists():
        move_from.unlink()
    ref = db.add_reference(sha, dest.relative_to(config.LIBRARY_DIR).as_posix(), name, "image")
    return {**ref, "url": f"/media/{ref['path']}"}


@app.post("/api/references")
async def upload_reference(file: UploadFile) -> dict:
    data = await file.read()
    if len(data) > 30 * 1024 * 1024:
        raise HTTPException(400, "That picture is over 30 MB.")
    return _store_reference(data, file.filename or "picture.png")


@app.get("/api/references")
async def list_references() -> list[dict]:
    return [{**r, "url": f"/media/{r['path']}"} for r in db.list_references()]


# -- events -------------------------------------------------------------------
@app.websocket("/api/events")
async def events(ws: WebSocket) -> None:
    await hub.connect(ws)
    try:
        await ws.send_json({"type": "hello", "data": {"jobs": jobs.list(), "gpu": gpu.latest()}})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(ws)


# -- static: media + UI ---------------------------------------------------------
app.mount("/media/videos", StaticFiles(directory=config.VIDEOS_DIR), name="videos")
app.mount("/media/references", StaticFiles(directory=config.REFERENCES_DIR), name="references")

if (config.FRONTEND_DIST / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="ui-assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        file = config.FRONTEND_DIST / path
        if path and file.is_file() and config.FRONTEND_DIST in file.resolve().parents:
            return FileResponse(file)
        return FileResponse(config.FRONTEND_DIST / "index.html")
else:
    @app.get("/", include_in_schema=False)
    async def no_ui():
        return JSONResponse({"message": "UI not built yet. Run: cd frontend; npm install; npm run build"})
