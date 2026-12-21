"""GPU and system monitoring with NVIDIA's NVML bindings (nvidia-ml-py) and psutil.

Samples once per second, keeps the last 10 minutes in memory, broadcasts each
sample to the UI and tracks peaks while a job runs.
"""
from __future__ import annotations

import asyncio
import collections
import time
from typing import Any

import psutil

try:  # nvidia-ml-py installs the module as "pynvml"
    import pynvml  # type: ignore
except Exception:  # pragma: no cover - only on machines without the package
    pynvml = None  # type: ignore

from .events import hub

# NVML clock event reason bits
_POWER_CAP = 0x4
_HW_SLOWDOWN = 0x8 | 0x80
_THERMAL = 0x20 | 0x40


class GpuMonitor:
    def __init__(self) -> None:
        self.available = False
        self.name = "No NVIDIA GPU found"
        self.driver = ""
        self.cuda = ""
        self.vram_total_gb = 0.0
        self._handle: Any = None
        self.history: collections.deque[dict] = collections.deque(maxlen=600)
        self._peaks: dict[str, float] | None = None
        self._task: asyncio.Task | None = None
        self.stage: str | None = None  # current job stage, so charts can shade it
        self._init_nvml()

    # -- setup ---------------------------------------------------------------
    def _init_nvml(self) -> None:
        if pynvml is None:
            return
        try:
            pynvml.nvmlInit()
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(self._handle)
            self.name = name.decode() if isinstance(name, bytes) else name
            drv = pynvml.nvmlSystemGetDriverVersion()
            self.driver = drv.decode() if isinstance(drv, bytes) else drv
            try:
                cv = pynvml.nvmlSystemGetCudaDriverVersion()
                self.cuda = f"{cv // 1000}.{(cv % 1000) // 10}"
            except Exception:
                self.cuda = ""
            mem = pynvml.nvmlDeviceGetMemoryInfo(self._handle)
            self.vram_total_gb = mem.total / 1024**3
            self.available = True
        except Exception:
            self.available = False

    def info(self) -> dict:
        ram = psutil.virtual_memory()
        return {
            "available": self.available,
            "name": self.name,
            "driver": self.driver,
            "cuda": self.cuda,
            "vram_total_gb": round(self.vram_total_gb, 1),
            "ram_total_gb": round(ram.total / 1024**3, 1),
        }

    # -- sampling ------------------------------------------------------------
    def sample(self) -> dict:
        ram = psutil.virtual_memory()
        s: dict[str, Any] = {
            "t": time.time(),
            "vram": 0.0, "vram_total": round(self.vram_total_gb, 2),
            "util": 0, "temp": 0, "power": None, "throttle": "none",
            "ram": round((ram.total - ram.available) / 1024**3, 2),
            "ram_total": round(ram.total / 1024**3, 2),
            "plugged": None,
            "stage": self.stage,
        }
        try:
            batt = psutil.sensors_battery()
            s["plugged"] = None if batt is None else bool(batt.power_plugged)
        except Exception:
            pass
        if not self.available:
            return s
        h = self._handle
        try:
            mem = pynvml.nvmlDeviceGetMemoryInfo(h)
            s["vram"] = round(mem.used / 1024**3, 2)
            s["util"] = int(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)
            s["temp"] = int(pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU))
        except Exception:
            pass
        try:
            s["power"] = round(pynvml.nvmlDeviceGetPowerUsage(h) / 1000.0, 1)
        except Exception:
            s["power"] = None  # many laptops don't report power
        try:
            fn = getattr(pynvml, "nvmlDeviceGetCurrentClocksEventReasons", None) or \
                pynvml.nvmlDeviceGetCurrentClocksThrottleReasons
            reasons = int(fn(h))
            if reasons & _THERMAL:
                s["throttle"] = "thermal"
            elif reasons & _HW_SLOWDOWN:
                s["throttle"] = "hardware"
            elif reasons & _POWER_CAP:
                s["throttle"] = "power"
        except Exception:
            pass
        return s

    async def run(self) -> None:
        while True:
            s = await asyncio.to_thread(self.sample)
            self.history.append(s)
            if self._peaks is not None:
                p = self._peaks
                p["vram"] = max(p["vram"], s["vram"])
                p["ram"] = max(p["ram"], s["ram"])
                p["temp"] = max(p["temp"], s["temp"])
            await hub.broadcast("gpu", s)
            await asyncio.sleep(1.0)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    # -- per-job peaks -------------------------------------------------------
    def begin_tracking(self) -> None:
        self._peaks = {"vram": 0.0, "ram": 0.0, "temp": 0.0}

    def end_tracking(self) -> dict[str, float]:
        peaks = self._peaks or {"vram": 0.0, "ram": 0.0, "temp": 0.0}
        self._peaks = None
        return peaks

    def latest(self) -> dict:
        return self.history[-1] if self.history else self.sample()


gpu = GpuMonitor()
