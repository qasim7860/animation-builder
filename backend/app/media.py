"""ffmpeg / ffprobe helpers: probe, thumbnails, last frame, sound merge."""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

from . import config

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class MediaError(RuntimeError):
    pass


async def _run(*args: str) -> str:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=_NO_WINDOW,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise MediaError(f"{Path(args[0]).name} failed: {err.decode(errors='ignore')[-600:]}")
    return out.decode(errors="ignore")


async def probe(path: Path) -> dict:
    """Return duration, width, height, fps and whether the file has an audio stream."""
    out = await _run(
        config.FFPROBE, "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    )
    data = json.loads(out)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    fps = 0.0
    rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
    try:
        num, den = rate.split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    except ValueError:
        pass
    return {
        "duration": float(data.get("format", {}).get("duration") or 0.0),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": round(fps, 2),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


async def thumbnail(video: Path, out: Path, at: float = 0.5) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    await _run(
        config.FFMPEG, "-y", "-v", "error", "-ss", f"{at:.2f}", "-i", str(video),
        "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "3", str(out),
    )
    return out


async def last_frame(video: Path, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    await _run(
        config.FFMPEG, "-y", "-v", "error", "-sseof", "-0.1", "-i", str(video),
        "-frames:v", "1", "-update", "1", str(out),
    )
    return out


TARGET_PEAK_DB = -1.0   # loudest moment of the added sound after the boost
MAX_BOOST_DB = 18.0     # never boost more than this, so near-silent hiss stays quiet


async def peak_db(audio: Path) -> float | None:
    """Loudest sample in dBFS, or None for silence / unreadable audio."""
    proc = await asyncio.create_subprocess_exec(
        config.FFMPEG, "-hide_banner", "-nostats", "-i", str(audio),
        "-af", "volumedetect", "-f", "null", "-",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=_NO_WINDOW,
    )
    _, err = await proc.communicate()
    for line in err.decode(errors="ignore").splitlines():
        if "max_volume:" in line:
            try:
                value = float(line.split("max_volume:")[1].split("dB")[0])
            except ValueError:
                return None
            return value if value > -90 else None
    return None


def boost_for(peak: float | None) -> float:
    """dB of gain that brings a quiet track up to a normal level (0 if already loud enough)."""
    if peak is None:
        return 0.0
    gain = min(TARGET_PEAK_DB - peak, MAX_BOOST_DB)
    return round(gain, 1) if gain >= 1.0 else 0.0


async def merge_sound(video: Path, audio: Path, out: Path) -> Path:
    """Copy the video stream untouched and add the sound as AAC.

    Sound models often produce very quiet tracks (MMAudio peaked at -16 dB on a
    snowy forest clip), so quiet sound is raised towards a -1 dB peak, capped
    at +18 dB. The sound is padded so it never cuts the video short.
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    gain = boost_for(await peak_db(audio))
    afilter = f"volume={gain}dB,apad" if gain else "apad"
    await _run(
        config.FFMPEG, "-y", "-v", "error", "-i", str(video), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
        "-af", afilter, "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart", str(out),
    )
    return out


async def make_test_clip(out: Path, seconds: float, width: int, height: int, fps: int, hue: int) -> Path:
    """Fake-engine output: a moving test pattern with no sound."""
    out.parent.mkdir(parents=True, exist_ok=True)
    await _run(
        config.FFMPEG, "-y", "-v", "error", "-f", "lavfi",
        "-i", f"testsrc2=size={width}x{height}:rate={fps}:duration={seconds}",
        "-vf", f"hue=h={hue}", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", str(out),
    )
    return out


async def make_test_sound(out: Path, seconds: float) -> Path:
    """Fake-engine sound: a soft two-tone sine."""
    out.parent.mkdir(parents=True, exist_ok=True)
    await _run(
        config.FFMPEG, "-y", "-v", "error", "-f", "lavfi",
        "-i", f"sine=frequency=330:duration={seconds}", "-f", "lavfi",
        "-i", f"sine=frequency=495:duration={seconds}",
        "-filter_complex", "amix=inputs=2,volume=0.4", str(out),
    )
    return out
