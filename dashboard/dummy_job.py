"""Harmless practice job for trying the cutoff. Holds 1 GB of RAM and counts through fake shots.

--hang ignores the polite stop, to prove the forced stop works.
"""
import sys
import time

from lib import process as P

SHOTS, STEPS = 5, 12


def main():
    hang = "--hang" in sys.argv
    P.save_command([sys.executable, "-m", "dashboard.dummy_job", *sys.argv[1:]])
    done_file = P.RUN / "dummy_done.json"
    done = P.read_json(done_file, 0) or 0
    if done >= SHOTS:
        done = 0
    held = bytearray(1024 ** 3)
    held[::4096] = b"\x01" * len(held[::4096])
    P.set_job(state="running", name="Practice job", started=time.time(), stage="practice", shots=SHOTS)
    try:
        for shot in range(done + 1, SHOTS + 1):
            P.log(f"Practice shot {shot} started")
            for step in range(1, STEPS + 1):
                P.set_job(shot=shot, step=step, steps=STEPS)
                if not hang:
                    P.check()
                time.sleep(0.5)
            P.write_json(done_file, shot)
            P.log(f"Practice shot {shot} finished")
            if P.stop_after_shot():
                P.set_stop_after_shot(False)
                P.set_job(state="paused")
                P.log("Stopped after this shot, as requested")
                return
        P.set_job(state="finished")
    except P.Blocked as e:
        P.set_job(state="stopped")
        P.log(str(e))


if __name__ == "__main__":
    main()
