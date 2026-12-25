"""Enlarges every approved clip and renders the finished video."""
from lib import comfy, graphs, manifest
from lib import process as P
from studio import audio, mix, store
from studio.film import STAGES
from studio.jobs.lines import ready


def title(params):
    return f"Final video: {store.get('stories', params['id'])['title']}"


def _big(film, shot):
    clip = film.picked(shot, "clip")
    return film.home / shot["id"] / "big.mp4", manifest.fingerprint("esrgan-1", shot["speech"] == "on", files=[clip])


def _film(params):
    film = ready(params)
    if not all(film.approved(s) for s in STAGES):
        raise store.Problem("Approve every voice, picture, sample and sound first.")
    return film, [s for s in film.shots if not manifest.current(*_big(film, s))]


def plan(params):
    film, todo = _film(params)
    return [["upscale", film.frames(s)] for s in todo] + [["assemble", round(sum(map(film.seconds, film.shots)), 1)]]


def run(params, ctx):
    film, todo = _film(params)
    if todo:
        comfy.start()
    for i, shot in enumerate(todo, 1):
        ctx.at(i, len(todo), f"Enlarging shot {film.shots.index(shot) + 1}")
        dest, key = _big(film, shot)
        with ctx.unit("upscale", film.frames(shot)):
            r = comfy.run(graphs.finish(comfy.put(film.picked(shot, "clip"), f"{shot['id']}.mp4"), between=shot["speech"] != "on"))
            comfy.take(r["files"], dest, ".mp4")
            manifest.mark(dest, key)
    if todo:
        comfy.free()
    ctx.at(1, 1, "Joining everything")
    with ctx.unit("assemble", round(sum(map(film.seconds, film.shots)), 1)):
        P.set_job(stage="mixing sound and picture")
        use, dest = {s["id"]: _big(film, s)[0] for s in film.shots}, film.home / "final.mp4"
        length = mix.build(film, dest, use, True)
        manifest.mark(dest, mix.key(film, True, use))
        audio.ffmpeg("-ss", min(1, length / 2), "-i", dest, "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4",
                     film.home / "final.jpg")
        P.write_json(film.home / "final.json", {"seconds": round(length, 2), "bytes": dest.stat().st_size})


def is_current(film):
    if not all(film.approved(s) for s in STAGES):
        return False
    use = {s["id"]: film.home / s["id"] / "big.mp4" for s in film.shots}
    return all(f.exists() for f in use.values()) and manifest.current(film.home / "final.mp4", mix.key(film, True, use))
