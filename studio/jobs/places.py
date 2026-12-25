"""Draws the empty background of each scene, four options each. The approved one is used by every shot of the scene."""
from lib import comfy, graphs, manifest
from studio import store
from studio.jobs.lines import ready
from studio.jobs.pictures import SIZE


def title(params):
    return f"Backgrounds: {store.get('stories', params['id'])['title']}"


def plan(params):
    return [["place", 1]] * len(ready(params).missing("place", params.get("shot")))


def run(params, ctx):
    film = ready(params)
    todo = film.missing("place", params.get("shot"))
    comfy.start()
    for i, (place, n) in enumerate(todo, 1):
        ctx.at(i, len(todo), f"Scene {place['number']}, option {n}")
        film.drop_stale(place, "place")
        with ctx.unit("place"):
            r = comfy.run(graphs.klein(film.place_prompt(place), place["seed"] + n, *SIZE))
            manifest.mark(comfy.take(r["files"], film.path(place, "place", n)), film.key(place, "place", n))
    comfy.free()
