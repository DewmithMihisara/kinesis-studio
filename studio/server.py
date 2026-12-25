"""The studio app. Start with start_studio.bat, then open http://127.0.0.1:8500"""
import os
import shutil
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from lib import process as P
from studio import library, store, stories, timing
from studio import queue as Q
from studio.cutoff import Cutoff
from studio.monitor import Monitor
from studio.store import Problem

PORT = int(os.environ.get("STUDIO_PORT", 8500))
WEB = Path(__file__).with_name("web")
MEDIA = {".png", ".jpg", ".wav", ".mp3", ".mp4", ".flac"}
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def memory_now():
    s = monitor.latest
    return {"ram": s.get("ram_used"), "vram": (s.get("gpu") or {}).get("vram_used")}


def on_trip(reason):
    # Only act when a studio job exists; otherwise there is nothing to stop.
    if P.registered() and cutoff.state["phase"] != "stopping":
        cutoff.fire("Automatic stop: " + reason)


monitor = Monitor(on_trip)
cutoff = Cutoff(memory_now, monitor.config["grace_seconds"])
queue = library.queue = stories.queue = Q.Queue(monitor, cutoff)
app.include_router(library.api)
app.include_router(stories.api)


@app.middleware("http")
async def local_only(request: Request, call_next):
    # Stops other websites open in the browser from reading this app or pressing its buttons.
    if request.headers.get("host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
        return JSONResponse({"detail": "Local access only"}, 403)
    if request.method != "GET" and request.headers.get("x-studio") != "1":
        return JSONResponse({"detail": "Missing header"}, 403)
    if request.headers.get("sec-fetch-site") == "cross-site" and request.url.path != "/":
        return JSONResponse({"detail": "Local access only"}, 403)
    response = await call_next(request)
    if not request.url.path.startswith("/media/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(Problem)
async def problem(_, e):
    return JSONResponse({"detail": str(e)}, 409)


@app.get("/")
def page():
    return FileResponse(WEB / "index.html")


@app.get("/web/{path:path}")
def web(path: str):
    real = (WEB / path).resolve()
    if not real.is_relative_to(WEB.resolve()) or not real.is_file():
        return JSONResponse({"detail": "Not found"}, 404)
    return FileResponse(real)


@app.get("/media/{kind}/{path:path}")
def media(kind: str, path: str):
    real = store.inside(store.root(kind) / path)
    if real.suffix.lower() not in MEDIA or not real.is_file():
        return JSONResponse({"detail": "Not found"}, 404)
    return FileResponse(real)


# --- system -------------------------------------------------------------------

@app.get("/api/status")
def status(history: bool = False):
    return {
        "now": monitor.latest, "limits": monitor.config, "history": list(monitor.history) if history else None,
        "running": [n for _, n in P.registered()], "blocked": P.blocked(), "stop_after_shot": P.stop_after_shot(),
        "cutoff": cutoff.state, "queue": queue.view(), "log": P.log_tail(),
    }


@app.post("/api/stop")
def emergency_stop():
    cutoff.fire("You pressed EMERGENCY STOP")
    return {"ok": True}


@app.post("/api/stop-after-shot")
def stop_after(on: bool = True):
    P.set_stop_after_shot(on)
    return {"ok": True}


@app.post("/api/resume")
def resume():
    queue.resume()
    return {"ok": True}


@app.get("/api/storage")
def storage():
    disk = shutil.disk_usage(store.DATA.anchor)
    return {"rows": store.storage(), "free": disk.free, "total": disk.total}


@app.post("/api/clear-cache")
def clear_cache():
    cache = P.ROOT / "tools" / "cache"
    if P.registered():
        raise Problem("Wait until nothing is running.")
    freed = 0
    # The Python installs in cache/python are in use by the tools, so they stay.
    for part in ("uv", "pip"):
        freed += store.size(cache / part)
        shutil.rmtree(cache / part, ignore_errors=True)
        freed -= store.size(cache / part)
    return {"freed": freed}


# --- jobs ---------------------------------------------------------------------

@app.post("/api/estimate")
def estimate(body: dict = Body(...)):
    units = Q.module(body["type"]).plan(body.get("params", {}))
    level, message = Q.preflight(body["type"], monitor.latest, monitor.config)
    return {"seconds": timing.estimate(body["type"], units), "items": len(units), "level": level, "message": message}


@app.post("/api/jobs")
def add_job(body: dict = Body(...)):
    return queue.add(body["type"], body.get("params", {}), body.get("confirmed") is True)


@app.delete("/api/jobs/{job_id}")
def cancel_job(job_id: str):
    queue.cancel(job_id)
    return {"ok": True}


def run_queue():
    while True:
        try:
            queue.step()
        except Exception as e:
            P.log(f"Queue problem: {e!r}")
        time.sleep(1)


def main():
    page_url = f"http://127.0.0.1:{PORT}"
    show = "--open" in sys.argv
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            print(f"The studio is already running at {page_url}")
            if show:
                webbrowser.open(page_url)
            return
    if not P.tie_children():
        P.log("Warning: programs started by the studio may stay open after it closes")
    if not store.root("voices").exists():
        store.create("voices", name="Studio narrator", builtin=True, exaggeration=0.45, cfg_weight=0.4, ready=False)
    monitor.start()
    threading.Thread(target=run_queue, daemon=True).start()
    print(f"Kinesis Studio is running at {page_url}\nKeep this window open while you use it. To close the studio, press Ctrl+C here.")
    if show:
        threading.Timer(1.5, webbrowser.open, [page_url]).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
