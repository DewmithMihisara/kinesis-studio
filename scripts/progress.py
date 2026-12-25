"""Print one download progress line every N seconds until the downloader exits. Usage: progress.py [seconds]"""
import sys
import time
from pathlib import Path

import psutil

MODELS = Path(__file__).resolve().parent.parent / "tools" / "ComfyUI" / "models"
TOTAL = 33.97e9  # files in the first run; the 0.34 GB FLUX.2 VAE comes afterwards


def files():
    return [(p, p.stat().st_size) for p in MODELS.rglob("*") if p.is_file() and p.stat().st_size > 1e6]


def alive():
    return any("scripts/download_models.py" in (p.info["cmdline"] or []) for p in psutil.process_iter(["cmdline"]))


every = float(sys.argv[1]) if len(sys.argv) > 1 else 300
last, at = sum(s for _, s in files()), time.time()
while True:
    end = time.time() + every
    while time.time() < end and alive():
        time.sleep(min(5, every))
    found = files()
    now, t = sum(s for _, s in found), time.time()
    rate = (now - last) / (t - at)
    done = sum(p.suffix != ".part" for p, _ in found)
    part = next((f"{p.name[:-5]} at {s / 1e9:.2f} GB" for p, s in found if p.suffix == ".part"), "none")
    left = f"{(TOTAL - now) / rate / 60:.0f} min left" if rate > 1e4 else "STALLED (or verifying a file)"
    print(f"{time.strftime('%H:%M')} {now / 1e9:.2f} of {TOTAL / 1e9:.1f} GB ({100 * now / TOTAL:.0f}%), "
          f"{rate / 1e6:.1f} MB/s, {left}; {done} of 8 files done; current: {part}", flush=True)
    if not alive():
        print("DOWNLOADER EXITED", flush=True)
        break
    last, at = now, t
