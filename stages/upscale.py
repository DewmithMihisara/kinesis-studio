"""Upscale stage: chosen takes to 1080p at 24 fps.  Usage: python -m stages.upscale episode_01 [--shot s01]"""
import argparse
import os
import shutil
import sys

from lib import comfy, graphs
from lib import manifest as M
from lib import process as P


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--shot")
    a = ap.parse_args()
    ep, home = M.load(a.episode), M.folder(a.episode)
    out = home / "upscaled"
    out.mkdir(exist_ok=True)
    P.save_command([sys.executable, "-m", "stages.upscale", *sys.argv[1:]])
    comfy.job(f"Upscale: {ep['title']}")
    try:
        comfy.start()
        for number, shot in enumerate(ep["shots"], 1):
            if a.shot and shot["id"] != a.shot:
                continue
            P.set_job(shot=number, shots=len(ep["shots"]))
            take = shot["selected"].get("take")
            if not take:
                raise comfy.RenderError(f"{shot['id']} has no chosen take yet")
            src, dest = home / "clips" / f"{shot['id']}_take{take}.mp4", out / f"{shot['id']}.mp4"
            key = M.fingerprint("rife4.26x3-animevideov3-1080p24", files=[src])
            if M.current(dest, key):
                continue
            name = f"{a.episode}_{shot['id']}_take{take}.mp4"
            shutil.copy(src, comfy.COMFY / "input" / name)
            r = comfy.run(graphs.finish(name, prefix=f"studio/{a.episode}_{shot['id']}_1080"))
            tmp = dest.with_suffix(".tmp")
            shutil.copy(next(f for f in r["files"] if f.suffix == ".mp4"), tmp)
            tmp.replace(dest)
            M.mark(dest, key)
            P.log(f"{shot['id']} upscaled in {r['seconds']} s, peak {r['peak']}")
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
