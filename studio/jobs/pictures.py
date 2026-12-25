"""Draws the opening picture of each shot, four options each. The characters are added to the approved background."""
from lib import comfy, graphs, manifest
from studio import audio, store
from studio.film import CROP
from studio.jobs.lines import ready

SIZE = (1248, 720)  # the same shape as the video, so nothing is cropped or stretched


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
            r = comfy.run(graphs.klein(film.picture_prompt(shot), shot["seed"] + n, *SIZE, refs=names))
            dest = comfy.take(r["files"], film.path(shot, "picture", n))
            manifest.mark(dest, film.key(shot, "picture", n))
    comfy.free()


def behind(film, shot):
    """The background as this shot frames it: a closer shot shows a smaller part of it."""
    part, cut = CROP[shot["framing"]], film.home / shot["id"] / "background.png"
    cut.parent.mkdir(parents=True, exist_ok=True)
    audio.ffmpeg("-i", film.background(shot), "-vf", f"crop=iw*{part}:ih*{part}:(iw-ow)/2:(ih-oh)*0.4,scale={SIZE[0]}:{SIZE[1]}:flags=lanczos", "-frames:v", "1", cut)
    name = comfy.put(cut, f"{shot['id']}_background.png")
    cut.unlink()
    return name
