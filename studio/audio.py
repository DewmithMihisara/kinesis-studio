"""Sound helpers built on FFmpeg: cleaning voice samples, loops, lengths and word checks."""
import difflib
import os
import re
import subprocess
from pathlib import Path

from lib import process as P
from studio.store import Problem

WHISPER = P.ROOT / "tools" / "voice-models" / "whisper"
_EDGE = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence={}"
# Trim the silence at both ends, keep a short natural tail, and even out the volume.
TRIM = f"{_EDGE.format(0.05)},areverse,{_EDGE.format(0.15)},areverse,loudnorm=I=-18:TP=-2:LRA=7,aresample=48000"


def ffmpeg(*args, cwd=None):
    done = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-v", "error", *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", cwd=cwd, creationflags=P.NO_WINDOW)
    if done.returncode:
        raise RuntimeError("FFmpeg: " + done.stderr[-800:])


def seconds(path) -> float:
    done = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                          capture_output=True, text=True, creationflags=P.NO_WINDOW)
    try:
        return float(done.stdout.strip())
    except ValueError:
        raise Problem("That file has no sound the studio can read.") from None


def picture(source, dest: Path, most=1536):
    """Decode an uploaded image into a clean PNG without its hidden details, such as the place it was taken."""
    try:
        ffmpeg("-protocol_whitelist", "file", "-i", source, "-map", "0:v:0", "-map_metadata", "-1", "-frames:v", "1", "-vf",
               f"scale='min({most},iw)':'min({most},ih)':force_original_aspect_ratio=decrease,format=rgb24", dest)
    except RuntimeError:
        dest.unlink(missing_ok=True)
        raise Problem("That file is not a picture the studio can read.") from None


def convert(source, dest: Path, filters, *extra):
    """Decode anything FFmpeg knows into a clean file. The name and type of an upload are never trusted."""
    tmp = dest.with_name("part_" + dest.name)
    try:
        ffmpeg("-protocol_whitelist", "file", "-i", source, "-map", "0:a:0", "-map_metadata", "-1", "-af", filters, *extra, tmp)
    except RuntimeError:
        tmp.unlink(missing_ok=True)
        raise Problem("That file has no sound the studio can read.") from None
    os.replace(tmp, dest)


def voice_sample(source, dest: Path) -> float:
    convert(source, dest, f"highpass=f=60,{TRIM},atrim=0:30", "-ac", "1")
    length = seconds(dest)
    if length < 5:
        dest.unlink()
        raise Problem(f"Only {length:.1f} seconds of speech were found. Use at least 5, and better 10 to 20.")
    return length


def loop(parts, dest: Path, fade=1.5):
    """Join parts with crossfades, then blend the end into the start so it repeats without a gap."""
    inputs = [x for p in parts for x in ("-i", p)]
    chain, last = [f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo[s{i}]" for i in range(len(parts))], "s0"
    for i in range(1, len(parts)):
        chain.append(f"[{last}][s{i}]acrossfade=d={fade}:c1=qsin:c2=qsin[j{i}]")
        last = f"j{i}"
    chain += [f"[{last}]asplit[x][y]", f"[x]atrim=0:{fade},asetpts=PTS-STARTPTS[head]",
              f"[y]atrim=start={fade},asetpts=PTS-STARTPTS[body]",
              f"[body][head]acrossfade=d={fade}:c1=qsin:c2=qsin,loudnorm=I=-24:TP=-3:LRA=11,aresample=44100[out]"]
    tmp = dest.with_name("part_" + dest.name)
    ffmpeg(*inputs, "-filter_complex", ";".join(chain), "-map", "[out]", tmp)
    os.replace(tmp, dest)


def words(text):
    return re.sub(r"[^a-z' ]", " ", text.lower()).split()


def heard(wav: Path) -> str:
    """Write down what is said, with the Whisper model built into FFmpeg."""
    # FFmpeg filters cannot take a drive letter easily, so run beside the model and use plain names.
    out = WHISPER / f"heard_{os.getpid()}.txt"
    out.unlink(missing_ok=True)
    ffmpeg("-i", Path(wav).resolve(), "-af", "apad=pad_dur=1,whisper=model=ggml-base.en.bin:language=en:queue=20:use_gpu=0:"
           f"destination={out.name}", "-f", "null", "-", cwd=WHISPER)
    text = out.read_text(encoding="utf-8") if out.exists() else ""
    out.unlink(missing_ok=True)
    return " ".join(text.split())


def match(text, wav):
    """(share of words that are right, what was heard)"""
    said = heard(wav)
    return round(difflib.SequenceMatcher(None, words(text), words(said)).ratio(), 2), said
