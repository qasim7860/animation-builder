"""End-to-end tests against the fake engine (needs ffmpeg, no GPU)."""
from __future__ import annotations

import importlib
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    lib = tmp_path_factory.mktemp("library")
    os.environ["AB_LIBRARY_DIR"] = str(lib)
    os.environ["AB_ENGINE"] = "fake"
    os.environ["AB_AUTOSTART_ENGINE"] = "0"
    for mod in [m for m in list(sys.modules) if m == "app" or m.startswith("app.")]:
        del sys.modules[mod]
    main = importlib.import_module("app.main")
    main.engine.step_delay = 0.02
    from fastapi.testclient import TestClient

    with TestClient(main.app) as c:
        yield c


def wait_for(client, job_id: str, timeout: float = 60) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        job = next((j for j in client.get("/api/jobs").json() if j["id"] == job_id), None)
        if job and job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.2)
    raise AssertionError(f"job {job_id} did not finish")


def test_system_and_packs(client):
    sysinfo = client.get("/api/system").json()
    assert "gpu" in sysinfo and "engine" in sysinfo
    packs = client.get("/api/packs").json()
    wan = next(p for p in packs if p["id"] == "wan22-5b-q4")
    assert wan["looks"]["great"]["frames"] == 73
    assert any(p["id"] == "mmaudio" for p in packs)


def test_empty_prompt_rejected(client):
    r = client.post("/api/jobs", json={"prompt": "   "})
    assert r.status_code == 400


def test_render_adds_sound_and_keeps_original(client):
    job = client.post("/api/jobs", json={"prompt": "A paper boat on a neon street", "look": "sketch"}).json()
    assert job["status"] == "queued"
    done = wait_for(client, job["id"])
    assert done["status"] == "done", done
    asset = client.get(f"/api/assets/{job['asset_id']}").json()
    labels = [v["label"] for v in asset["versions"]]
    assert labels == ["original", "with_sound"]
    assert asset["versions"][0]["has_audio"] == 0
    assert asset["main"]["label"] == "with_sound" and asset["has_audio"]
    assert asset["title"] == "Paper boat on a neon"
    # media is served
    assert client.get(asset["main"]["url"]).status_code == 200
    assert client.get(asset["main"]["thumb_url"]).status_code == 200


def test_sound_off_stays_silent(client):
    job = client.post("/api/jobs", json={"prompt": "Koi pond from above", "look": "sketch", "sound": False}).json()
    wait_for(client, job["id"])
    asset = client.get(f"/api/assets/{job['asset_id']}").json()
    assert [v["label"] for v in asset["versions"]] == ["original"]
    assert not asset["has_audio"]


def test_library_search_filters_and_favourites(client):
    items = client.get("/api/assets", params={"q": "koi"}).json()["items"]
    assert len(items) == 1 and items[0]["title"].startswith("Koi")
    silent = client.get("/api/assets", params={"filter": "silent"}).json()
    assert all(not a["has_audio"] for a in silent["items"])
    aid = items[0]["id"]
    client.patch(f"/api/assets/{aid}", json={"favorite": True})
    favs = client.get("/api/assets", params={"filter": "fav"}).json()
    assert [a["id"] for a in favs["items"]] == [aid]
    assert favs["counts"]["fav"] == 1


def test_add_sound_later(client):
    silent = client.get("/api/assets", params={"filter": "silent"}).json()["items"][0]
    job = client.post(f"/api/assets/{silent['id']}/sound", json={"prompt": "water and birds"}).json()
    assert wait_for(client, job["id"])["status"] == "done"
    asset = client.get(f"/api/assets/{silent['id']}").json()
    assert asset["has_audio"] and asset["main"]["label"] == "with_sound"


def test_cancel_running_job(client):
    job = client.post("/api/jobs", json={"prompt": "A long fox walk", "look": "magic"}).json()
    time.sleep(0.4)
    assert client.post(f"/api/jobs/{job['id']}/cancel").status_code == 200
    assert wait_for(client, job["id"])["status"] == "cancelled"


