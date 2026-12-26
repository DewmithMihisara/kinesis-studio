"""Records spoken lines with Chatterbox. Each line can use a different voice."""
import subprocess
import time
from pathlib import Path

from lib import comfy
from lib import process as P
from studio import audio, store

MODELS = P.ROOT / "tools" / "voice-models" / "chatterbox"
PYTHON = P.ROOT / "tools" / "voice-env" / "Scripts" / "python.exe"


def reference(voice) -> Path | None:
    return None if voice.get("builtin") else store.folder("voices", voice["id"]) / "sample.wav"


def line(voice, text, seed, out: Path) -> dict:
    ref = reference(voice)
    return {"voice": str(ref) if ref else None, "text": text, "seed": seed, "out": str(out),
            "exaggeration": voice.get("exaggeration", 0.5), "cfg_weight": voice.get("cfg_weight", 0.4)}


def record(items, on_line=lambda done: None):
    """Record every item. ComfyUI is closed first, because both do not fit on the card together."""
    comfy.stop()
    jobfile = P.RUN / "voice_job.json"
    P.write_json(jobfile, {"model_dir": str(MODELS), "items": items})
    with open(P.RUN / "voice.log", "w", encoding="utf-8") as log:
        child = P.launch([PYTHON, "studio/jobs/voice_worker.py", jobfile], "Voice", cwd=P.ROOT, stdout=log,
                         stderr=subprocess.STDOUT)
        done = 0
        while child.poll() is None:
            P.check()
            now = sum(Path(i["out"]).exists() for i in items)
            if now > done:
                done = now
                on_line(done)
            time.sleep(0.3)
    P.unregister(child.pid)
    if child.returncode:
        P.check()
        raise RuntimeError("The voice tool failed. Details are in run/voice.log.")


def finish(raw: Path, dest: Path, tight=False) -> float:
    audio.convert(raw, dest, audio.TIGHT if tight else audio.TRIM, "-ac", "1")
    raw.unlink()
    return round(audio.seconds(dest), 2)
