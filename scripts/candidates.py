"""Pilot step 3: draw each character candidate and build a numbered contact sheet."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import comfy, graphs
from lib import process as P

SRC = P.ROOT / "assets" / "characters" / "candidates.json"
OUT = P.ROOT / "assets" / "characters" / "candidates"
FONT = "C\\:/Windows/Fonts/segoeuib.ttf"
people = json.loads(SRC.read_text(encoding="utf-8"))
style = json.loads((P.ROOT / "config" / "style.json").read_text(encoding="utf-8"))
OUT.mkdir(exist_ok=True)
P.save_command([sys.executable, *sys.argv])
comfy.job("Character designs")
try:
    comfy.start()
    for i, (key, who) in enumerate(people.items(), 1):
        P.set_job(shot=i, shots=len(people))
        dest = OUT / f"{key}.png"
        if dest.exists():
            continue
        r = comfy.run(graphs.klein(f"{style['style']}. {who}. {style['sheet']}.", 100 + i, 832, 1216,
                                   prefix=f"studio/candidate_{key}"))
        tmp = dest.with_suffix(".tmp")
        shutil.copy(r["files"][0], tmp)
        tmp.replace(dest)
        P.log(f"Candidate {key}: {r['seconds']} s")
        if P.stop_after_shot():
            P.set_stop_after_shot(False)
            P.set_job(state="paused")
            sys.exit(0)
    keys = list(people)
    args = [a for k in keys for a in ("-i", str(OUT / f"{k}.png"))]
    lab = ";".join(f"[{i}]scale=480:-2,drawtext=fontfile='{FONT}':text='{k}':x=16:y=10:fontsize=52:fontcolor=black"
                   f":box=1:boxcolor=white@0.85:boxborderw=12[v{i}]" for i, k in enumerate(keys))
    grid = "|".join(f"{(i % 4) * 480}_{(i // 4) * 702}" for i in range(len(keys)))
    chain = lab + ";" + "".join(f"[v{i}]" for i in range(len(keys))) + f"xstack=inputs={len(keys)}:layout={grid}"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args, "-filter_complex", chain, "-frames:v", "1",
                    str(OUT / "contact_sheet.png")], check=True)
    comfy.free()
    P.set_job(state="finished")
    P.log("Character contact sheet ready")
except (P.Blocked, comfy.RenderError) as e:
    P.set_job(state="stopped" if isinstance(e, P.Blocked) else "failed")
    P.log(str(e))
    sys.exit(1)
finally:
    P.unregister(os.getpid())
