"""Sound stage: several effect tracks per shot, timed to the picture.

Usage: python -m stages.sfx episode_01 [--shot s02] [--options 3]
"""
import argparse
import os
import subprocess
import sys

from lib import comfy, graphs
from lib import manifest as M
from lib import process as P


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--shot")
    ap.add_argument("--options", type=int, default=3)
    a = ap.parse_args()
    ep, home = M.load(a.episode), M.folder(a.episode)
    out = home / "sfx"
    out.mkdir(exist_ok=True)
    P.save_command([sys.executable, "-m", "stages.sfx", *sys.argv[1:]])
    comfy.job(f"Sound effects: {ep['title']}")
    try:
        comfy.start()
        for number, shot in enumerate(ep["shots"], 1):
            if a.shot and shot["id"] != a.shot:
                continue
            P.set_job(shot=number, shots=len(ep["shots"]))
            src = home / "clips" / f"{shot['id']}_take{shot['selected']['take']}.mp4"
            length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                           str(src)], check=True, capture_output=True, text=True).stdout)
            duration = round(length + 0.2, 2)  # a little extra so the end can be faded
            name = f"{a.episode}_{shot['id']}_25fps.mp4"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf",
                            "tpad=stop_mode=clone:stop_duration=1,fps=25,scale=416:-2", "-an", "-crf", "16",
                            str(comfy.COMFY / "input" / name)], check=True)
            for option in range(1, a.options + 1):
                dest, seed = out / f"{shot['id']}_{option}.wav", shot["seeds"][0] * 10 + option
                key = M.fingerprint("mmaudio-large-v2", shot["sfx"]["prompt"], seed, duration, files=[src])
                if M.current(dest, key):
                    continue
                r = comfy.run(graphs.foley(name, shot["sfx"]["prompt"], seed, duration,
                                           prefix=f"studio/{a.episode}_{shot['id']}_sfx"))
                tmp = dest.with_name(dest.stem + ".tmp.wav")
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(r["files"][0]), "-ar", "48000", str(tmp)],
                               check=True)
                tmp.replace(dest)
                M.mark(dest, key)
                P.log(f"{shot['id']} sound option {option}: {r['seconds']} s, peak {r['peak']}")
        comfy.free()
        P.set_job(state="finished")
    except (P.Blocked, comfy.RenderError) as e:
        P.set_job(state="stopped" if isinstance(e, P.Blocked) else "failed")
        P.log(str(e))
        sys.exit(1)
    finally:
        P.unregister(os.getpid())


if __name__ == "__main__":
    main()
