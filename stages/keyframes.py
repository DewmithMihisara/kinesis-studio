"""Keyframe stage: draw several opening pictures per shot from the character references.

Usage: python -m stages.keyframes episode_01 [--shot s01] [--options 4] [--force]
"""
import argparse
import os
import shutil
import subprocess
import sys

from lib import comfy, graphs
from lib import manifest as M
from lib import process as P

SIZE = (1248, 720)  # same shape as the 832x480 video, so nothing is cropped or stretched
FONT = "C\\:/Windows/Fonts/segoeuib.ttf"


def ref_path(character, ref):
    home = P.ROOT / "assets" / "characters" / character
    for folder in ("refs", "expressions"):
        if (home / folder / f"{ref}.png").exists():
            return home / folder / f"{ref}.png"
    raise SystemExit(f"{character} has no reference called {ref}")


def contact_sheet(ep, out, options):
    rows, args, chain = len(ep["shots"]), [], []
    for r, shot in enumerate(ep["shots"]):
        for c in range(options):
            i = r * options + c
            args += ["-i", str(out / f"{shot['id']}_{c + 1}.png")]
            chain.append(f"[{i}]scale=624:360,drawtext=fontfile='{FONT}':text='{shot['id'].upper()}  option {c + 1}':x=10:y=8"
                         f":fontsize=26:fontcolor=black:box=1:boxcolor=white@0.85:boxborderw=8[v{i}]")
    n = rows * options
    cols = 2  # two across keeps each picture large enough to judge
    grid = "|".join(f"{(i % cols) * 624}_{(i // cols) * 360}" for i in range(n))
    chain.append("".join(f"[v{i}]" for i in range(n)) + f"xstack=inputs={n}:layout={grid}")
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args, "-filter_complex", ";".join(chain), "-frames:v", "1",
                    str(out / "contact_sheet.png")], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--shot")
    ap.add_argument("--options", type=int, default=4)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    ep = M.load(a.episode)
    style = P.read_json(P.ROOT / "config" / "style.json")["scene"]
    out = M.folder(a.episode) / "keyframes"
    out.mkdir(exist_ok=True)
    P.save_command([sys.executable, "-m", "stages.keyframes", *[x for x in sys.argv[1:] if x != "--force"]])
    comfy.job(f"Keyframes: {ep['title']}")
    try:
        comfy.start()
        for number, shot in enumerate(ep["shots"], 1):
            if a.shot and shot["id"] != a.shot:
                continue
            P.set_job(shot=number, shots=len(ep["shots"]))
            refs, names, who = [], [], []
            for role in shot["characters"]:
                name = ep["characters"][role]
                who.append(P.read_json(P.ROOT / "assets" / "characters" / name / "character.json")["description"])
                for ref in shot["refs"]:
                    path = ref_path(name, ref)
                    refs.append(path)
                    names.append(f"{name}_{ref}.png")
                    shutil.copy(path, comfy.COMFY / "input" / names[-1])
            prompt = (f"{shot['keyframe_prompt']}. The courier is the exact same character as in the reference images, with the "
                      f"same face, hair, outfit and colours: {'; '.join(who)}. Replace the plain studio background with the "
                      f"scene described. {style}")
            for option in range(1, a.options + 1):
                dest, seed = out / f"{shot['id']}_{option}.png", shot["seeds"][0] * 10 + option
                key = M.fingerprint("klein-9b-q4", prompt, seed, SIZE, files=refs)
                if M.current(dest, key) and not a.force:
                    continue
                r = comfy.run(graphs.klein(prompt, seed, *SIZE, refs=names, prefix=f"studio/{a.episode}_{shot['id']}"))
                tmp = dest.with_suffix(".tmp")
                shutil.copy(r["files"][0], tmp)
                tmp.replace(dest)
                M.mark(dest, key)
                P.log(f"{shot['id']} option {option}: {r['seconds']} s")
            if P.stop_after_shot():
                P.set_stop_after_shot(False)
                P.set_job(state="paused")
                return
        comfy.free()
        if not a.shot or all((out / f"{s['id']}_{a.options}.png").exists() for s in ep["shots"]):
            contact_sheet(ep, out, a.options)
        P.set_job(state="finished")
        P.log("Keyframe contact sheet ready")
    except (P.Blocked, comfy.RenderError) as e:
        P.set_job(state="stopped" if isinstance(e, P.Blocked) else "failed")
        P.log(str(e))
        sys.exit(1)
    finally:
        P.unregister(os.getpid())


if __name__ == "__main__":
    main()
