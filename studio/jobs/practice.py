"""Harmless practice job for trying the stop buttons. Holds 1 GB of RAM and counts through fake shots."""
import time

from lib import process as P

SHOTS, STEPS = 5, 12


def _done():
    return P.read_json(P.RUN / "practice_done.json", 0) or 0


def title(params):
    return "Practice job"


def plan(params):
    return [["practice", STEPS]] * (SHOTS - _done() % SHOTS)


def run(params, ctx):
    held = bytearray(1024 ** 3)
    held[::4096] = b"\x01" * len(held[::4096])
    for shot in range(_done() % SHOTS + 1, SHOTS + 1):
        ctx.at(shot, SHOTS, f"Practice shot {shot}")
        with ctx.unit("practice", STEPS):
            for step in range(1, STEPS + 1):
                P.set_job(stage="practice", step=step, steps=STEPS)
                if not params.get("hang"):
                    P.check()
                time.sleep(0.5)
            P.write_json(P.RUN / "practice_done.json", shot)
