"""Reads the hardware once a second and decides when a reading is unsafe."""
import ctypes
import os
import shutil
import threading
import time
from collections import deque
from pathlib import Path

import psutil

from lib import process as P

GB = 1024 ** 3
RANK = {"ok": 0, "warn": 1, "danger": 2}
ADVICE = {
    "gpu_temp": "Let the card cool down, and check that air can flow through the PC.",
    "commit": "Close other programs, such as browsers and games.",
    "vram": "Close other programs that use the graphics card. This can fail a job but does not harm the hardware.",
    "gpu_lost": "The graphics card is not answering. If this stays, restart the PC.",
    "disk": "Free some space, for example with Cleanup on the System page.",
}


class _MemStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [
        (n, ctypes.c_ulonglong) for n in
        ("totalPhys", "availPhys", "totalCommit", "availCommit", "totalVirt", "availVirt", "availExt")]


def read_memory() -> dict:
    m = _MemStatus()
    m.dwLength = ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        raise ctypes.WinError()
    return {
        "ram_used": (m.totalPhys - m.availPhys) / GB, "ram_total": m.totalPhys / GB,
        "commit_used": (m.totalCommit - m.availCommit) / GB, "commit_total": m.totalCommit / GB,
    }


class GpuReader:
    def __init__(self):
        self.handle = None

    def read(self) -> dict:
        import pynvml as nv
        try:
            if self.handle is None:
                nv.nvmlInit()
                self.handle = nv.nvmlDeviceGetHandleByIndex(0)
            h = self.handle
            mem = nv.nvmlDeviceGetMemoryInfo(h, version=nv.nvmlMemory_v2)  # v1 counts driver-reserved memory as used

            def optional(fn, *a):
                try:
                    return fn(*a)
                except nv.NVMLError:
                    return None
            power = optional(nv.nvmlDeviceGetPowerUsage, h)
            util = optional(nv.nvmlDeviceGetUtilizationRates, h)
            return {
                "name": nv.nvmlDeviceGetName(h),
                "temp": nv.nvmlDeviceGetTemperature(h, nv.NVML_TEMPERATURE_GPU),
                "vram_used": mem.used / GB, "vram_total": mem.total / GB,
                "load": util.gpu if util else None,
                "power": power / 1000 if power is not None else None,
                "fan": optional(nv.nvmlDeviceGetFanSpeed, h),
                "slowdown_temp": optional(nv.nvmlDeviceGetTemperatureThreshold, h,
                                          nv.NVML_TEMPERATURE_THRESHOLD_SLOWDOWN),
            }
        except Exception:
            self.handle = None  # reconnect next time
            raise


class Safety:
    """Turns readings into ok/warn/danger, and reports a trip once danger has lasted long enough."""

    def __init__(self, config: dict):
        self.config = config
        self.since: dict[str, float] = {}
        self.notes: list[dict] = []  # what is wrong now, in words, with the seconds left before an automatic stop

    def _hold(self, key, bad, seconds, now):
        if not bad:
            self.since.pop(key, None)
            return False
        return now - self.since.setdefault(key, now) >= seconds

    def evaluate(self, s: dict, now: float):
        c, levels, trips, notes = self.config, {}, [], []

        def note(key, level, text, advice, hold=None):
            if level != "ok":
                left = None if hold is None or key not in self.since else max(0, hold - (now - self.since[key]))
                notes.append({"key": key, "level": level, "text": text, "advice": ADVICE[advice], "stops_in": left})

        def high(key, value, limits, message):
            level = "danger" if value >= limits["cutoff"] else "warn" if value >= limits["warn"] else "ok"
            levels[key] = level
            if self._hold(key, level == "danger", limits.get("hold_seconds", 0), now):
                trips.append(message)
            note(key, level, message, key, limits.get("hold_seconds", 0))

        lost = s["gpu_age"]
        high("gpu_lost", lost, c["gpu_lost_seconds"], f"No graphics card readings for {lost:.0f} seconds")
        gpu = s.get("gpu")
        if gpu and levels["gpu_lost"] == "ok":
            high("gpu_temp", gpu["temp"], c["gpu_temp_c"], f"Graphics card is at {gpu['temp']}°C")
            pct = 100 * gpu["vram_used"] / gpu["vram_total"]
            levels["vram"] = "warn" if pct >= c["vram_percent"]["warn"] else "ok"
            note("vram", levels["vram"], f"Graphics memory is {pct:.0f}% full", "vram")
        else:
            self.since.pop("gpu_temp", None)
        pct = 100 * s["commit_used"] / s["commit_total"]
        high("commit", pct, c["commit_percent"], f"Memory (RAM + page file) is {pct:.0f}% full")
        for disk, free in s["disks"].items():
            d = c["disk_free_gb"]
            level = "danger" if free <= d["cutoff"] else "warn" if free <= d["warn"] else "ok"
            levels[f"disk {disk}"] = level
            if self._hold(disk, level == "danger", d["hold_seconds"], now):
                trips.append(f"Only {free:.1f} GB free on {disk}")
            note(disk, level, f"Only {free:.1f} GB free on {disk}", "disk", d["hold_seconds"])
        self.notes = sorted(notes, key=lambda n: -RANK[n["level"]])
        return levels, trips


class Monitor:
    def __init__(self, on_trip, config_path=Path(os.environ.get("STUDIO_SAFETY", P.ROOT / "config" / "safety.json"))):
        self.config_path = config_path
        self.config = P.read_json(config_path)
        if not self.config:
            raise SystemExit(f"Cannot read {config_path}")
        self.safety = Safety(self.config)
        self.on_trip = on_trip
        self.history = deque(maxlen=600)
        self.latest: dict = {}
        self._gpu, self._gpu_at = None, time.monotonic()

    def start(self):
        threading.Thread(target=self._gpu_loop, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()

    def _gpu_loop(self):
        # Own thread: a stuck driver call must not stop the RAM and disk checks.
        reader = GpuReader()
        while True:
            try:
                self._gpu = reader.read()
                self._gpu_at = time.monotonic()
            except Exception:
                pass
            time.sleep(1)

    def sample(self) -> dict:
        s = read_memory()
        s["cpu"] = psutil.cpu_percent()
        s["gpu"], s["gpu_age"] = self._gpu, time.monotonic() - self._gpu_at
        s["disks"] = {d: shutil.disk_usage(d).free / GB for d in self.config["disks"]}
        return s

    def _loop(self):
        failures = 0
        while True:
            try:
                s = self.sample()
                s["levels"], trips = self.safety.evaluate(s, time.monotonic())
                s["notes"] = self.safety.notes
                s["overall"] = max(s["levels"].values(), key=RANK.get)
                s["at"] = time.time()
                self.latest = s
                g = s["gpu"] if s["gpu_age"] < 5 else None
                self.history.append({
                    "at": s["at"], "temp": g and g["temp"],
                    "vram": g and 100 * g["vram_used"] / g["vram_total"],
                    "ram": 100 * s["ram_used"] / s["ram_total"],
                })
                P.beat()
                failures = 0
                if trips:
                    self.on_trip(trips[0])
            except Exception as e:
                failures += 1  # no heartbeat, so the orchestrator stops too
                if failures in (1, 10):
                    P.log(f"Monitor problem: {e!r}")
                if failures == 10:
                    self.on_trip("Hardware monitoring failed")
            time.sleep(1)
