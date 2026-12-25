"""The job queue. It is saved on disk, runs one job at a time, and waits for the PC to be ready before each one."""
import importlib
import sys
import threading
import time
import uuid

from lib import process as P
from studio import timing
from studio.store import Problem

TYPES = ("practice", "voice", "sheet", "sound", "lines", "places", "views", "pictures", "clips", "effects", "final")
HELD = ("stopped", "paused")
HISTORY = 30
IDLE_CLOSE = 300  # close ComfyUI after this many quiet seconds, to give its memory back


def module(job_type):
    if job_type not in TYPES:
        raise Problem("Unknown kind of job")
    return importlib.import_module(f"studio.jobs.{job_type}")


def job_file(job_id):
    return P.RUN / "jobs" / f"{job_id}.json"


def studio_memory():
    """Memory already held by the studio's own programs, which the next job can reuse."""
    total = 0
    for proc, _ in P.registered():
        try:
            total += sum(p.memory_info().private for p in [proc, *proc.children(recursive=True)])
        except Exception:
            continue
    return total / 1024 ** 3


def preflight(job_type, now, limits):
    """("ok" | "close" | "no", message). Compares what the job needs with what the PC has free."""
    if not now or not now.get("gpu"):
        return "no", "There are no graphics card readings yet, so nothing can be started safely."
    if now.get("overall") == "danger":
        return "no", now["notes"][0]["text"] + ". " + now["notes"][0]["advice"]
    need = timing.memory_gb(job_type)
    if need is None:
        return "close", "This kind of job has never run here, so its memory use is not known yet."
    base = now["commit_used"] - studio_memory()
    percent = 100 * (base + need) / now["commit_total"]
    if percent >= limits["commit_percent"]["cutoff"]:
        over = base + need - now["commit_total"] * limits["commit_percent"]["warn"] / 100
        return "no", (f"This needs about {need:.0f} GB of memory and other programs are using {base:.0f} GB. "
                      f"Close programs to free about {over:.0f} GB, then try again.")
    if percent >= limits["commit_percent"]["warn"]:
        return "close", (f"Memory would reach about {percent:.0f}%. It should fit, but closing other programs first is safer.")
    return "ok", ""


