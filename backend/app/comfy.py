"""Run ComfyUI headless and talk to its local API (PLAN.md section 6)."""
from __future__ import annotations

import asyncio
import json
import subprocess
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
import websockets

from . import config

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

EventHandler = Callable[[str, dict], Awaitable[None]]


class ComfyError(RuntimeError):
    pass


class ComfyInterrupted(RuntimeError):
    pass


def friendly_error(data: dict) -> str:
    kind = str(data.get("exception_type", ""))
    msg = str(data.get("exception_message", "")).strip()
    if "OutOfMemory" in kind or "out of memory" in msg.lower():
        return "Ran out of video memory. Try Quick sketch or a shorter clip."
    node = data.get("node_type")
    return f"The engine hit an error{f' in {node}' if node else ''}: {msg[:300] or kind}"


class ComfyClient:
    def __init__(self, host: str = config.COMFY_HOST, port: int = config.COMFY_PORT) -> None:
        self.base = f"http://{host}:{port}"
        self.ws_url = f"ws://{host}:{port}/ws"

    async def alive(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2) as c:
                r = await c.get(f"{self.base}/system_stats")
                return r.status_code == 200
        except Exception:
            return False

    async def system_stats(self) -> dict:
        async with httpx.AsyncClient(timeout=10) as c:
            return (await c.get(f"{self.base}/system_stats")).json()

    async def object_info(self) -> dict:
        async with httpx.AsyncClient(timeout=60) as c:
            return (await c.get(f"{self.base}/object_info")).json()

    async def upload(self, path: Path) -> str:
        async with httpx.AsyncClient(timeout=120) as c:
            with path.open("rb") as fh:
                r = await c.post(
                    f"{self.base}/upload/image",
                    files={"image": (path.name, fh, "application/octet-stream")},
                    data={"overwrite": "true", "type": "input"},
                )
        r.raise_for_status()
        data = r.json()
        return f"{data['subfolder']}/{data['name']}" if data.get("subfolder") else data["name"]

    async def free(self) -> None:
        async with httpx.AsyncClient(timeout=30) as c:
            await c.post(f"{self.base}/free", json={"unload_models": True, "free_memory": True})

    async def interrupt(self) -> None:
        async with httpx.AsyncClient(timeout=10) as c:
            await c.post(f"{self.base}/interrupt")

    async def run(self, graph: dict, on_event: EventHandler) -> dict:
        """Queue a workflow, stream its progress, and return its outputs."""
        client_id = uuid.uuid4().hex
        try:
            ws = await websockets.connect(f"{self.ws_url}?clientId={client_id}", max_size=None)
        except Exception as exc:
            raise ComfyError("Can't reach the video engine.") from exc
        try:
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.post(f"{self.base}/prompt", json={"prompt": graph, "client_id": client_id})
            if r.status_code != 200:
                raise ComfyError(_describe_prompt_error(r))
            prompt_id = r.json()["prompt_id"]
            while True:
                try:
                    raw = await ws.recv()
                except websockets.ConnectionClosed as exc:
                    raise ComfyError("The video engine stopped unexpectedly (it may have run out of memory).") from exc
                if isinstance(raw, bytes):
                    continue  # preview frames
                msg = json.loads(raw)
                kind, data = msg.get("type"), msg.get("data", {})
                if data.get("prompt_id") not in (None, prompt_id):
                    continue
                if kind == "progress":
                    await on_event("progress", data)
                elif kind == "executing":
                    if data.get("node") is None and data.get("prompt_id") == prompt_id:
                        break
                    await on_event("node", data)
                elif kind == "execution_success":
                    break
                elif kind == "execution_error":
                    raise ComfyError(friendly_error(data))
                elif kind == "execution_interrupted":
                    raise ComfyInterrupted()
        finally:
            await ws.close()
        async with httpx.AsyncClient(timeout=30) as c:
            hist = (await c.get(f"{self.base}/history/{prompt_id}")).json()
        return hist.get(prompt_id, {}).get("outputs", {})


def output_files(outputs: dict) -> list[Path]:
    files: list[Path] = []
    for node_out in outputs.values():
        for items in node_out.values():
            if not isinstance(items, list):
                continue
            for item in items:
                if isinstance(item, dict) and item.get("filename") and item.get("type", "output") == "output":
                    files.append(config.COMFY_OUTPUT / item.get("subfolder", "") / item["filename"])
    return files


def _describe_prompt_error(r: httpx.Response) -> str:
    try:
        data = r.json()
    except Exception:
        return f"The engine rejected the job ({r.status_code})."
    err = data.get("error", {})
    details = []
    for node_id, info in (data.get("node_errors") or {}).items():
        for e in info.get("errors", []):
            details.append(f"{info.get('class_type', node_id)}: {e.get('message')} {e.get('details', '')}".strip())
    text = err.get("message", "The engine rejected the job.")
    if "missing_node_type" in str(err.get("type", "")) or "does not exist" in str(err):
        text = "A required engine add-on isn't installed. Open Models to repair it."
    return text + (" " + "; ".join(details[:3]) if details else "")


class ComfyProcess:
    def __init__(self, client: ComfyClient) -> None:
        self.client = client
        self.proc: subprocess.Popen | None = None
        self._lock = asyncio.Lock()

    @staticmethod
    def installed() -> bool:
        if config.ENGINE_EXTERNAL:
            return True
        return config.COMFY_PYTHON.exists() and config.COMFY_MAIN.exists()

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    async def start(self, timeout: float = 240) -> None:
        async with self._lock:
            if await self.client.alive():
                return
            if config.ENGINE_EXTERNAL:
                waited = 0.0
                while waited < timeout:
                    await asyncio.sleep(2.0)
                    waited += 2.0
                    if await self.client.alive():
                        return
                raise ComfyError("The engine container isn't answering. Run: docker compose up -d engine")
            if not self.installed():
                raise ComfyError("The video engine isn't installed yet. Open Models to set it up.")
            if not self.running():
                config.COMFY_LOG.parent.mkdir(parents=True, exist_ok=True)
                log = config.COMFY_LOG.open("ab")
                self.proc = subprocess.Popen(
                    [
                        str(config.COMFY_PYTHON), "-s", str(config.COMFY_MAIN),
                        "--listen", config.COMFY_HOST, "--port", str(config.COMFY_PORT),
                        "--windows-standalone-build", "--disable-auto-launch", *config.COMFY_ARGS,
                    ],
                    cwd=str(config.COMFY_DIR), stdout=log, stderr=subprocess.STDOUT,
                    creationflags=_NO_WINDOW,
                )
            waited = 0.0
            while waited < timeout:
                if await self.client.alive():
                    return
                if self.proc and self.proc.poll() is not None:
                    raise ComfyError(f"The video engine closed while starting. See {config.COMFY_LOG}.")
                await asyncio.sleep(1.0)
                waited += 1.0
            raise ComfyError("The video engine took too long to start.")

    async def stop(self) -> None:
        if config.ENGINE_EXTERNAL:
            return
        if self.running():
            self.proc.terminate()  # type: ignore[union-attr]
            try:
                await asyncio.to_thread(self.proc.wait, 15)  # type: ignore[union-attr]
            except Exception:
                self.proc.kill()  # type: ignore[union-attr]
        self.proc = None

    async def restart(self) -> None:
        await self.stop()
        await self.start()
