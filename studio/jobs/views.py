"""Shows an approved background from other cameras.

The 3D shape of the picture is measured and a camera is moved through it, so every object keeps its place. The picture
model then paints only the parts that the first camera could not see.
"""
import subprocess
from pathlib import Path

from lib import comfy, graphs, manifest
from lib import process as P
from studio import store
from studio.film import CAMERAS
from studio.jobs.lines import ready
from studio.jobs.pictures import SIZE

WORKER = Path(__file__).with_name("view_worker.py")


def title(params):
    return f"Camera views: {store.get('stories', params['id'])['title']}"


def _groups(film, params):
    """Views of the same scene together, so its shape is measured once."""
    out = {}
    for view, n in film.missing("view", params.get("shot")):
        out.setdefault(view["scene"]["id"], []).append((view, n))
    return list(out.values())


def plan(params):
    return [u for g in _groups(ready(params), params) for u in [["shape", len(g)]] + [["view", 1]] * len(g)]


def run(params, ctx):
    film = ready(params)
    groups = _groups(film, params)
    total, i = sum(map(len, groups)), 0
    comfy.start()
    for group in groups:
        ctx.at(i + 1, total, f"Scene {group[0][0]['number']}, measuring the place")
        with ctx.unit("shape", len(group)):
            jobs = turn(film, group)
        for (view, n), job in zip(group, jobs):
            i += 1
            ctx.at(i, total, f"Scene {view['number']}, {CAMERAS[view['camera']][0].lower()}")
            film.drop_stale(view, "view")
            with ctx.unit("view"):
                r = comfy.run(graphs.fill(comfy.put(job["out"]), comfy.put(job["gap"]), film.view_prompt(), view["seed"] + n, *SIZE))
                manifest.mark(comfy.take(r["files"], film.path(view, "view", n)), film.key(view, "view", n))
            for f in (job["out"], job["gap"]):
                Path(f).unlink()
    comfy.free()


def turn(film, group):
    """Measure the place, then draw it from each new camera, with a mask of what is still unknown."""
    front = film.picked(film.place_of(group[0][0]), "place")
    r = comfy.run(graphs.shape(comfy.put(front, f"{group[0][0]['scene']['id']}.png")))
    mesh = next(f for f in r["files"] if f.suffix == ".glb")
    jobs = []
    for view, n in group:
        folder = film.home / view["id"]
        folder.mkdir(parents=True, exist_ok=True)
        jobs.append({**CAMERAS[view["camera"]][1], "out": str(folder / f"{view['id']}_{n}.png"), "gap": str(folder / f"{view['id']}_{n}_gap.png")})
    todo = P.RUN / "views.json"
    P.write_json(todo, jobs)
    worker = P.launch([comfy.PYTHON, WORKER, front, mesh, todo], "Camera views", stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    error = worker.communicate()[1]
    P.unregister(worker.pid)
    todo.unlink(missing_ok=True)
    mesh.unlink(missing_ok=True)
    P.check()
    if worker.returncode:
        raise store.Problem("The camera could not be moved. " + error.decode(errors="replace").strip()[-300:])
    return jobs
