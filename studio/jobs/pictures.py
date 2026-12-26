"""Draws the opening picture of each shot, four options each. The characters are added to the approved background."""
import subprocess
from pathlib import Path

from lib import comfy, graphs, manifest
from lib import process as P
from studio import audio, store
from studio.film import BLUR, CROP
from studio.jobs.lines import ready

SIZE = (1248, 720)  # the same shape as the video, so nothing is cropped or stretched

WORKER = Path(__file__).with_name("place_worker.py")


def title(params):
    return f"Pictures: {store.get('stories', params['id'])['title']}"


def _unit(shot):
    return ["picture", 1 + 2 * len(shot["characters"])]  # each reference picture adds time


def plan(params):
    return [_unit(shot) for shot, _ in ready(params).missing("picture", params.get("shot"))]


def run(params, ctx):
    film = ready(params)
    todo = film.missing("picture", params.get("shot"))
    comfy.start()
    for i, (shot, n) in enumerate(todo, 1):
        ctx.at(i, len(todo), f"Shot {film.shots.index(shot) + 1}, option {n}")
        film.drop_stale(shot, "picture")
        names = [behind(film, shot)] + [comfy.put(f, f"{f.parent.name}_{f.name}") for f in film.refs(shot)[0]]
        with ctx.unit(*_unit(shot)):
            graph, dest = graphs.klein(film.picture_prompt(shot), shot["seed"] + n, *SIZE, refs=names), film.path(shot, "picture", n)
            if film.cut_out(shot):
                r = comfy.run(graphs.cutout(graph))
                put_in_place(film, shot, r["files"], dest)
            else:
                comfy.take(comfy.run(graph)["files"], dest)
            manifest.mark(dest, film.key(shot, "picture", n))
    comfy.free()


def put_in_place(film, shot, files, dest):
    """Take only the character from the new picture and put it on the approved background, which stays exactly as it is."""
    job = {name: dest.with_name(f"{name}_part.png") for name in ("picture", "mask", "background", "out")}
    comfy.take([f for f in files if not f.name.startswith("mask")], job["picture"])
    comfy.take([f for f in files if f.name.startswith("mask")], job["mask"])
    framed(film, shot, job["background"])
    todo = P.RUN / "place.json"
    P.write_json(todo, {**{k: str(v) for k, v in job.items()}, "blur": BLUR[shot["framing"]], "floor": shot["framing"] == "wide", "rush": shot["framing"] == "action"})
    try:
        worker = P.launch([comfy.PYTHON, WORKER, todo], "Placing", stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        error = worker.communicate()[1]
        P.unregister(worker.pid)
        P.check()
        if worker.returncode or not job["out"].exists():
            raise store.Problem("The character could not be placed. " + error.decode(errors="replace").strip()[-300:])
        job["out"].replace(dest)
    finally:
        for f in (*job.values(), todo):
            f.unlink(missing_ok=True)


def behind(film, shot):
    cut = film.home / shot["id"] / "background.png"
    framed(film, shot, cut)
    name = comfy.put(cut, f"{shot['id']}_background.png")
    cut.unlink()
    return name


def framed(film, shot, dest):
    """The background as this shot frames it: a closer shot shows a smaller part of it."""
    soft = f",gblur=sigma={BLUR['detail']}" if film.steady and shot["framing"] == "detail" else ""  # the model draws straight onto it
    part = CROP[shot["framing"]]
    dest.parent.mkdir(parents=True, exist_ok=True)
    audio.ffmpeg("-i", film.background(shot), "-vf", f"crop=iw*{part}:ih*{part}:(iw-ow)/2:(ih-oh)*0.4,scale={SIZE[0]}:{SIZE[1]}:flags=lanczos{soft}", "-frames:v", "1", dest)
