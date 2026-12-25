"""Pilot step 3b: draw a chosen character's views and expressions from its approved image.

Usage: character_sheet.py <name> [item to redraw ...] [--seed N]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import comfy, graphs
from lib import process as P

ap = argparse.ArgumentParser()
ap.add_argument("name")
ap.add_argument("redo", nargs="*")
ap.add_argument("--seed", type=int, default=200)
a = ap.parse_args()
home = P.ROOT / "assets" / "characters" / a.name
char = json.loads((home / "character.json").read_text(encoding="utf-8"))
KEEP = (f"Keep exactly the same character, face, hairstyle, outfit, colours and painterly inked art style as the "
        f"reference image: {char['description']}. Plain light grey studio background, no text.")
jobs = [("refs", k, f"{v}. {KEEP}", (832, 1216)) for k, v in char["refs"].items()]
jobs += [("expressions", k, f"Close-up head and shoulders portrait of the same character facing the camera, {v}. {KEEP}",
          (1024, 1024)) for k, v in char["expressions"].items()]
unknown = set(a.redo) - {k for _, k, _, _ in jobs}
if unknown:
    sys.exit(f"Unknown item: {', '.join(unknown)}")

P.save_command([sys.executable, *sys.argv])
comfy.job(f"Character sheet: {a.name}")
try:
    comfy.start()
    master = f"{a.name}_master.png"
    shutil.copy(home / "refs" / "three_quarter.png", comfy.COMFY / "input" / master)
    for i, (folder, key, prompt, (w, h)) in enumerate(jobs, 1):
        P.set_job(shot=i, shots=len(jobs))
        dest = home / folder / f"{key}.png"
        if dest.exists() and key not in a.redo:
            continue
        r = comfy.run(graphs.klein(prompt, a.seed + i, w, h, refs=[master], prefix=f"studio/{a.name}_{key}"))
        tmp = dest.with_suffix(".tmp")
        shutil.copy(r["files"][0], tmp)
        tmp.replace(dest)
        P.log(f"{a.name} {key}: {r['seconds']} s")
        if P.stop_after_shot():
            P.set_stop_after_shot(False)
            P.set_job(state="paused")
            sys.exit(0)
    comfy.free()
    views = [home / "refs" / f"{k}.png" for k in ("front", "three_quarter", "side", "back")]
    faces = [home / "expressions" / f"{k}.png" for k in char["expressions"]]
    args = [x for p in views + faces for x in ("-i", str(p))]
    n = len(views)
    chain = ";".join(f"[{i}]scale=480:{702 if i < n else 480}[v{i}]" for i in range(n + len(faces))) + ";"
    chain += "".join(f"[v{i}]" for i in range(n)) + f"hstack={n}[top];"
    chain += "".join(f"[v{i}]" for i in range(n, n + len(faces))) + f"hstack={len(faces)}[low];[top][low]vstack"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args, "-filter_complex", chain, "-frames:v", "1",
                    str(home / "sheet.png")], check=True)
    P.set_job(state="finished")
    P.log("Character sheet ready")
except (P.Blocked, comfy.RenderError) as e:
    P.set_job(state="stopped" if isinstance(e, P.Blocked) else "failed")
    P.log(str(e))
    sys.exit(1)
finally:
    P.unregister(os.getpid())