class Queue:
    def __init__(self, monitor, cutoff):
        self.monitor, self.cutoff = monitor, cutoff
        self.lock = threading.RLock()
        self.child = None
        self.note = ""
        self.quiet_since = time.time()
        self.jobs = P.read_json(P.RUN / "queue.json", []) or []
        for job in self.jobs:  # the studio was closed while this was running
            if job["state"] == "running":
                job["state"] = "stopped"
        self._save()

    def _save(self):
        done = [j for j in self.jobs if j["state"] in ("done", "failed")]
        for old in done[:-HISTORY]:
            self.jobs.remove(old)
            job_file(old["id"]).unlink(missing_ok=True)
        P.write_json(P.RUN / "queue.json", self.jobs)

    def add(self, job_type, params, confirmed=False):
        mod = module(job_type)
        units = mod.plan(params)
        if not units:
            raise Problem("Everything here is already made.")
        level, message = preflight(job_type, self.monitor.latest, self.monitor.config)
        if level == "no":
            raise Problem(message)
        if level == "close" and not confirmed:
            return {"confirm": message}
        with self.lock:
            same = [j for j in self.jobs if j["state"] in ("waiting", "running", *HELD)
                    and j["type"] == job_type and j["params"] == params]
            if same:
                raise Problem("This is already in the queue.")
            job = {"id": uuid.uuid4().hex[:10], "type": job_type, "title": mod.title(params), "params": params,
                   "state": "waiting", "created": time.time(), "units": units,
                   "estimate": timing.estimate(job_type, units)}
            self.jobs.append(job)
            self._save()
        return {"job": job}

    def cancel(self, job_id):
        with self.lock:
            job = next((j for j in self.jobs if j["id"] == job_id), None)
            if not job:
                raise Problem("That job does not exist")
            if job["state"] == "running":
                raise Problem("This job is running. Use Stop after this shot, or EMERGENCY STOP.")
            self.jobs.remove(job)
            job_file(job_id).unlink(missing_ok=True)
            self._save()

    def resume(self):
        if self.cutoff.state["phase"] == "stopping" or P.registered() and P.blocked():
            raise Problem("Still stopping. Try again in a few seconds.")
        if self.monitor.latest.get("overall") == "danger":
            raise Problem(self.monitor.latest["notes"][0]["text"] + ". Wait until this is back to normal.")
        with self.lock:
            P.unblock()
            self.cutoff.state = {"phase": "idle"}
            held = [j for j in self.jobs if j["state"] in HELD]
            for job in held:
                job["state"] = "waiting"
            waiting = [j for j in self.jobs if j not in held]
            self.jobs = [j for j in waiting if j["state"] in ("done", "failed")] + held + \
                        [j for j in waiting if j["state"] not in ("done", "failed")]
            self._save()

    def busy_with(self, **match):
        """Jobs, not finished, whose parameters match. Used to refuse edits and deletes under a running job."""
        return [j for j in self.jobs if j["state"] in ("waiting", "running", *HELD)
                and all(j["params"].get(k) == v for k, v in match.items())]

    def step(self):
        with self.lock:
            running = next((j for j in self.jobs if j["state"] == "running"), None)
            if running:
                self.quiet_since = time.time()
                if self.child is None or self.child.poll() is None:
                    return
                self._finish(running)
            self.note = ""
            if P.blocked() or any(j["state"] in HELD for j in self.jobs):
                return
            job = next((j for j in self.jobs if j["state"] == "waiting"), None)
            if not job:
                self._close_idle()
                return
            now = self.monitor.latest
            others = [n for _, n in P.registered() if n != "ComfyUI"]
            if others:
                self.note = "Waiting for another studio program to finish"
                return
            cool = self.monitor.config["cool_before_next_c"]
            if now.get("gpu") and now["gpu"]["temp"] >= cool:
                self.note = f"Letting the graphics card cool to {cool}°C first"
                return
            level, message = preflight(job["type"], now, self.monitor.config)
            if level == "no":
                self.note = message
                return
            self._launch(job)

    def _launch(self, job):
        try:
            job["units"] = module(job["type"]).plan(job["params"])
            job["estimate"] = timing.estimate(job["type"], job["units"])
            job.update(state="running", started=time.time(), finished=None, error=None)
            P.write_json(job_file(job["id"]), {"done": 0, "state": "running"})
            self._save()
            with open(P.RUN / "job.log", "w", encoding="utf-8") as log:
                self.child = P.launch([sys.executable, "-m", "studio.run", job["id"]], "Studio job", cwd=P.ROOT,
                                      stdout=log, stderr=log)
        except P.Blocked:
            job["state"] = "waiting"
            self._save()
        except Exception as e:
            job.update(state="failed", error=str(e), finished=time.time())
            self._save()

    def _finish(self, job):
        result = P.read_json(job_file(job["id"]), {}) or {}
        state = result.get("state", "failed")
        if P.blocked():
            state = "stopped" if state != "done" else state
        elif state == "running":  # it ended without saying why
            state, result["error"] = "failed", "The job closed unexpectedly. Details are in run/job.log."
        job.update(state=state, error=result.get("error"), finished=time.time(), done=result.get("done", 0),
                   peak=result.get("peak"))
        self.child = None
        self._save()

    def _close_idle(self):
        if any(name != "ComfyUI" for _, name in P.registered()):  # a script outside the queue is using it
            self.quiet_since = time.time()
        if time.time() - self.quiet_since > IDLE_CLOSE:
            for proc, name in P.registered():
                if name == "ComfyUI":
                    P.log("Closing ComfyUI, which has been idle")
                    P.kill_tree(proc)
            self.quiet_since = time.time()

    def view(self):
        """The queue for the page, with the time used and left for each job."""
        now, out, ahead = time.time(), [], 0
        with self.lock:
            jobs = [dict(j) for j in self.jobs]
        for j in jobs:
            if j["state"] == "running":
                live = P.read_json(job_file(j["id"]), {}) or {}
                times = [timing.unit_seconds(k, s) for k, s in j["units"]]
                done = min(live.get("done", 0), len(times))
                j["elapsed"] = now - j["started"]
                j["done"], j["peak"] = done, live.get("peak")
                if None not in times:
                    if done == 0 and not live.get("unit_at"):
                        left = max(0, timing.start_seconds(j["type"]) - j["elapsed"]) + sum(times)
                    else:
                        current = now - live.get("unit_at", now) if done < len(times) else 0
                        left = max(0, (times[done] if done < len(times) else 0) - current) + sum(times[done + 1:])
                        j["late"] = done < len(times) and current > times[done] * 1.25
                    j["left"] = left
                    ahead += left
                else:
                    ahead = None if ahead is None else ahead
                j["step"] = P.get_job()
            elif j["state"] == "waiting" and ahead is not None:
                ahead = ahead + j["estimate"] if j["estimate"] is not None else None
            if j["state"] in ("done", "failed") and j.get("started"):
                j["took"] = j["finished"] - j["started"]
            j.pop("units", None)
            out.append(j)
        return {"jobs": out, "left": ahead, "note": self.note, "held": any(j["state"] in HELD for j in jobs)}
