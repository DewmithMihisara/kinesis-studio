"""Starts ComfyUI, runs workflows on it, and reports progress to the dashboard."""
import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import websocket

from lib import process as P

HOST = "127.0.0.1:8188"
COMFY = P.ROOT / "tools" / "ComfyUI"
PYTHON = P.ROOT / "tools" / "comfy-env" / "Scripts" / "python.exe"
last_peak: dict = {}  # highest readings during the latest workflow


class RenderError(RuntimeError):
    pass


def call(path, data=None, timeout=30):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(f"http://{HOST}/api{path}", data=body, headers={"Content-Type": "application/json"})
    try:
        raw = urllib.request.urlopen(req, timeout=timeout).read()
    except urllib.error.HTTPError as e:
        raise RenderError(f"ComfyUI refused {path}: {e.read().decode('utf-8', 'replace')[:3000]}") from None
    return json.loads(raw) if raw else None


def up() -> bool:
    try:
        call("/system_stats", timeout=3)
        return True
    except (OSError, RenderError):
        return False


def start(extra=()) -> None:
    if up():
        if not any(name == "ComfyUI" for _, name in P.registered()):
            raise RenderError("Another ComfyUI is already using port 8188. Close it first.")
        return
    P.log("Starting ComfyUI")
    with open(P.RUN / "comfyui.log", "w", encoding="utf-8") as log:
        child = P.launch([PYTHON, "main.py", "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch", *extra],
                         "ComfyUI", cwd=COMFY, stdout=log, stderr=subprocess.STDOUT)
    end = time.time() + 180
    while time.time() < end:
        P.check()
        if child.poll() is not None:
            raise RenderError("ComfyUI closed while starting; see run/comfyui.log")
        if up():
            return
        time.sleep(1)
    raise RenderError("ComfyUI did not start within 3 minutes")


def stop() -> None:
    for proc, name in P.registered():
        if name == "ComfyUI":
            P.kill_tree(proc)


def free() -> None:
    call("/free", {"unload_models": True, "free_memory": True})


def readings():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{os.environ.get('STUDIO_PORT', 8500)}/api/status", timeout=2) as r:
            return json.load(r)["now"]
    except (OSError, ValueError, KeyError):
        return None


def put(path, name=None) -> str:
    """Copy a file into ComfyUI's input folder. Returns the name to use in a workflow."""
    dest = COMFY / "input" / "studio" / (name or Path(path).name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(path, dest)
    return f"studio/{dest.name}"


def take(files, dest: Path, suffix=None) -> Path:
    """Move a finished output to its real place, in one step so a half-written file is never seen."""
    source = next(f for f in files if suffix is None or f.suffix == suffix)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    shutil.copy(source, tmp)
    os.replace(tmp, dest)
    return dest


def tidy() -> None:
    """Delete the copies ComfyUI keeps in its own input and output folders."""
    for side in ("input", "output"):
        shutil.rmtree(COMFY / side / "studio", ignore_errors=True)


def run(graph: dict, timeout: float = 3600) -> dict:
    """Run one workflow. Returns its output files, the seconds it took, and peak memory and temperature."""
    P.check()
    client = uuid.uuid4().hex
    ws = websocket.create_connection(f"ws://{HOST}/ws?clientId={client}", timeout=1)
    peak = {"vram": 0, "ram": 0, "commit": 0, "temp": 0}
    marks, node, started, sampled = [], None, time.time(), 0
    last_peak.clear()
    try:
        pid = call("/prompt", {"prompt": graph, "client_id": client})["prompt_id"]
        while True:
            P.check()
            if time.time() - started > timeout:
                call("/interrupt", {})
                raise RenderError(f"Gave up after {timeout:.0f} seconds")
            if time.time() - sampled >= 1:
                sampled, now = time.time(), readings()
                if now and now.get("gpu"):
                    for key, value in (("vram", now["gpu"]["vram_used"]), ("ram", now["ram_used"]),
                                       ("commit", now["commit_used"]), ("temp", now["gpu"]["temp"])):
                        peak[key] = round(max(peak[key], value), 1)
                    last_peak.update(peak)
            try:
                msg = ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            if not isinstance(msg, str):
                continue
            msg = json.loads(msg)
            data = msg.get("data", {})
            if data.get("prompt_id") not in (None, pid):
                continue
            if msg["type"] == "executing":
                if data["node"] is None:
                    break
                node = graph.get(data["node"], {}).get("class_type", data["node"])
                marks.append((round(time.time() - started), node))
                P.set_job(stage=node, step=None, steps=None)
            elif msg["type"] == "progress":
                P.set_job(step=data["value"], steps=data["max"])
            elif msg["type"] == "execution_error":
                raise RenderError(f"{data.get('node_type')}: {data.get('exception_message')}")
            elif msg["type"] == "execution_success":
                break
    except (websocket.WebSocketConnectionClosedException, ConnectionError, urllib.error.URLError):
        P.check()  # a cutoff explains it
        raise RenderError(f"ComfyUI stopped unexpectedly during {node}; see run/comfyui.log") from None
    finally:
        ws.close()
    files = []
    for _ in range(20):  # history is written just after the finish message
        hist = call(f"/history/{pid}").get(pid)
        if hist:
            break
        time.sleep(0.25)
    for out in (hist or {}).get("outputs", {}).values():
        for items in out.values():
            for f in items if isinstance(items, list) else []:
                if isinstance(f, dict) and f.get("type") == "output":
                    files.append(COMFY / "output" / f["subfolder"] / f["filename"])
    if not files:
        raise RenderError("The workflow finished without an output file")
    return {"files": files, "seconds": round(time.time() - started, 1), "peak": peak, "marks": marks}


def job(name: str) -> None:
    """Make this Python process visible to the dashboard and stoppable by it."""
    P.check()
    if any(n == "Studio job" and p.pid not in (os.getpid(), os.getppid()) for p, n in P.registered()):
        raise P.Blocked("Another studio job is already running")
    P.register(os.getpid(), "Studio job")
    P.set_job(state="running", name=name, started=time.time(), stage="starting", shot=None, shots=None,
              step=None, steps=None)
