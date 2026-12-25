"""Animate stage: turn each chosen keyframe into a clip as long as its narration.

Usage: python -m stages.animate episode_01 [--shot s01] [--take 1] [--force]
"""
import argparse
import os
import shutil
import sys

from lib import comfy, graphs
from lib import manifest as M
from lib import process as P

STYLE = "Painterly 3D animated film, consistent character design, smooth natural movement."


def shot_frames(ep_dir, shot):
    report = P.read_json(ep_dir / "audio" / "report.json") or []
    row = next((r for r in report if (r["shot"], r["take"]) == (shot["id"], shot["selected"]["voice"])), None)
    if not row:
        raise comfy.RenderError(f"{shot['id']} has no chosen voice take yet")
    return M.frames_for(row["seconds"] + shot.get("hold", 0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--shot")
    ap.add_argument("--take", type=int, default=1)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    ep, home = M.load(a.episode), M.folder(a.episode)
    out = home / "clips"
    out.mkdir(exist_ok=True)
    P.save_command([sys.executable, "-m", "stages.animate", *[x for x in sys.argv[1:] if x != "--force"]])
    comfy.job(f"Animate: {ep['title']}")
    try:
        comfy.start()
        for number, shot in enumerate(ep["shots"], 1):
            if a.shot and shot["id"] != a.shot:
                continue
            P.set_job(shot=number, shots=len(ep["shots"]))
            if not shot["selected"].get("keyframe"):
                raise comfy.RenderError(f"{shot['id']} has no chosen keyframe yet")
            still = home / "keyframes" / f"{shot['id']}_{shot['selected']['keyframe']}.png"
            frames, seed = shot_frames(home, shot), shot["seeds"][a.take - 1]
            motion = shot.get("take_prompts", {}).get(str(a.take), shot["motion_prompt"])
            prompt = f"{motion} {STYLE}"
            dest = out / f"{shot['id']}_take{a.take}.mp4"
            key = M.fingerprint("wan2.2-14b-q4ks-lightx2v1022", prompt, graphs.WAN_NEGATIVE, seed, frames, files=[still])
            if M.current(dest, key) and not a.force:
                P.log(f"{shot['id']} take {a.take}: already done")
                continue
            name = f"{a.episode}_{shot['id']}.png"
            shutil.copy(still, comfy.COMFY / "input" / name)
            for attempt in range(3):
                try:
                    r = comfy.run(graphs.wan_i2v(name, prompt, seed, frames, prefix=f"studio/{a.episode}_{shot['id']}"))
                    break
                except comfy.RenderError as e:
                    if attempt == 2:
                        raise
                    P.log(f"{shot['id']}: {e} Trying again with a fresh ComfyUI")
                    comfy.stop()
                    comfy.start()
            clip = next(f for f in r["files"] if f.suffix == ".mp4")
            tmp = dest.with_suffix(".tmp")
            shutil.copy(clip, tmp)
            tmp.replace(dest)
            M.mark(dest, key)
            P.log(f"{shot['id']} take {a.take}: {frames} frames in {r['seconds']} s, peak {r['peak']}")
            if P.stop_after_shot():
                P.set_stop_after_shot(False)
                P.set_job(state="paused")
                P.log("Stopped after this shot, as requested")
                return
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
