"""Makes sound options that follow the movement in a finished clip."""
from lib import comfy, graphs, manifest
from studio import audio, store
from studio.jobs.lines import ready


def title(params):
    return f"Sounds: {store.get('stories', params['id'])['title']}"


def plan(params):
    return [["effects", 1]] * len(ready(params).missing("sound", params.get("shot")))


def run(params, ctx):
    film = ready(params)
    todo = film.missing("sound", params.get("shot"))
    comfy.start()
    for i, (shot, n) in enumerate(todo, 1):
        ctx.at(i, len(todo), f"Shot {film.shots.index(shot) + 1}, option {n}")
        film.drop_stale(shot, "sound")
        view = film.home / shot["id"] / "view.mp4"
        dest = film.path(shot, "sound", n)
        with ctx.unit("effects"):
            # The sound model counts frames as if there were always 25 a second.
            audio.ffmpeg("-ss", film.offset(shot), "-t", film.seconds(shot), "-i", film.picked(shot, "clip"), "-an", "-vf", "fps=25", "-crf", "18", view)
            r = comfy.run(graphs.foley(comfy.put(view, f"{shot['id']}.mp4"), shot["make_sound"], shot["seed"] + n,
                                       round(film.seconds(shot), 2)))
            raw = comfy.take(r["files"], dest.with_name("raw.flac"))
            audio.convert(raw, dest, "loudnorm=I=-22:TP=-3:LRA=11,aresample=48000", "-ac", "2")
            raw.unlink()
            view.unlink()
            manifest.mark(dest, film.key(shot, "sound", n))
    comfy.free()
