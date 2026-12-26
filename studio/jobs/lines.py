"""Records the spoken lines of a story, two takes each."""
from lib import manifest
from lib import process as P
from studio import audio, speech, store
from studio.film import Film


def ready(params):
    film = Film(params["id"])
    problems = film.problems()
    if problems:
        raise store.Problem("The story is not ready. " + problems[0]["text"])
    return film


def title(params):
    return f"Voices: {store.get('stories', params['id'])['title']}"


def plan(params):
    todo = ready(params).missing("voice", params.get("shot"))
    return [["line", len(todo)]] if todo else []


def run(params, ctx):
    film = ready(params)
    todo = film.missing("voice", params.get("shot"))
    items = []
    for shot, n in todo:
        film.drop_stale(shot, "voice")
        dest = film.path(shot, "voice", n)
        dest.parent.mkdir(parents=True, exist_ok=True)
        raw = dest.with_suffix(".raw")
        raw.unlink(missing_ok=True)
        voice = film.voice_of(shot)
        if film.fast and n % 2 == 0:  # every second take of a fast story has more energy
            more = min(1, voice["exaggeration"] + 0.3)
            voice = {**voice, "exaggeration": more, "cfg_weight": round(0.55 - 0.3 * more, 2)}
        items.append(speech.line(voice, shot["text"], shot["seed"] % 100000 + n, raw))
    ctx.at(1, len(todo), "Recording")
    with ctx.unit("line", len(todo)):
        speech.record(items, lambda done: ctx.at(done, len(todo), "Recording"))
        P.set_job(stage="checking the words")
        for (shot, n), item in zip(todo, items):
            dest = film.path(shot, "voice", n)
            length = speech.finish(dest.with_suffix(".raw"), dest, film.fast)
            score, said = audio.match(shot["text"], dest)
            P.write_json(dest.with_suffix(".json"), {"seconds": length, "match": score, "heard": said,
                                                     "words": audio.word_times(shot["text"], dest),
                                                     "too_long": length > film.line_limit(shot)})
            manifest.mark(dest, film.key(shot, "voice", n))
