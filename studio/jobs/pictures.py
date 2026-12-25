"""Draws the opening picture of each shot, four options each."""
from lib import comfy, graphs, manifest
from studio import store
from studio.jobs.lines import ready

SIZE = (1248, 720)  # the same shape as the video, so nothing is cropped or stretched


def title(params):
    return f"Pictures: {store.get('stories', params['id'])['title']}"


def plan(params):
    return [["image", 1]] * len(ready(params).missing("picture", params.get("shot")))


def run(params, ctx):
    film = ready(params)
    todo = film.missing("picture", params.get("shot"))
    comfy.start()
    for i, (shot, n) in enumerate(todo, 1):
        ctx.at(i, len(todo), f"Shot {film.shots.index(shot) + 1}, option {n}")
        film.drop_stale(shot, "picture")
        names = [comfy.put(f, f"{f.parent.name}_{f.name}") for f in film.refs(shot)[0]]
        with ctx.unit("image"):
            r = comfy.run(graphs.klein(film.picture_prompt(shot), shot["seed"] + n, *SIZE, refs=names))
            dest = comfy.take(r["files"], film.path(shot, "picture", n))
            manifest.mark(dest, film.key(shot, "picture", n))
    comfy.free()
