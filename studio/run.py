"""Runs one queued job in its own process: python -m studio.run <job id>. Started by the queue only."""
import os
import sys
import threading
import time
import traceback
from contextlib import contextmanager

from lib import comfy
from lib import process as P
from studio import timing
from studio.queue import job_file, module


class Paused(Exception):
    """Stopped after the current item, as asked."""


class Context:
    """What a job uses to report progress."""

    def __init__(self, job_id):
        self.path = job_file(job_id)
        self.live = {"done": 0, "state": "running", "peak": {}}
        self.spent = 0.0

    def save(self, **fields):
        self.live.update(fields)
        P.write_json(self.path, self.live)

    def at(self, number, total, label):
        P.set_job(shot=number, shots=total, label=label, step=None, steps=None)

    @contextmanager
    def unit(self, kind, size=1):
        """One timed piece of work from the plan. Afterwards is the safe place to pause."""
        P.check()
        began = time.monotonic()
        self.save(unit_at=time.time())
        yield
        seconds = time.monotonic() - began
        self.spent += seconds
        timing.record_unit(kind, size, seconds)
        self.save(done=self.live["done"] + 1, unit_at=time.time())
        if P.stop_after_shot():
            P.set_stop_after_shot(False)
            raise Paused()

    def watch(self):
        """Keep the highest readings of the whole job, for the page and for the next check before starting."""
        while True:
            now = comfy.readings()
            if now and now.get("gpu"):
                for key, value in (("vram", now["gpu"]["vram_used"]), ("ram", now["ram_used"]),
                                   ("commit", now["commit_used"]), ("temp", now["gpu"]["temp"])):
                    self.live["peak"][key] = round(max(value, self.live["peak"].get(key, 0)), 1)
            time.sleep(1)


def main(job_id):
    job = next(j for j in P.read_json(P.RUN / "queue.json", []) if j["id"] == job_id)
    ctx, began = Context(job_id), time.monotonic()
    now = comfy.readings() or {}
    from studio.queue import studio_memory
    base = now["commit_used"] - studio_memory() if now else None
    threading.Thread(target=ctx.watch, daemon=True).start()
    try:
        P.check()
        P.set_job(state="running", name=job["title"], started=time.time(), stage="starting", shot=None, shots=None,
                  step=None, steps=None, label=None)
        module(job["type"]).run(job["params"], ctx)
        ctx.save(state="done")
        P.set_job(state="finished")
        peak = ctx.live["peak"].get("commit")
        timing.record_job(job["type"], time.monotonic() - began - ctx.spent,
                          peak - base if peak and base is not None else None)
        P.log(f"Finished: {job['title']}")
    except Paused:
        ctx.save(state="paused")
        P.set_job(state="paused")
        P.log("Stopped after this item, as you asked")
    except P.Blocked as e:
        ctx.save(state="stopped")
        P.set_job(state="stopped")
        P.log(str(e))
    except BaseException as e:
        traceback.print_exc()
        state = "stopped" if P.blocked() else "failed"
        ctx.save(state=state, error=str(e) or type(e).__name__)
        P.set_job(state=state)
        P.log(f"Failed: {job['title']}: {e}")
    finally:
        try:
            comfy.tidy()
        finally:
            P.unregister(os.getpid())


if __name__ == "__main__":
    main(sys.argv[1])