def test_reference_upload_and_last_frame(client):
    png = (ROOT / "tests" / "pixel.png")
    if not png.exists():
        import base64
        png.write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))
    r = client.post("/api/references", files={"file": ("pixel.png", png.read_bytes(), "image/png")})
    assert r.status_code == 200
    ref = r.json()
    again = client.post("/api/references", files={"file": ("copy.png", png.read_bytes(), "image/png")}).json()
    assert again["id"] == ref["id"]  # deduplicated by content
    bad = client.post("/api/references", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 400
    asset = client.get("/api/assets").json()["items"][0]
    lf = client.post(f"/api/assets/{asset['id']}/last-frame").json()
    assert lf["url"].startswith("/media/references/")


def test_workflow_bindings():
    from app import packs

    pack = packs.PACKS["wan22-5b-q4"]
    g = packs.build_workflow(pack, {"prompt": "hi", "frames": 49, "seed": 7, "steps": 15}, start_image="boat.png")
    assert g["6"]["inputs"]["text"] == "hi"
    assert g["55"]["inputs"]["length"] == 49
    assert g["3"]["inputs"]["seed"] == 7 and g["3"]["inputs"]["steps"] == 15
    assert g["56"]["inputs"]["image"] == "boat.png"
    assert g["55"]["inputs"]["start_image"] == ["56", 0]
    plain = packs.build_workflow(pack, {"prompt": "hi"})
    assert "56" not in plain and "start_image" not in plain["55"]["inputs"]
    snd = packs.build_workflow(packs.sound_pack(), {"video": "clip.mp4", "duration": 3.0, "prompt": "rain"})
    assert snd["1"]["inputs"]["file"] == "clip.mp4" and snd["5"]["inputs"]["duration"] == 3.0
    # The Fast draft look swaps in the 4-step Turbo model and its sampler settings.
    fast = pack["looks"]["fast"]
    g = packs.build_workflow(pack, {"prompt": "hi", "steps": fast["steps"], "cfg": fast["cfg"], **fast["overrides"]})
    assert g["37"]["inputs"]["unet_name"] == fast["overrides"]["unet"]
    assert g["3"]["inputs"]["steps"] == 4 and g["3"]["inputs"]["cfg"] == 1.0
    assert g["48"]["inputs"]["shift"] == fast["overrides"]["shift"]
    # ...and decodes with the tiny decoder, while start pictures still encode with the full VAE.
    assert g["40"]["class_type"] == "VAELoader" and g["40"]["inputs"]["vae_name"] == fast["overrides"]["decoder"]
    assert g["8"]["class_type"] == "VAEDecode" and g["8"]["inputs"]["vae"] == ["40", 0]
    assert g["55"]["inputs"]["vae"] == ["39", 0]
    assert plain["8"]["class_type"] == "VAEDecodeTiled" and "40" not in plain


def test_look_with_its_own_model(client, tmp_path, monkeypatch):
    from app import config, packs

    pack = packs.PACKS["wan22-5b-q4"]
    fast_files = [f["dest"] for f in pack["files"] if f.get("look") == "fast"]
    assert any("Turbo" in f for f in fast_files) and any("lighttaew2_2_v2" in f for f in fast_files)
    monkeypatch.setattr(config, "COMFY_ROOT", tmp_path)
    # Only the look that needs the missing files is unavailable; the pack itself isn't blocked.
    assert packs.look_missing(pack, "fast") == fast_files
    assert not set(fast_files) & set(packs.missing_files(pack))
    looks = packs.describe_looks(pack, "comfy")
    assert looks["fast"]["available"] is False and looks["sketch"]["available"] is True
    assert "overrides" not in looks["fast"]
    # With the demo engine every look works, and the job keeps the look's own cfg.
    job = client.post("/api/jobs", json={"prompt": "A quick paper plane", "look": "fast", "sound": False}).json()
    assert wait_for(client, job["id"])["status"] == "done"
    asset = client.get(f"/api/assets/{job['asset_id']}").json()
    assert asset["look"] == "fast" and asset["steps"] == 4 and asset["cfg"] == 1.0


def test_grading_on_this_hardware():
    from app import packs

    hw16 = {"vram_total_gb": 8.0, "ram_total_gb": 15.2}
    hw32 = {"vram_total_gb": 8.0, "ram_total_gb": 31.2}
    ltx = next(p for p in packs.load_catalog() if p["id"] == "ltx23-distilled")
    assert packs.grade(ltx, hw16, "comfy")["status"] == "needs_ram"
    assert packs.grade(ltx, hw32, "comfy")["status"] == "not_available"
    hy = next(p for p in packs.load_catalog() if p["id"] == "hunyuan15")
    assert packs.grade(hy, hw32, "comfy")["status"] == "too_heavy"
    assert packs.grade(packs.PACKS["wan22-5b-q4"], hw16, "fake")["status"] == "ready"


def test_quiet_sound_is_boosted(tmp_path):
    import asyncio

    from app import config, media

    assert media.boost_for(None) == 0.0
    assert media.boost_for(-0.5) == 0.0          # already loud: leave it alone
    assert media.boost_for(-16.1) == 15.1        # the real MMAudio fox clip
    assert media.boost_for(-60.0) == 18.0        # capped, so hiss stays quiet

    async def run():
        video = await media.make_test_clip(tmp_path / "v.mp4", 2, 320, 176, 24, 0)
        quiet = tmp_path / "quiet.wav"
        await media._run(config.FFMPEG, "-y", "-v", "error", "-f", "lavfi",
                         "-i", "sine=frequency=440:duration=1.5", str(quiet))   # lavfi sine peaks at about -18 dB
        out = await media.merge_sound(video, quiet, tmp_path / "out.mp4")
        info = await media.probe(out)
        return await media.peak_db(quiet), await media.peak_db(out), info

    before, after, info = asyncio.run(run())
    assert before < -15 and after > -4
    assert info["has_audio"] and abs(info["duration"] - 2.0) < 0.15   # short sound doesn't cut the video
