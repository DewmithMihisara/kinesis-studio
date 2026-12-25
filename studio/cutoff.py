"""Stops everything the studio started, and nothing else."""
import threading
import time
import urllib.request

from lib import process as P

COMFY = "http://127.0.0.1:8188/api"
SERVICE = "ComfyUI"


def _post(path: str, body: bytes = b"{}"):
    req = urllib.request.Request(COMFY + path, data=body, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=1.5).close()
    except Exception:
        pass  # it may be hung; the kill step does not depend on it


class Cutoff:
    def __init__(self, memory=lambda: {}, grace: float = 5):
        self.memory, self.grace = memory, grace
        self.lock = threading.Lock()
        self.state = {"phase": "idle"}

    def fire(self, reason: str) -> bool:
        """Block at once, then stop in the background. False if a cutoff is already running."""
        P.block(reason)
        if not self.lock.acquire(blocking=False):
            return False
        self.state = {"phase": "stopping", "reason": reason}
        threading.Thread(target=self._run, args=(reason,), daemon=True).start()
        return True

    def _run(self, reason):
        try:
            started, before = time.monotonic(), self.memory()
            P.log(f"CUTOFF: {reason}")
            procs = P.registered()
            if any(name == SERVICE for _, name in procs):
                threading.Thread(target=lambda: (_post("/queue", b'{"clear": true}'), _post("/interrupt")),
                                 daemon=True).start()
            # Jobs get a few seconds to leave by themselves. ComfyUI is then always closed,
            # because that is the only sure way to give its memory back.
            while time.monotonic() - started < self.grace:
                if not any(name != SERVICE for _, name in P.registered()):
                    break
                time.sleep(0.2)
            forced = []
            for _ in range(5):
                left = P.registered()
                if not left:
                    break
                for proc, name in left:
                    forced.append(name)
                    P.kill_tree(proc)
            left = [f"{name} (process {p.pid})" for p, name in P.registered()]
            time.sleep(1.5)  # let the readings catch up
            self.state = {
                "phase": "failed" if left else "stopped", "reason": reason, "still_running": left,
                "forced": sorted(set(forced)), "seconds": round(time.monotonic() - started, 1),
                "before": before, "after": self.memory(),
            }
            P.set_job(state="stopped")
            P.log(f"Still running: {', '.join(left)}" if left else "Stopped safely")
        except Exception as e:
            self.state = {"phase": "failed", "reason": reason, "still_running": [repr(e)]}
        finally:
            self.lock.release()
