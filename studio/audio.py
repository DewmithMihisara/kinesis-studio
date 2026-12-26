"""Sound helpers built on FFmpeg: cleaning voice samples, loops, lengths and word checks."""
import difflib
import json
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

# For fast talk: hardly any silence at the ends, and no pause inside the line longer than a short breath.
TIGHT = (f"{_EDGE.format(0.02)},areverse,{_EDGE.format(0.05)},areverse,"
         "silenceremove=stop_periods=-1:stop_duration=0.15:stop_threshold=-40dB:stop_silence=0.1,loudnorm=I=-18:TP=-2:LRA=7,aresample=48000")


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
    # Below 3 seconds, loudnorm hands over everything in one block, which is too large for a FLAC file.
    try:
        ffmpeg("-protocol_whitelist", "file", "-i", source, "-map", "0:a:0", "-map_metadata", "-1", "-af", f"{filters},asetnsamples=4096:p=0", *extra, tmp)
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


def _whisper(wav: Path, options="") -> str:
    """What the Whisper model built into FFmpeg writes about a recording."""
    # FFmpeg filters cannot take a drive letter easily, so run beside the model and use plain names.
    out = WHISPER / f"heard_{os.getpid()}.txt"
    out.unlink(missing_ok=True)
    ffmpeg("-i", Path(wav).resolve(), "-af", "apad=pad_dur=1,whisper=model=ggml-base.en.bin:language=en:queue=20:use_gpu=0:"
           f"{options}destination={out.name}", "-f", "null", "-", cwd=WHISPER)
    text = out.read_text(encoding="utf-8") if out.exists() else ""
    out.unlink(missing_ok=True)
    return text


def heard(wav: Path) -> str:
    return " ".join(_whisper(wav).split())


def split_words(text):
    """The words of a line as the page shows them. A long dash also ends a word."""
    return re.sub(r"([\u2014\u2013\u2026])(?=\S)", r"\1 ", text).split()


def word_times(text, wav) -> list[float]:
    """The second at which each written word starts. Words that were not recognised are placed between their neighbours."""
    said = [json.loads(row) for row in _whisper(wav, "format=json:max_len=1:").splitlines() if row.strip()]
    plain = lambda w: re.sub(r"[^a-z0-9]", "", w.lower())
    mine, length = split_words(text), seconds(wav)
    known = {0: 0.0, len(mine): length}
    pairs = difflib.SequenceMatcher(None, [plain(w) for w in mine], [plain(s["text"]) for s in said], autojunk=False)
    for a, b, size in pairs.get_matching_blocks():
        for k in range(size):
            at = said[b + k]["start"] / 1000
            if a + k and plain(mine[a + k]) and at < length - 0.12 * (len(mine) - a - k):  # a time too close to the end is a mistake
                known[a + k] = at
    return fill_times(mine, known)


def fill_times(words, known) -> list[float]:
    """Spread the words between known times by their number of letters."""
    out, marks = [], sorted(known)
    for a, b in zip(marks, marks[1:]):
        begin, end = known[a], max(known[a], known[b])
        size = [len(w) + 1 for w in words[a:b]]
        out += [round(begin + (end - begin) * sum(size[:k]) / sum(size), 3) for k in range(b - a)]
    return out


def match(text, wav):
    """(share of words that are right, what was heard)"""
    said = heard(wav)
    return round(difflib.SequenceMatcher(None, words(text), words(said)).ratio(), 2), said
