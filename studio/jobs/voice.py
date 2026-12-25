"""Speaks a test line in one library voice."""
from lib import process as P
from studio import audio, speech, store

LINE = "Hello. This is how I will sound in your stories, whether the scene is calm or full of danger."


def title(params):
    return f"Test line: {store.get('voices', params['id'])['name']}"


def plan(params):
    return [["test line", 1]]


def run(params, ctx):
    voice = store.get("voices", params["id"])
    home = store.folder("voices", voice["id"])
    text = (voice.get("line") or LINE).strip()
    raw = home / "raw.wav"
    raw.unlink(missing_ok=True)
    ctx.at(1, 1, "Speaking the test line")
    with ctx.unit("test line"):
        speech.record([speech.line(voice, text, 1002, raw)])
        speech.finish(raw, home / "preview.wav")
        P.set_job(stage="checking the words")
        score, said = audio.match(text, home / "preview.wav")
    voice = store.get("voices", params["id"])  # it may have been renamed meanwhile
    voice.update(ready=True, match=score, heard=said, preview_at=voice.get("preview_at", 0) + 1)
    store.save("voices", voice)
