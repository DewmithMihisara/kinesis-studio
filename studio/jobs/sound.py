"""Generates three options for a library sound from a description. Backgrounds are built as seamless loops."""
from lib import comfy, graphs
from studio import audio, store

OPTIONS, PARTS = 3, 3
SECONDS = {"background": 9, "effect": 8}


def title(params):
    return f"Sound: {store.get('sounds', params['id'])['prompt'][:60]}"


def _length(item):
    return SECONDS["background"] if item["group"] == "background" else item.get("seconds_wanted", 4)


def _todo(item):
    home = store.folder("sounds", item["id"])
    return [n for n in range(1, OPTIONS + 1) if not (home / f"option_{n}.flac").exists()]


def plan(params):
    item = store.get("sounds", params["id"])
    return [["sound " + item["group"], 1]] * len(_todo(item))


def run(params, ctx):
    item = store.get("sounds", params["id"])
    home, back = store.folder("sounds", item["id"]), item["group"] == "background"
    comfy.start()
    for n in _todo(item):
        ctx.at(n, OPTIONS, f"Option {n}")
        dest = home / f"option_{n}.flac"
        with ctx.unit("sound " + item["group"]):
            parts = []
            for part in range(PARTS if back else 1):
                r = comfy.run(graphs.foley(None, item["prompt"], item["seed"] + n * 10 + part, _length(item)))
                parts.append(comfy.take(r["files"], home / f"part_{part}.flac"))
            if back:
                audio.loop(parts, dest)
            else:
                audio.convert(parts[0], dest, "silenceremove=start_periods=1:start_threshold=-50dB,loudnorm=I=-20:TP=-2:LRA=11,"
                                              "aresample=44100")
            for p in parts:
                p.unlink()
    comfy.free()
