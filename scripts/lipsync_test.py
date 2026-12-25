"""Lip-sync trial: the courier says a short line, then a longer one that needs two joined windows.

Usage: python scripts/lipsync_test.py prepare | render [short|long]
"""
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import comfy, graphs
from lib import process as P
from studio.jobs.clips import TALK_ARGS, steady
from stages.voice import MODELS, PYTHON, TRIM, heard, seconds

OUT = P.ROOT / "work" / "lipsync_test"
REFS = P.ROOT / "assets" / "characters" / "courier"
LINES = {"short": "I found it. The letter was here all along.",
         "long": "Listen to me. If we open this letter tonight, the whole city will remember everything it tried to forget."}
LEAD = 0.3
PROMPT = ("A young woman courier talks to the camera with clear, natural mouth movement and small head movement. "
          "The camera stays still. Painterly 3D animated film, consistent character design.")


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    whisper = OUT / "ggml-base.en.bin"
    if not whisper.exists():
        os.link(MODELS / "whisper" / "ggml-base.en.bin", whisper)
    comfy.stop()
    items = [{"text": t, "seed": 1002, "out": str(OUT / f"{k}.raw.wav")} for k, t in LINES.items()]
    P.write_json(P.RUN / "voice_job.json", {"model_dir": str(MODELS / "chatterbox"), "voice_ref": None,
                                            "exaggeration": 0.5, "cfg_weight": 0.4, "items": items})
    with open(P.RUN / "voice.log", "w", encoding="utf-8") as log:
        child = P.launch([PYTHON, "stages/voice_worker.py", P.RUN / "voice_job.json"], "Voice", cwd=P.ROOT, stdout=log,
                         stderr=subprocess.STDOUT)
        while child.poll() is None:
            P.check()
            time.sleep(0.5)
    if child.returncode:
        raise SystemExit("Voice failed; see run/voice.log")
    for k in LINES:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(OUT / f"{k}.raw.wav"), "-af", TRIM,
                        str(OUT / f"{k}.wav")], check=True)
        print(k, round(seconds(OUT / f"{k}.wav"), 2), "s:", heard(OUT / f"{k}.wav"), flush=True)
    comfy.start()
    names = []
    for folder, ref in (("expressions", "neutral"), ("refs", "three_quarter")):
        names.append(f"courier_{ref}.png")
        shutil.copy(REFS / folder / f"{ref}.png", comfy.COMFY / "input" / names[-1])
    about = json.loads((REFS / "character.json").read_text(encoding="utf-8"))["description"]
    style = json.loads((P.ROOT / "config" / "style.json").read_text(encoding="utf-8"))["scene"]
    r = comfy.run(graphs.klein(
        "Close-up, head and shoulders. The courier faces the camera on a rooftop at dusk, mouth closed, face clearly lit, "
        f"blurred city lights behind. The exact same character as in the reference images: {about}. {style}",
        4101, 1248, 720, refs=names, prefix="studio/lipsync_still"))
    shutil.copy(r["files"][0], OUT / "still.png")
    comfy.free()
    print("still", r["seconds"], "s")


def render(which):
    # Locked memory off, and every helper model is let go after use: the lip-sync part and the video model barely fit together.
    comfy.start(TALK_ARGS)
    voice, driver = OUT / f"{which}.wav", OUT / f"{which}.driver.wav"
    length = LEAD + seconds(voice) + 0.4
    # The picture is driven by the same audio, with the same lead-in, that goes into the finished file.
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(voice), "-af",
                    f"adelay={round(LEAD * 1000)}:all=1,apad=whole_dur={length + 1}", str(driver)], check=True)
    shutil.copy(driver, comfy.COMFY / "input" / "lipsync_test.wav")
    shutil.copy(OUT / "still.png", comfy.COMFY / "input" / "lipsync_test.png")
    frames = math.ceil(length * graphs.TALK_FPS)
    r = comfy.run(graphs.lipsync("lipsync_test.png", "lipsync_test.wav", PROMPT, 501, frames, prefix="studio/lipsync_test"))
    clip = next(f for f in r["files"] if f.suffix == ".mp4")
    dest, fixed = OUT / f"{which}.mp4", OUT / f"{which}.fixed.mp4"
    steady(clip, fixed)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(fixed), "-i", str(driver), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(dest)], check=True)
    line = {"which": which, "frames": frames, "windows": graphs.talk_windows(frames),
            **{k: r[k] for k in ("seconds", "peak", "marks")}}
    print(json.dumps(line), flush=True)
    comfy.free()


comfy.job("Lip-sync test")
try:
    if sys.argv[1] == "prepare":
        prepare()
    else:
        for name in sys.argv[2:] or LINES:
            render(name)
    P.set_job(state="finished")
except BaseException as e:
    P.set_job(state="stopped" if isinstance(e, P.Blocked) else "failed")
    P.log(f"Lip-sync test: {e}")
    raise
finally:
    P.unregister(os.getpid())
