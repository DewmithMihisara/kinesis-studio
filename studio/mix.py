"""Joins the approved parts of a story into one video: a quick rough cut, or the final."""
import json
import os
import re
import subprocess

from lib import manifest
from lib import process as P
from studio import audio, store
from studio.film import FPS, LEAD, Film

LOUD = "loudnorm=I=-14:TP=-1.5:LRA=11"
LOOK = "eq=contrast=1.03:saturation=1.04,noise=alls=3:allf=t"
BASE = {"background": -6, "effect": -3, "made": -4}  # before the person's own volume settings


def key(film: Film, final: bool, use: dict) -> str:
    """Changes whenever anything that is seen or heard changes."""
    files, facts = [], []
    for s in film.shots:
        files.append(use[s["id"]])
        parts = [film.picked(s, "voice") if film.needs(s, "voice") else None,
                 film.picked(s, "sound") if film.needs(s, "sound") else None]
        parts += [store.folder("sounds", e["sound"]) / "sound.flac" for e in s["sounds"]]
        files += [p for p in parts if p]
        facts.append([s["id"], s["speech"], s["sounds"], s["make_gain"], film.seconds(s), [bool(p) for p in parts]])
    scenes = [[sc["background"], sc["background_gain"], len(sc["shots"])] for sc in film.story["scenes"]]
    return manifest.fingerprint("mix-1", LOOK, LOUD, BASE, final, film.story["motion"], facts, scenes, files=files)


def build(film: Film, dest, use: dict, final: bool) -> float:
    """use maps each shot to its picture file. Returns the length in seconds."""
    args, chain, pictures, voices, bed, at = [], [], [], [], [], 0.0

    def add(path, *before):
        args.extend([*before, "-i", str(path)])
        return args.count("-i") - 1

    def sound(path, start, gain, length, *before, fade=0.12):
        i, name = add(path, *before), f"b{len(bed)}"
        chain.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{length:.3f},afade=t=in:d={min(fade, .08)},"
                     f"afade=t=out:st={max(0, length - fade):.3f}:d={fade},volume={gain}dB,adelay={round(start * 1000)}:all=1[{name}]")
        bed.append(f"[{name}]")

    size = "scale=1920:1080:flags=lanczos" if final else "scale=832:480,crop=832:468"
    for scene in film.story["scenes"]:
        began = at
        for s in scene["shots"]:
            sid, frames = s["id"], round(film.seconds(s) * FPS)
            length, talk = frames / FPS, s["speech"] == "on"
            # Stepped motion holds each drawing for two frames. For lip-sync, take the middle of that time, not its start.
            hold = f"{'trim=start_frame=1,setpts=PTS-STARTPTS,' if talk else ''}fps=12:round=down,fps={FPS}," \
                if film.story["motion"] == "twos" else ""
            i = add(use[sid])
            chain.append(f"[{i}:v]fps={FPS},{hold}{size},tpad=stop_mode=clone:stop=12,trim=end_frame={frames},setpts=PTS-STARTPTS,"
                         f"setsar=1,settb=1/{FPS},format=yuv420p[p{sid}]")
            pictures.append(f"[p{sid}]")
            if film.needs(s, "voice"):
                i = add(film.picked(s, "voice"))
                chain.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={round((at + LEAD) * 1000)}:all=1[v{sid}]")
                voices.append(f"[v{sid}]")
            if film.needs(s, "sound") and film.picked(s, "sound"):
                sound(film.picked(s, "sound"), at, BASE["made"] + s["make_gain"], length)
            for e in s["sounds"]:
                item, start = store.get("sounds", e["sound"]), min(e["at"], length - 0.2)
                # An effect may ring on into the next shot, but not past the end of the video.
                sound(store.folder("sounds", e["sound"]) / "sound.flac", at + start, BASE["effect"] + e["gain"], item["seconds"])
            at += length
        if scene["background"]:
            sound(store.folder("sounds", scene["background"]) / "sound.flac", began, BASE["background"] + scene["background_gain"],
                  at - began, "-stream_loop", "-1", fade=min(0.6, (at - began) / 3))
    chain.append(f"{''.join(pictures)}concat=n={len(pictures)}:v=1:a=0{',' + LOOK if final else ''},format=yuv420p[v]")
    end = f"apad,atrim=0:{at:.3f}"
    chain.append(f"{''.join(voices)}amix=inputs={len(voices)}:normalize=0,{end}[voice]" if voices else
                 f"anullsrc=r=48000:cl=stereo,atrim=0:{at:.3f}[voice]")
    if bed:  # everything else gets quieter while someone speaks
        chain.append(f"{''.join(bed)}amix=inputs={len(bed)}:normalize=0,{end}[bed]")
        chain += ["[voice]asplit[say][key]", "[bed][key]sidechaincompress=threshold=0.03:ratio=4:attack=30:release=350[low]",
                  "[say][low]amix=inputs=2:normalize=0[mix]"]
    else:
        chain.append("[voice]anull[mix]")

    level = LOUD
    quiet = not voices and not bed
    if final and not quiet:  # measure the loudness first, then apply it, which is more exact than one pass
        heard = ";".join(c for c in chain if not c.endswith("[v]") and "[p" not in c)
        done = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-nostats", *args, "-filter_complex",
                               f"{heard};[mix]{LOUD}:print_format=json[m]", "-map", "[m]", "-f", "null", "-"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=P.NO_WINDOW)
        if done.returncode:
            raise RuntimeError("FFmpeg: " + done.stderr[-800:])
        m = json.loads(re.findall(r"\{[^{}]*\}", done.stderr)[-1])
        level = (f"{LOUD}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
                 f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}")
    tail = f"[mix]{'anull' if quiet else level},aresample=48000[m]"
    tmp = dest.with_name("part_" + dest.name)
    codec = ["-preset", "slow", "-crf", "20"] if final else ["-preset", "veryfast", "-crf", "23"]
    audio.ffmpeg(*args, "-filter_complex", ";".join(chain) + ";" + tail, "-map", "[v]", "-map", "[m]", "-c:v", "libx264", *codec,
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{at:.3f}", "-movflags", "+faststart", tmp)
    os.replace(tmp, dest)
    return at


def rough(film: Film):
    """A quick cut of every shot that has an approved clip. Remade only when something changed."""
    if not film.approved("voice") or not film.approved("clip"):
        raise store.Problem("Approve the voice and the sample of every shot first.")
    use, dest = {s["id"]: film.picked(s, "clip") for s in film.shots}, film.home / "rough.mp4"
    k = key(film, False, use)
    if not manifest.current(dest, k):
        build(film, dest, use, False)
        manifest.mark(dest, k)
    return dest
