"""Pilot step 2: make one still, then one Wan clip from it, and record time and peak memory.

Usage: speed_test.py image | video [frames]
"""
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import comfy, graphs
from lib import process as P

STILL = "speed_test.png"
kind = sys.argv[1]
P.save_command([sys.executable, *sys.argv])
comfy.job(f"Speed test ({kind})")
try:
    comfy.start()
    if kind == "image":
        g = graphs.klein("Painterly 3D animated film still, bold brush strokes and halftone shading. A young courier in a "
                         "mustard raincoat stands on a wet rooftop at dusk, neon city behind, looking over the skyline, "
                         "medium wide shot.", 7, 1280, 736, prefix="studio/speed_still")
    else:
        g = graphs.wan_i2v(STILL, "The courier turns their head toward the camera, raincoat and hair moving in the wind, "
                           "neon signs flicker, slow push-in, painterly animated film.", 7,
                           int(sys.argv[2]) if len(sys.argv) > 2 else 81, prefix="studio/speed_clip")
    r = comfy.run(g)
    if kind == "image":
        shutil.copy(r["files"][0], comfy.COMFY / "input" / STILL)
    comfy.free()
    P.set_job(state="finished")
    P.log(f"Speed test {kind}: {r['seconds']} s, peak {r['peak']}")
    r["files"] = [str(f) for f in r["files"]]
    with open(P.RUN / "speed_test.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": time.strftime("%F %T"), "kind": kind, **r}) + "\n")
    print(json.dumps(r))
except (P.Blocked, comfy.RenderError) as e:
    P.set_job(state="stopped" if isinstance(e, P.Blocked) else "failed")
    P.log(str(e))
    sys.exit(1)
finally:
    import os
    P.unregister(os.getpid())
