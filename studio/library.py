"""Web routes for the voice and sound libraries."""
import random
import tempfile
from pathlib import Path

from fastapi import APIRouter, Body, Request
from fastapi.concurrency import run_in_threadpool

from studio import audio, store
from studio.store import Problem

api = APIRouter(prefix="/api")
LIMIT = 200 * 1024 * 1024
queue = None  # set by the server


async def upload(request: Request, limit=LIMIT) -> Path:
    """Save the request body to a temporary file with a name of our own."""
    with tempfile.NamedTemporaryFile(delete=False, prefix="kinesis_", suffix=".upload") as f:
        path, got = Path(f.name), 0
        async for chunk in request.stream():
            got += len(chunk)
            if got > limit:
                break
            f.write(chunk)
    if not 0 < got <= limit:
        path.unlink()
        raise Problem(f"That file is too large. The limit is {limit // 1024 ** 2} MB." if got else "That file is empty.")
    return path


def text(value, most, what="name"):
    value = " ".join(str(value or "").split())
    if not value:
        raise Problem(f"Add a {what} first.")
    return value[:most]


def number(value, low, high):
    try:
        return min(high, max(low, float(value)))
    except (TypeError, ValueError):
        raise Problem("That number is not valid.") from None


def free(kind, item_id):
    """Refuse changes to something a job is using right now."""
    if queue.busy_with(id=item_id):
        raise Problem("A job for this is running or waiting. Let it finish or remove it first.")
    return store.get(kind, item_id)


@api.get("/items/{kind}")
def items(kind: str):
    if kind not in store.KINDS:
        raise Problem("Unknown kind of item")
    return [{**i, "used_by": store.used_by(kind, i["id"]), "bytes": store.size(store.folder(kind, i["id"])),
             **({} if i.get("ready") else {"options": options(kind, i["id"])})} for i in store.all_items(kind)]


def options(kind, item_id):
    return sorted(int(f.stem[7:]) for f in store.folder(kind, item_id).glob("option_*.flac"))


@api.delete("/items/{kind}/{item_id}")
def delete(kind: str, item_id: str):
    if kind not in store.KINDS:
        raise Problem("Unknown kind of item")
    free(kind, item_id)
    return {"freed": store.delete(kind, item_id)}


# --- voices -------------------------------------------------------------------

@api.post("/voices")
async def new_voice(request: Request, name: str = "", permission: bool = False):
    name = text(name, 60)
    if not permission:
        raise Problem("Confirm that this is your voice, or that you have permission to use it.")
    source = await upload(request)
    # FFmpeg work runs in another thread, so EMERGENCY STOP always answers at once.
    return await run_in_threadpool(add_voice, source, name)


def add_voice(source, name):
    voice = {"id": store.new_id(), "name": name, "exaggeration": 0.5, "cfg_weight": 0.4, "ready": False, "permission": True}
    home = store.folder("voices", voice["id"])
    try:
        home.mkdir(parents=True)
        voice["seconds"] = round(audio.voice_sample(source, home / "sample.wav"), 1)
        return store.save("voices", voice)
    except Problem:
        store.remove(home)
        raise
    finally:
        source.unlink(missing_ok=True)


@api.patch("/voices/{item_id}")
def edit_voice(item_id: str, body: dict = Body(...)):
    voice = free("voices", item_id)
    if "name" in body:
        voice["name"] = text(body["name"], 60)
    if "exaggeration" in body:
        voice["exaggeration"] = round(number(body["exaggeration"], 0.25, 1), 2)
        # Lively speech rushes, so the pacing is loosened as expression rises.
        voice["cfg_weight"] = round(0.55 - 0.3 * voice["exaggeration"], 2)
    if "line" in body:
        voice["line"] = " ".join(str(body["line"]).split())[:300]
    return store.save("voices", voice)


# --- sounds -------------------------------------------------------------------

def tags(value):
    return list(dict.fromkeys(t.strip().lower()[:24] for t in str(value or "").split(",") if t.strip()))[:8]


def group(value):
    if value not in ("background", "effect"):
        raise Problem("Choose background or effect.")
    return value


@api.post("/sounds/upload")
async def upload_sound(request: Request, name: str = "", kind: str = "", tag: str = "", loop: bool = True):
    name, kind = text(name, 80), group(kind)
    source = await upload(request)
    return await run_in_threadpool(add_sound, source, name, kind, tags(tag), loop)


def add_sound(source, name, kind, tag, loop):
    item = {"id": store.new_id(), "name": name, "group": kind, "tags": tag, "source": "uploaded", "ready": True}
    home = store.folder("sounds", item["id"])
    try:
        home.mkdir(parents=True)
        dest = home / "sound.flac"
        level = "-24" if kind == "background" else "-20"
        audio.convert(source, dest, f"atrim=0:600,loudnorm=I={level}:TP=-2:LRA=11,aresample=44100", "-ac", "2",
                      "-sample_fmt", "s16")
        if kind == "background" and loop and audio.seconds(dest) >= 6:
            audio.loop([dest], dest)
            item["loops"] = True
        item["seconds"] = round(audio.seconds(dest), 1)
        return store.save("sounds", item)
    except Problem:
        store.remove(home)
        raise
    finally:
        source.unlink(missing_ok=True)


@api.post("/sounds/describe")
def describe_sound(body: dict = Body(...)):
    """A draft that the sound job fills with options."""
    prompt = text(body.get("prompt"), 300, "description")
    return store.create("sounds", name=text(body.get("name") or prompt, 80), group=group(body.get("group")),
                        tags=tags(body.get("tags")), prompt=prompt, source="generated", ready=False,
                        seconds_wanted=round(number(body.get("seconds", 4), 1, 8), 1), seed=random.randrange(10 ** 8))


@api.post("/sounds/{item_id}/again")
def more_options(item_id: str, body: dict = Body(...)):
    item = free("sounds", item_id)
    if item["ready"]:
        raise Problem("This sound is already saved.")
    for f in store.folder("sounds", item_id).glob("*.flac"):
        store.remove(f)
    item.update(prompt=text(body.get("prompt"), 300, "description"), seed=random.randrange(10 ** 8))
    return store.save("sounds", item)


@api.post("/sounds/{item_id}/choose")
def choose_sound(item_id: str, body: dict = Body(...)):
    item = free("sounds", item_id)
    home, option = store.folder("sounds", item_id), int(number(body.get("option"), 1, 3))
    picked = home / f"option_{option}.flac"
    if not picked.exists():
        raise Problem("That option does not exist.")
    picked.replace(home / "sound.flac")
    for f in home.glob("option_*.flac"):
        store.remove(f)
    item.update(ready=True, loops=item["group"] == "background", seconds=round(audio.seconds(home / "sound.flac"), 1))
    return store.save("sounds", item)


@api.patch("/sounds/{item_id}")
def edit_sound(item_id: str, body: dict = Body(...)):
    item = free("sounds", item_id)
    item.update(name=text(body.get("name"), 80), tags=tags(body.get("tags")), group=group(body.get("group", item["group"])))
    return store.save("sounds", item)
