"""Turns each approved picture into a moving clip: Wan 2.2 for most shots, InfiniteTalk when someone speaks on screen."""
from lib import comfy, graphs, manifest
from lib import process as P
from studio import audio, store
from studio.film import LEAD
from studio.jobs.lines import ready


def title(params):
    return f"Samples: {store.get('stories', params['id'])['title']}"


def _todo(params):
    film = ready(params)
    # Lip-sync shots go last, so the video model is swapped only once.
    return film, sorted(film.missing("clip", params.get("shot")), key=lambda t: t[0]["speech"] == "on")


def _unit(film, shot):
    frames = film.frames(shot)
    return ["talk", sum(graphs.talk_windows(frames))] if shot["speech"] == "on" else ["clip", frames]


def plan(params):
    film, todo = _todo(params)
    return [_unit(film, shot) for shot, _ in todo]


def run(params, ctx):
    film, todo = _todo(params)
    comfy.start()
    for i, (shot, n) in enumerate(todo, 1):
        ctx.at(i, len(todo), f"Shot {film.shots.index(shot) + 1}")
        film.drop_stale(shot, "clip")
        still = comfy.put(film.picked(shot, "picture"), f"{shot['id']}.png")
        frames, seed, prompt = film.frames(shot), shot["seed"] + n, film.clip_prompt(shot)
        if shot["speech"] == "on":
            driver = film.home / shot["id"] / "driver.wav"
            # The same recording, with the same lead-in, is used again in the mix.
            audio.ffmpeg("-i", film.picked(shot, "voice"), "-af",
                         f"adelay={round(LEAD * 1000)}:all=1,apad=whole_dur={frames / graphs.TALK_FPS + 1}", driver)
            graph = graphs.lipsync(still, comfy.put(driver, f"{shot['id']}.wav"), prompt, seed, frames)
            driver.unlink()
        else:
            graph = graphs.wan_i2v(still, prompt, seed, frames)
        with ctx.unit(*_unit(film, shot)):
            r = attempt(graph)
            dest = comfy.take(r["files"], film.path(shot, "clip", n), ".mp4")
            manifest.mark(dest, film.key(shot, "clip", n))
    comfy.free()


def attempt(graph):
    """Two more tries with a fresh ComfyUI. Quality is never lowered to make a clip fit."""
    for left in (1, 0):
        try:
            return comfy.run(graph)
        except comfy.RenderError as e:
            P.check()
            P.log(f"{e} Trying again with a fresh ComfyUI")
            comfy.stop()
            comfy.start()
    return comfy.run(graph)
