"""Turns each approved picture into a moving clip: Wan 2.2 for most shots, InfiniteTalk when someone speaks on screen."""
from lib import comfy, graphs, manifest
from lib import process as P
from studio import audio, store
from studio.jobs.lines import ready


# Lip-sync needs two large models side by side. With locked memory on, ComfyUI crashes here.
TALK_ARGS = ["--disable-pinned-memory", "--cache-none"]
FLASH = 5  # the first frames of a lip-sync clip have wrong colours


def title(params):
    return f"Samples: {store.get('stories', params['id'])['title']}"


def _todo(params):
    film = ready(params)
    # Lip-sync shots go last, so the video model is swapped only once.
    return film, sorted(film.missing("clip", params.get("shot")), key=lambda t: film.talks(t[0]))


def _unit(film, shot):
    frames = film.frames(shot)
    return ["talk", sum(graphs.talk_windows(frames))] if film.talks(shot) else ["clip", frames]


def plan(params):
    film, todo = _todo(params)
    return [_unit(film, shot) for shot, _ in todo]


def run(params, ctx):
    film, todo = _todo(params)
    lighter = False
    for i, (shot, n) in enumerate(todo, 1):
        if film.talks(shot) and not lighter:
            comfy.stop()
            lighter = True
        args = TALK_ARGS if lighter else []
        comfy.start(args)
        ctx.at(i, len(todo), f"Shot {film.shots.index(shot) + 1}")
        film.drop_stale(shot, "clip")
        still = comfy.put(film.picked(shot, "picture"), f"{shot['id']}.png")
        frames, seed, prompt = film.frames(shot), shot["seed"] + n, film.clip_prompt(shot)
        if film.talks(shot):
            driver = film.home / shot["id"] / "driver.wav"
            # The same recording, at the same moment, is used again in the mix. A shot may start in the middle of a line.
            at = film.voice_at(shot)
            place = f"adelay={round(at * 1000)}:all=1" if at >= 0 else f"atrim=start={-at:.4f},asetpts=PTS-STARTPTS"
            audio.ffmpeg("-i", film.voice_file(shot), "-af", f"{place},apad=whole_dur={frames / graphs.TALK_FPS + 1}", driver)
            graph = graphs.lipsync(still, comfy.put(driver, f"{shot['id']}.wav"), prompt, seed, frames)
            driver.unlink()
        else:
            graph = graphs.wan_i2v(still, prompt, seed, frames)
        with ctx.unit(*_unit(film, shot)):
            r = attempt(graph, args)
            dest = film.path(shot, "clip", n)
            if lighter:
                raw = comfy.take(r["files"], dest.with_name("raw.mp4"), ".mp4")
                steady(raw, dest)
                raw.unlink()
            else:
                comfy.take(r["files"], dest, ".mp4")
            manifest.mark(dest, film.key(shot, "clip", n))
    if lighter:
        comfy.stop()  # other jobs use the normal settings
    else:
        comfy.free()


def steady(raw, dest):
    """Hold the first good frame over the wrong-coloured ones. The length and the mouth timing do not change."""
    audio.ffmpeg("-i", raw, "-an", "-vf", f"trim=start_frame={FLASH},setpts=PTS-STARTPTS,tpad=start={FLASH}:start_mode=clone",
                 "-c:v", "libx264", "-preset", "slow", "-crf", "12", "-pix_fmt", "yuv420p", dest)


def attempt(graph, args):
    """Two more tries with a fresh ComfyUI. Quality is never lowered to make a clip fit."""
    for left in (1, 0):
        try:
            return comfy.run(graph)
        except comfy.RenderError as e:
            P.check()
            P.log(f"{e} Trying again with a fresh ComfyUI")
            comfy.stop()
            comfy.start(args)
    return comfy.run(graph)
