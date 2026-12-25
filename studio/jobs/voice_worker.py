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
builtin, current = model.conds, "start"
for item in sorted(job["items"], key=lambda i: (i["voice"] or "", i["exaggeration"])):
    key = (item["voice"], item["exaggeration"])
    if key != current:
        if item["voice"]:
            model.prepare_conditionals(item["voice"], exaggeration=item["exaggeration"])
        else:
            model.conds = builtin
        current = key
    torch.manual_seed(item["seed"])
    torch.cuda.manual_seed_all(item["seed"])
    audio = model.generate(item["text"], exaggeration=item["exaggeration"], cfg_weight=item["cfg_weight"])
    pcm = (audio.squeeze().clamp(-1, 1).cpu() * 32767).to(torch.int16).numpy().tobytes()
    tmp = item["out"] + ".part"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(model.sr)
        w.writeframes(pcm)
    os.replace(tmp, item["out"])
    print("wrote", item["out"], flush=True)
