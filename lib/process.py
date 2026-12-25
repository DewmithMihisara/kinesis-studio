"""Shared run state: the cutoff flag, the job status, and every process the studio starts.

State lives in small files under run/ so the dashboard and the orchestrator can be
separate processes, and either one can hang without disabling the other.
"""
import ctypes
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parent.parent
RUN = Path(os.environ.get("STUDIO_RUN_DIR", ROOT / "run"))
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HEARTBEAT_MAX_AGE = 10


class Blocked(RuntimeError):
    """The cutoff is active, or the dashboard is not protecting this run."""


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    for attempt in range(20):  # Windows refuses the swap while a reader has the file open
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.02)


def read_json(path: Path, default=None):
    for _ in range(5):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
        except (PermissionError, json.JSONDecodeError):
            time.sleep(0.02)
    return default


def tie_children() -> bool:
    """Windows ends everything this process starts when this process ends, even if its window is closed or it crashes."""
    if os.name != "nt":
        return False
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("process_time", w.LARGE_INTEGER), ("job_time", w.LARGE_INTEGER), ("flags", w.DWORD),
                    ("min_set", ctypes.c_size_t), ("max_set", ctypes.c_size_t), ("active", w.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_ulonglong * 6), ("process_memory", ctypes.c_size_t),
                    ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job, info = k.CreateJobObjectW(None, None), Extended()
    info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    # The handle is never closed here. Windows closes it when this process ends, and that ends the rest.
    return bool(job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
                and k.AssignProcessToJobObject(job, k.GetCurrentProcess()))


# --- cutoff flags -----------------------------------------------------------

def block(reason: str) -> None:
    write_json(RUN / "blocked.json", {"reason": reason, "at": time.time()})


def blocked():
    path = RUN / "blocked.json"
    # An unreadable flag still counts as blocked: fail safe.
    return read_json(path, {"reason": "Cutoff active", "at": None}) if path.exists() else None


def unblock() -> None:
    (RUN / "blocked.json").unlink(missing_ok=True)
    set_stop_after_shot(False)


def set_stop_after_shot(on: bool) -> None:
    path = RUN / "stop_after_shot"
    if on:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    else:
        path.unlink(missing_ok=True)


def stop_after_shot() -> bool:
    return (RUN / "stop_after_shot").exists()


# --- dashboard heartbeat ----------------------------------------------------

def beat() -> None:
    write_json(RUN / "heartbeat.json", {"at": time.time()})


def dashboard_alive() -> bool:
    return time.time() - (read_json(RUN / "heartbeat.json", {}) or {}).get("at", 0) < HEARTBEAT_MAX_AGE


def check() -> None:
    """Call between units of work. Raises if this run must not continue."""
    flag = blocked()
    if flag:
        raise Blocked(f"Stopped: {flag['reason']}")
    if not dashboard_alive():
        raise Blocked("The studio app is not running, so nothing is guarding this job. Run start_studio.bat first.")


# --- job status and log -----------------------------------------------------

def set_job(**fields) -> None:
    job = read_json(RUN / "job.json", {}) or {}
    job.update(fields, updated=time.time())
    write_json(RUN / "job.json", job)


def get_job() -> dict:
    return read_json(RUN / "job.json", {}) or {}


def log(message: str) -> None:
    RUN.mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%H:%M:%S')}  {message}"
    with open(RUN / "studio.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(line, flush=True)


def log_tail(lines: int = 12) -> list[str]:
    try:
        with open(RUN / "studio.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8192))
            return f.read().decode("utf-8", "replace").splitlines()[-lines:]
    except FileNotFoundError:
        return []


# --- process registry -------------------------------------------------------

def register(pid: int, name: str) -> None:
    created = psutil.Process(pid).create_time()
    write_json(RUN / "procs" / f"{pid}.json", {"pid": pid, "created": created, "name": name})


def unregister(pid: int) -> None:
    (RUN / "procs" / f"{pid}.json").unlink(missing_ok=True)


def registered() -> list[tuple[psutil.Process, str]]:
    """Live studio processes. The start time is compared so a reused PID is never touched."""
    found = []
    for path in (RUN / "procs").glob("*.json"):
        rec = read_json(path)
        if not rec:
            continue
        try:
            proc = psutil.Process(rec["pid"])
            if abs(proc.create_time() - rec["created"]) < 1 and proc.is_running():
                found.append((proc, rec["name"]))
                continue
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied:
            continue
        path.unlink(missing_ok=True)
    return found


def kill_tree(proc: psutil.Process) -> None:
    protected = {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    try:
        tree = proc.children(recursive=True) + [proc]
    except psutil.NoSuchProcess:
        return
    for p in tree:
        if p.pid not in protected:
            try:
                p.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
    psutil.wait_procs(tree, timeout=3)


def storage_env() -> dict:
    """Keep every tool's downloads and caches in this project instead of the C: user folder."""
    cache = ROOT / "tools" / "cache"
    return {"UV_CACHE_DIR": str(cache / "uv"), "UV_PYTHON_INSTALL_DIR": str(cache / "python"),
            "PIP_CACHE_DIR": str(cache / "pip"), "HF_HOME": str(cache / "huggingface"),
            "TORCH_HOME": str(cache / "torch")}


def launch(args: list, name: str, **kwargs) -> subprocess.Popen:
    """Start a process the cutoff can stop. Every studio subprocess must go through here."""
    check()
    kwargs.setdefault("creationflags", NO_WINDOW)
    kwargs["env"] = {**(kwargs.get("env") or os.environ), **storage_env()}
    child = subprocess.Popen([str(a) for a in args], **kwargs)
    try:
        register(child.pid, name)
    except psutil.NoSuchProcess:
        return child
    if blocked():  # the cutoff was pressed while this was starting
        kill_tree(psutil.Process(child.pid))
        raise Blocked("Stopped while starting " + name)
    return child


def save_command(args: list) -> None:
    write_json(RUN / "last_command.json", {"args": [str(a) for a in args]})


def last_command():
    return (read_json(RUN / "last_command.json", {}) or {}).get("args")
