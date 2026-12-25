"""Runs inside tools/voice-env. Reads a job file and writes one WAV per line. Exiting frees the graphics card."""
import json
import os
import sys
import wave
from pathlib import Path

import torch
from chatterbox.tts import ChatterboxTTS

job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
model = ChatterboxTTS.from_local(job["model_dir"], "cuda")
if job["voice_ref"]:
    model.prepare_conditionals(job["voice_ref"], exaggeration=job["exaggeration"])
for item in job["items"]:
    torch.manual_seed(item["seed"])
    torch.cuda.manual_seed_all(item["seed"])
    audio = model.generate(item["text"], exaggeration=job["exaggeration"], cfg_weight=job["cfg_weight"])
    pcm = (audio.squeeze().clamp(-1, 1).cpu() * 32767).to(torch.int16).numpy().tobytes()
    tmp = item["out"] + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(model.sr)
        w.writeframes(pcm)
    os.replace(tmp, item["out"])
    print("wrote", item["out"], flush=True)
