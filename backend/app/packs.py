"""Model packs: what each model needs, whether it fits this laptop, and how to
fill its ComfyUI workflow template (see PLAN.md section 5)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from . import config


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_packs() -> dict[str, dict]:
    packs = {}
    for f in sorted(config.PACKS_DIR.glob("*.json")):
        if f.name == "catalog.json":
            continue
        pack = _load_json(f)
        packs[pack["id"]] = pack
    return packs


def load_catalog() -> list[dict]:
    path = config.PACKS_DIR / "catalog.json"
    return _load_json(path) if path.exists() else []


PACKS = load_packs()


def comfy_root() -> Path:
    return config.COMFY_ROOT


def missing_files(pack: dict) -> list[str]:
    """Files the pack as a whole needs. Files tied to one look (e.g. a faster model for
    "Fast draft") don't block the pack; see look_missing()."""
    root = comfy_root()
    missing = [f["dest"] for f in pack.get("files", [])
               if not f.get("look") and not (root / f["dest"]).exists()]
    if config.ENGINE_EXTERNAL:
        return missing  # add-ons live inside the engine container image
    for url in pack.get("custom_nodes", []):
        name = url.rstrip("/").split("/")[-1]
        if not (root / "custom_nodes" / name).exists():
            missing.append(f"custom_nodes/{name}")
    return missing


def look_missing(pack: dict, look_id: str) -> list[str]:
    """Extra model files one look needs that aren't downloaded yet."""
    root = comfy_root()
    return [f["dest"] for f in pack.get("files", [])
            if f.get("look") == look_id and not (root / f["dest"]).exists()]


def describe_looks(pack: dict, engine_mode: str) -> dict:
    """The pack's looks, each marked available or not (a look can need its own model)."""
    out = {}
    for look_id, look in pack.get("looks", {}).items():
        missing = [] if engine_mode == "fake" else look_missing(pack, look_id)
        public = {k: v for k, v in look.items() if k != "overrides"}
        out[look_id] = {**public, "available": not missing,
                        "reason": "Its model file isn't downloaded yet" if missing else ""}
    return out


def grade(pack: dict, hw: dict, engine_mode: str) -> dict:
    """Return {status, reason} for one pack on this hardware."""
    req = pack.get("requirements", {})
    vram, ram = hw.get("vram_total_gb", 0), hw.get("ram_total_gb", 0)
    if vram and vram < req.get("min_vram_gb", 0):
        return {"status": "too_heavy", "reason": f"Needs {req['min_vram_gb']:.0f} GB of video memory"}
    if ram and ram < req.get("min_ram_gb", 0):
        if req["min_ram_gb"] <= 16 and config.IN_DOCKER:
            # The laptop has enough RAM; Docker's share of it is too small.
            return {"status": "docker_memory", "reason": "Give Docker 12 GB of memory (see README)"}
        need = 32 if req["min_ram_gb"] > 16 else 16
        return {"status": "needs_ram", "reason": f"Needs {need} GB RAM"}
    if "workflow" not in pack:
        return {"status": "not_available", "reason": "Not added to the app yet"}
    if engine_mode == "fake":
        return {"status": "ready", "reason": "Demo engine"}
    missing = missing_files(pack)
    if missing:
        return {"status": "not_installed", "reason": f"{len(missing)} file(s) still to download"}
    return {"status": "ready", "reason": "Best for your laptop" if pack["kind"] == "video" else "Ready"}


def describe(hw: dict, engine_mode: str) -> list[dict]:
    out = []
    for pack in list(PACKS.values()) + load_catalog():
        g = grade(pack, hw, engine_mode)
        out.append({
            "id": pack["id"],
            "kind": pack["kind"],
            "name": pack["name"],
            "tagline": pack.get("tagline", ""),
            "has_audio": pack.get("has_audio", False),
            "looks": describe_looks(pack, engine_mode),
            "shapes": pack.get("shapes", {}),
            "fps": pack.get("fps"),
            "note": pack.get("note", ""),
            **g,
        })
    return out


def default_video_pack() -> dict:
    return next(p for p in PACKS.values() if p["kind"] == "video")


def sound_pack() -> dict:
    return next(p for p in PACKS.values() if p["kind"] == "sound")


def build_workflow(pack: dict, values: dict[str, Any], start_image: str | None = None) -> dict:
    """Fill the pack's API-format workflow with values via its bindings."""
    graph = copy.deepcopy(_load_json(config.WORKFLOWS_DIR / pack["workflow"]))
    values = dict(values)
    decoder = values.pop("decoder", None)
    if decoder:
        # Swap the final decode for a faster one (e.g. LightX2V's tiny lighttaew2_2_v2).
        # Encoding a start picture still uses the pack's full VAE.
        spec = pack.get("decoder")
        if not spec:
            raise ValueError(f"{pack['name']} can't use another decoder")
        loader = copy.deepcopy(spec["loader"])
        loader["inputs"][spec["field"]] = decoder
        graph[spec["loader_id"]] = loader
        graph[spec["decode_id"]] = copy.deepcopy(spec["decode"])
    for key, value in values.items():
        if value is None or key not in pack["bindings"]:
            continue
        node, field = pack["bindings"][key]
        if node not in graph:
            raise KeyError(f"Workflow {pack['workflow']} has no node {node} for '{key}'")
        graph[node]["inputs"][field] = value
    if start_image:
        spec = pack.get("start_image")
        if not spec:
            raise ValueError(f"{pack['name']} can't start from a picture")
        node = copy.deepcopy(spec["node"])
        node["inputs"][spec["field"]] = start_image
        graph[spec["node_id"]] = node
        target, field = spec["link_to"]
        graph[target]["inputs"][field] = [spec["node_id"], 0]
    return graph


def used_node_types(pack: dict) -> set[str]:
    graph = _load_json(config.WORKFLOWS_DIR / pack["workflow"])
    types = {n["class_type"] for n in graph.values()}
    if pack.get("start_image"):
        types.add(pack["start_image"]["node"]["class_type"])
    return types
