"""Local dashboard. Start with start_dashboard.bat, then open http://127.0.0.1:8500"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from dashboard.cutoff import Cutoff
from dashboard.monitor import Monitor
from lib import process as P

PORT = int(os.environ.get("STUDIO_PORT", 8500))
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def memory_now():
    s = monitor.latest
    return {"ram": s.get("ram_used"), "vram": (s.get("gpu") or {}).get("vram_used")}


def on_trip(reason):
    # Only act when a studio job exists; otherwise there is nothing to stop.
    if P.registered() and cutoff.state["phase"] != "stopping":
        cutoff.fire("Automatic: " + reason)


monitor = Monitor(on_trip)
cutoff = Cutoff(memory_now, monitor.config["grace_seconds"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    # Stops other websites open in the browser from pressing these buttons.
    if request.headers.get("host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
        return JSONResponse({"detail": "Local access only"}, 403)
    if request.method != "GET" and request.headers.get("x-studio") != "1":
        return JSONResponse({"detail": "Missing header"}, 403)
    return await call_next(request)


@app.get("/")
def page():
    return FileResponse(Path(__file__).with_name("index.html"), headers={"Cache-Control": "no-store"})


@app.get("/api/status")
def status(history: bool = False):
    procs = P.registered()
    return {
        "now": monitor.latest, "limits": monitor.config,
        "history": list(monitor.history) if history else None,
        "job": P.get_job(), "running": [n for _, n in procs],
        "blocked": P.blocked(), "stop_after_shot": P.stop_after_shot(),
        "cutoff": cutoff.state, "can_resume": bool(P.last_command()), "log": P.log_tail(),
    }


@app.post("/api/cutoff")
def press_cutoff():
    cutoff.fire("You pressed CUTOFF")
    return {"ok": True}


@app.post("/api/stop-after-shot")
def press_stop_after(on: bool = True):
    P.set_stop_after_shot(on)
    return {"ok": True}


@app.post("/api/auto")
def set_auto(on: bool):
    monitor.set_auto(on)
    return {"ok": True}


def start(args):
    if cutoff.state["phase"] == "stopping":
        raise HTTPException(409, "Still stopping")
    if P.registered():
        raise HTTPException(409, "Something is already running")
    if monitor.config["auto_cutoff"] and monitor.latest.get("overall") == "danger":
        raise HTTPException(409, "A reading is still in the danger zone")
    P.unblock()
    cutoff.state = {"phase": "idle"}
    try:
        P.launch(args, "Studio job", cwd=P.ROOT)
    except P.Blocked as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@app.post("/api/resume")
def resume():
    args = P.last_command()
    if not args:
        raise HTTPException(409, "There is no earlier job to resume")
    return start(args)


@app.post("/api/test-job")
def test_job():
    return start([sys.executable, "-m", "dashboard.dummy_job"])


if __name__ == "__main__":
    monitor.start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
