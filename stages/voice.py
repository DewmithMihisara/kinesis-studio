"""Voice stage: record every line, trim it, check the words, and work out each shot's length.

Usage: python -m stages.voice episode_01 [--takes 2]
"""
import argparse
import difflib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from lib import comfy
from lib import manifest as M
from lib import process as P

MODELS = P.ROOT / "tools" / "voice-models"
PYTHON = P.ROOT / "tools" / "voice-env" / "Scripts" / "python.exe"
# Trim the silence at both ends, keep a short natural tail, and even out loudness.
TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse,"
        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.15,areverse,"
        "loudnorm=I=-18:TP=-2:LRA=7,aresample=48000")


def words(text):
    return re.sub(r"[^a-z' ]", " ", text.lower()).split()


def heard(wav):
    """Transcribe with the Whisper model built into FFmpeg."""
    out = wav.with_suffix(".heard.txt")
    out.unlink(missing_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", wav.name, "-af",
                    f"apad=pad_dur=1,whisper=model=ggml-base.en.bin:language=en:queue=20:use_gpu=0:destination={out.name}",
                    "-f", "null", "-"], check=True, cwd=wav.parent)
    text = out.read_text(encoding="utf-8").strip() if out.exists() else ""
    out.unlink(missing_ok=True)
    return " ".join(text.split())


def seconds(wav):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)],
                         check=True, capture_output=True, text=True)
    return float(out.stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--takes", type=int, default=2)
    a = ap.parse_args()
    ep = M.load(a.episode)
    voice = ep["narrator"]
    out = M.folder(a.episode) / "audio"
    out.mkdir(parents=True, exist_ok=True)
    whisper = out / "ggml-base.en.bin"  # FFmpeg filters cannot take a drive letter easily, so keep a link beside the audio
    if not whisper.exists():
        os.link(MODELS / "whisper" / "ggml-base.en.bin", whisper)
    refs = [voice["voice_ref"]] if voice["voice_ref"] else []
    P.save_command([sys.executable, "-m", "stages.voice", *sys.argv[1:]])
    comfy.job(f"Voice: {ep['title']}")
    try:
        comfy.stop()
        todo, keys = [], {}
        for shot in ep["shots"]:
            for take in range(1, a.takes + 1):
                raw = out / f"{shot['id']}_take{take}.raw.wav"
                keys[raw] = M.fingerprint("chatterbox", voice, shot["narration"]["text"], take, files=refs)
                if not M.current(raw, keys[raw]):
                    todo.append({"text": shot["narration"]["text"], "seed": 1000 + take, "out": str(raw)})
        if todo:
            P.set_job(stage="recording", shots=len(ep["shots"]))
            jobfile = P.RUN / "voice_job.json"
            P.write_json(jobfile, {"model_dir": str(MODELS / "chatterbox"), "voice_ref": voice["voice_ref"],
                                   "exaggeration": voice["exaggeration"], "cfg_weight": voice["cfg_weight"],
                                   "items": todo})
            with open(P.RUN / "voice.log", "w", encoding="utf-8") as log:
                child = P.launch([PYTHON, "stages/voice_worker.py", jobfile], "Voice", cwd=P.ROOT, stdout=log,
                                 stderr=subprocess.STDOUT)
                while child.poll() is None:
                    P.check()
                    time.sleep(0.5)
            if child.returncode:
                P.check()
                raise RuntimeError("The voice tool failed; see run/voice.log")
            for item in todo:
                raw = Path(item["out"])
                M.mark(raw, keys[raw])
        P.set_job(stage="checking words")
        report = []
        for shot in ep["shots"]:
            for take in range(1, a.takes + 1):
                raw = out / f"{shot['id']}_take{take}.raw.wav"
                wav = out / f"{shot['id']}_take{take}.wav"
                tmp = out / f"{shot['id']}_take{take}.tmp.wav"
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", TRIM, str(tmp)], check=True)
                os.replace(tmp, wav)
                text, length = heard(wav), seconds(wav)
                match = difflib.SequenceMatcher(None, words(shot["narration"]["text"]), words(text)).ratio()
                row = {"shot": shot["id"], "take": take, "seconds": round(length, 2), "match": round(match, 2),
                       "heard": text}
                try:
                    row["frames"] = M.frames_for(length)
                except ValueError as e:
                    row["problem"] = str(e)
                report.append(row)
                P.log(f"{shot['id']} take {take}: {length:.2f} s, words {match:.0%}: {text}")
        P.write_json(out / "report.json", report)
        P.set_job(state="finished")
    except P.Blocked as e:
        P.set_job(state="stopped")
        P.log(str(e))
        sys.exit(1)
    except Exception as e:
        P.set_job(state="failed")
        P.log(f"Voice stage failed: {e}")
        raise
    finally:
        P.unregister(os.getpid())


if __name__ == "__main__":
    main()
