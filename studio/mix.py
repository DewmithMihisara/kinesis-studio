"""Joins the approved parts of a story into one video: a quick rough cut, or the final."""
import json
import math
import os
import re
import subprocess
from pathlib import Path

from lib import comfy, manifest
from lib import process as P
from studio import audio, store
from studio.film import FPS, LEAD, Film

LOUD = "loudnorm=I=-14:TP=-1.5:LRA=11"
PRINTER = Path(__file__).with_name("print_worker.py")
LOOK = "eq=contrast=1.03:saturation=1.04,noise=alls=3:allf=t"
MUSIC, CUT = -9, -6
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
        cut = [film.offset(s), film.lead_in(s), film.camera_move(s)]
        if cut != [0, LEAD, None]:  # videos made before fast cuts keep their key
            facts[-1].append(cut)
    scenes = [[sc["background"], sc["background_gain"], len(sc["shots"])] for sc in film.story["scenes"]]
    extra = []  # videos made without music keep their key
    for name, gain in (("music", "music_gain"), ("cut_sound", "cut_gain")):
        if film.story.get(name):
            extra.append([name, film.story[name], film.story.get(gain, 0), MUSIC, CUT])
            files.append(store.folder("sounds", film.story[name]) / "sound.flac")
    if final and film.story.get("print"):
        extra.append("print 1")
    return manifest.fingerprint("mix-1", LOOK, LOUD, BASE, final, film.story["motion"], facts, scenes, *extra, files=files)


def camera(move, frames) -> str:
    """A camera move over the finished picture. The perspective filter moves by parts of a pixel, so it does not shake."""
    if not move:
        return ""
    kind, zoom, high, at = move
    # share: how much of the picture's edge is cut away at this frame. The room goes left and right, above and below.
    if kind == "tilt":  # the whole picture leans, and comes slowly closer
        turn = math.radians(4)
        near = f"(1.15+{zoom - 1.15:.4f}*on/{max(1, frames)})"
        spots = []
        for i, (sx, sy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
            across, down = sx * math.cos(turn), sy * math.sin(turn)
            spots.append(f"x{i}='W/2+(W*{across / 2:.5f}-H*{down / 2:.5f})/{near}':y{i}='H/2+(W*{sx * math.sin(turn) / 2:.5f}+H*{sy * math.cos(turn) / 2:.5f})/{near}'")
        return f",perspective={':'.join(spots)}:interpolation=cubic:eval=frame"
    full = 1 - 1 / zoom
    share = {"push": f"{full:.5f}*on/{max(1, frames)}", "punch": f"{full:.5f}*gte(on,{at})", "shake": f"{full:.5f}"}[kind]
    x = "0.5" if kind != "shake" else "(0.5+0.22*sin(on/11)+0.12*sin(on/4.3))"
    y = str(high) if kind != "shake" else f"({high}+0.2*sin(on/9+1)+0.1*sin(on/5.1))"
    left, top = f"W*{share}*{x}", f"H*{share}*{y}"
    right, low = f"{left}+W*(1-{share})", f"{top}+H*(1-{share})"
    return (f",perspective=x0='{left}':y0='{top}':x1='{right}':y1='{top}':x2='{left}':y2='{low}':x3='{right}':y3='{low}'"
            ":interpolation=cubic:eval=frame")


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
            length, talk = frames / FPS, film.talks(s)
            # Stepped motion holds each drawing for two frames. For lip-sync, take the middle of that time, not its start.
            hold = f"{'trim=start_frame=1,setpts=PTS-STARTPTS,' if talk else ''}fps=12:round=down,fps={FPS}," \
                if film.story["motion"] == "twos" else ""
            skip = f"trim=start_frame={round(film.offset(s) * FPS)},setpts=PTS-STARTPTS," if film.offset(s) else ""
            i = add(use[sid])
            chain.append(f"[{i}:v]fps={FPS},{skip}{hold}{size}{camera(film.camera_move(s), frames)},tpad=stop_mode=clone:stop=12,trim=end_frame={frames},setpts=PTS-STARTPTS,"
                         f"setsar=1,settb=1/{FPS},format=yuv420p[p{sid}]")
            pictures.append(f"[p{sid}]")
            if film.needs(s, "voice"):
                i = add(film.picked(s, "voice"))
                chain.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={round((at + film.lead_in(s)) * 1000)}:all=1[v{sid}]")
                voices.append(f"[v{sid}]")
            if film.needs(s, "sound") and film.picked(s, "sound"):
                sound(film.picked(s, "sound"), at, BASE["made"] + s["make_gain"], length)
            for e in s["sounds"]:
                item, start = store.get("sounds", e["sound"]), min(e["at"], length - 0.2)
                # An effect may ring on into the next shot, but not past the end of the video.
                sound(store.folder("sounds", e["sound"]) / "sound.flac", at + start, BASE["effect"] + e["gain"], item["seconds"])
            if film.story.get("cut_sound") and at and s["speech"] != "same":  # when a new line or picture starts, not at every cut
                item = store.get("sounds", film.story["cut_sound"])
                early = min(at, 0.12)
                sound(store.folder("sounds", item["id"]) / "sound.flac", at - early, CUT + film.story.get("cut_gain", 0), item["seconds"])
            at += length
        if scene["background"]:
            sound(store.folder("sounds", scene["background"]) / "sound.flac", began, BASE["background"] + scene["background_gain"],
                  at - began, "-stream_loop", "-1", fade=min(0.6, (at - began) / 3))
    if film.story.get("music"):
        sound(store.folder("sounds", film.story["music"]) / "sound.flac", 0, MUSIC + film.story.get("music_gain", 0), at,
              "-stream_loop", "-1", fade=min(1.2, at / 4))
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
    dots = final and film.story.get("print")
    codec = ["-preset", "fast", "-crf", "12"] if dots else ["-preset", "slow", "-crf", "20"] if final else ["-preset", "veryfast", "-crf", "23"]
    audio.ffmpeg(*args, "-filter_complex", ";".join(chain) + ";" + tail, "-map", "[v]", "-map", "[m]", "-c:v", "libx264", *codec,
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-t", f"{at:.3f}", "-movflags", "+faststart", tmp)
    if dots:
        plain = tmp.replace(dest.with_name("plain_" + dest.name))
        try:
            printed(plain, tmp)
        finally:
            plain.unlink(missing_ok=True)
    os.replace(tmp, dest)
    return at


def printed(source, dest):
    """The comic print goes on last, after every camera move, so the dots never move or change size."""
    worker = P.launch([comfy.PYTHON, PRINTER, source, dest], "Printing", stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    error = worker.communicate()[1]
    P.unregister(worker.pid)
    P.check()
    if worker.returncode:
        raise RuntimeError("The comic print failed. " + error.decode(errors="replace").strip()[-300:])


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
