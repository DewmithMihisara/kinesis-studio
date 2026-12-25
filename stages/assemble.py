"""Assemble stage: picture, narration, effects, music, colour and grain into the final file.

Usage: python -m stages.assemble episode_01 [--motion smooth|twos] [--out name]
Effects are used if sfx/<shot>_<option>.wav exists; music if the manifest sets "music".
"""
import argparse
import json
import re
import subprocess

from lib import manifest as M
from lib import process as P
from stages.animate import shot_frames

FPS, LEAD = 24, 0.3  # narration starts 0.3 s into each shot
LOOK = "eq=contrast=1.03:saturation=1.04,noise=alls=5:allf=t"
LOUD = "loudnorm=I=-14:TP=-1.5:LRA=11"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("episode")
    ap.add_argument("--motion", choices=["smooth", "twos"])
    ap.add_argument("--out")
    ap.add_argument("--sfx", type=int, help="use this sound option for every shot")
    a = ap.parse_args()
    ep, home = M.load(a.episode), M.folder(a.episode)
    options = {s["id"]: a.sfx for s in ep["shots"]} if a.sfx else None
    motion = a.motion or ep["video"].get("motion", "smooth")
    dest = home / "final" / f"{a.out or a.episode + '_final'}.mp4"
    dest.parent.mkdir(exist_ok=True)
    args, chain, pictures, voices, effects, at = [], [], [], [], [], 0

    def add(path, *before):
        args.extend([*before, "-i", str(path)])
        return args.count("-i") - 1

    for shot in ep["shots"]:
        sid = shot["id"]
        frames = round(shot_frames(home, shot) * FPS / ep["video"]["fps"])
        hold = "fps=12:round=down,fps=24," if motion == "twos" else ""
        i = add(home / "upscaled" / f"{sid}.mp4")
        chain.append(f"[{i}:v]{hold}tpad=stop_mode=clone:stop=8,trim=end_frame={frames},setpts=PTS-STARTPTS,"
                     f"settb=1/{FPS},fps={FPS},format=yuv420p[p{sid}]")
        pictures.append(f"[p{sid}]")
        i = add(home / "audio" / f"{sid}_take{shot['selected']['voice']}.wav")
        delay = "aresample=48000,aformat=channel_layouts=stereo,adelay={}:all=1"
        chain.append(f"[{i}:a]{delay.format(round((at + LEAD) * 1000))}[v{sid}]")
        voices.append(f"[v{sid}]")
        option = (options or {}).get(sid) or shot["selected"].get("sfx", 1)
        sfx, length = home / "sfx" / f"{sid}_{option}.wav", frames / FPS
        if sfx.exists():
            i = add(sfx)
            chain.append(f"[{i}:a]atrim=0:{length},afade=t=in:d=0.08,afade=t=out:st={length - 0.12}:d=0.12,"
                         f"volume={shot['sfx'].get('gain_db', -8)}dB,{delay.format(round(at * 1000))}[e{sid}]")
            effects.append(f"[e{sid}]")
        at += length
    chain.append(f"{''.join(pictures)}concat=n={len(pictures)}:v=1:a=0,{LOOK},format=yuv420p[v]")
    chain.append(f"{''.join(voices)}amix=inputs={len(voices)}:normalize=0,apad,atrim=0:{at}[voice]")
    if ep.get("music"):
        i = add(P.ROOT / ep["music"]["file"], "-stream_loop", "-1")
        chain.append(f"[{i}:a]atrim=0:{at},aresample=48000,aformat=channel_layouts=stereo,"
                     f"volume={ep['music'].get('gain_db', -20)}dB,afade=t=out:st={at - 1.5}:d=1.5[music]")
        effects.append("[music]")
    if effects:  # lower everything else while the narrator speaks
        chain.append(f"{''.join(effects)}amix=inputs={len(effects)}:normalize=0,apad,atrim=0:{at}[bed]")
        chain.append("[voice]asplit[say][key]")
        chain.append("[bed][key]sidechaincompress=threshold=0.03:ratio=4:attack=30:release=350[ducked]")
        chain.append("[say][ducked]amix=inputs=2:normalize=0[mix]")
    else:
        chain.append("[voice]anull[mix]")

    base = ["ffmpeg", "-y", "-hide_banner", "-nostats", *args]
    graph = ";".join(chain)
    # Loudness is measured first, then applied, which is more accurate than one pass.
    audio_only = ";".join(c for c in chain if not c.endswith("[v]") and "[p" not in c)
    log = subprocess.run([*base, "-filter_complex", f"{audio_only};[mix]{LOUD}:print_format=json[m]", "-map", "[m]",
                          "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if log.returncode:
        raise SystemExit(log.stderr[-2000:])
    m = json.loads(re.findall(r"\{[^{}]*\}", log.stderr)[-1])
    exact = (f"{LOUD}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
             f":measured_thresh={m['input_thresh']}:offset={m['target_offset']},aresample=48000")
    tmp = dest.with_name(dest.stem + ".tmp.mp4")
    subprocess.run([*base, "-v", "error", "-filter_complex", f"{graph};[mix]{exact}[m]", "-map", "[v]", "-map", "[m]",
                    "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "256k",
                    "-t", f"{at}", "-movflags", "+faststart", str(tmp)], check=True)
    tmp.replace(dest)
    P.log(f"Assembled {dest.name}: {at:.2f} s, {motion}, {len(effects)} effect tracks")


if __name__ == "__main__":
    main()
