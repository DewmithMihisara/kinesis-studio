"""Web routes for stories, the generator, finished videos and cleanup."""
import os
import random
import re
import subprocess

from fastapi import APIRouter, Body
from fastapi.concurrency import run_in_threadpool

from studio import film as F
from studio import cuts, mix, store
from studio.film import Film
from studio.jobs import final
from studio.library import number, text
from studio.store import Problem

api = APIRouter(prefix="/api")
queue = None  # set by the server


def words(value, most):
    return " ".join(str(value or "").split())[:most]


def pick_one(value, allowed, default):
    return value if value in allowed else default


def ident(value):
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{10}", value) else None


def clean(body, old) -> dict:
    """The story, rebuilt field by field, so nothing unexpected is ever stored."""
    seeds, seen = {s["id"]: s["seed"] for s in store.shots(old)}, set()

    def new(value):
        value = ident(value)
        value = value if value and value not in seen else store.new_id()
        seen.add(value)
        return value

    def shot(s):
        sid = new(s.get("id"))
        return {"id": sid, "seed": seeds.get(sid) or random.randrange(1, 10 ** 8), "see": words(s.get("see"), 600),
                "move": words(s.get("move"), 400), "framing": pick_one(s.get("framing"), F.FRAMING, "medium"),
                "camera": pick_one(s.get("camera"), F.CAMERAS, None),
                "characters": list(dict.fromkeys(c for c in map(ident, s.get("characters") or []) if c))[:2],
                "speech": pick_one(s.get("speech"), F.SPEECH, "none"), "speaker": ident(s.get("speaker")),
                "text": words(s.get("text"), 400), "seconds": round(number(s.get("seconds", 3), 1, 5), 1),
                "sounds": [{"sound": e["sound"], "at": round(number(e.get("at", 0), 0, 8), 1), "gain": round(number(e.get("gain", 0), -30, 12))}
                           for e in (s.get("sounds") or [])[:6] if ident(e.get("sound"))],
                "make_sound": words(s.get("make_sound"), 300), "make_gain": round(number(s.get("make_gain", 0), -30, 12)),
                "lips": bool(s.get("lips")), "push": pick_one(s.get("push"), F.MOVES, "auto"),
                "cut": s["cut"] if s.get("speech") == "same" and type(s.get("cut")) is int and 0 < s["cut"] < 200 else None}

    def scene(sc):
        return {"id": new(sc.get("id")), "place": words(sc.get("place"), 400), "time": words(sc.get("time"), 60) or "day",
                "background": ident(sc.get("background")), "background_gain": round(number(sc.get("background_gain", 0), -30, 12)),
                "shots": [shot(s) for s in (sc.get("shots") or [])[:60]]}
    return F.set_cameras({**old, "title": text(body.get("title"), 100, "title"), "narrator": ident(body.get("narrator")),
            "motion": pick_one(body.get("motion"), ("twos", "smooth"), "twos"),
            "pace": pick_one(body.get("pace"), F.PACES, "normal"),
            "look": words(body.get("look"), 800) or F.config()["looks"]["soft"]["scene"], "steady": bool(body.get("steady")),
            "print": bool(body.get("print")),
            "music": ident(body.get("music")), "music_gain": round(number(body.get("music_gain", 0), -30, 12)),
            "cut_sound": ident(body.get("cut_sound")), "cut_gain": round(number(body.get("cut_gain", 0), -30, 12)),
            "scenes": [scene(sc) for sc in (body.get("scenes") or [])[:30]]})


def summary(story):
    shots = store.shots(story)
    length = sum(s["seconds"] if s["speech"] == "none" else 0 if s["speech"] == "same" else F.spoken_guess(s["text"]) + (0.1 if story.get("pace") == "fast" else 0.6) for s in shots)
    return {"id": story["id"], "title": story["title"], "updated": story["updated"], "shots": len(shots), "seconds": round(length),
            "problems": len(F.check(story)), "work": store.size(F.home(story["id"])),
            "bytes": store.size(store.folder("stories", story["id"])) + store.size(F.home(story["id"]))}


@api.get("/stories")
def stories():
    return [summary(s) for s in store.all_items("stories")]


@api.post("/stories")
def new_story(body: dict = Body(...)):
    voices = store.all_items("voices")
    first = {"narrator": voices[-1]["id"] if voices else None, "scenes": [{"shots": [{}]}], "steady": True, **body}
    return store.save("stories", clean(first, {"id": store.new_id()}))


@api.get("/stories/{item_id}")
def story(item_id: str):
    s = F.set_cameras(store.get("stories", item_id))
    return {"story": s, "problems": Film(item_id).problems(), "limits": {"on": F.TALK_LIMIT, "other": 4.4, "tight": 4.8, "letters": F.LETTERS},
            "looks": [{"name": x["name"], "text": x["scene"], "print": x.get("print", False)} for x in F.config()["looks"].values()]}


@api.put("/stories/{item_id}")
def save_story(item_id: str, body: dict = Body(...)):
    old = store.get("stories", item_id)
    if body.get("updated") != old["updated"]:
        raise Problem("This story was changed in another window. Reload the page to see the newest version.")
    s = store.save("stories", clean(body, old))
    return {"story": s, "problems": Film(item_id).problems()}


@api.post("/stories/{item_id}/suggest")
def suggest(item_id: str, body: dict = Body(...)):
    """Extra pictures for one line. Nothing is saved: the page adds them, and the person keeps or changes them."""
    s = store.get("stories", item_id)
    shot = next((x for x in store.shots(s) if x["id"] == body.get("shot")), None)
    if not shot:
        raise Problem("That shot no longer exists.")
    return {"shots": cuts.suggest(s, shot)}


@api.delete("/stories/{item_id}")
def delete_story(item_id: str):
    idle(item_id)
    return {"freed": store.delete("stories", item_id)}


def idle(item_id):
    if queue.busy_with(id=item_id):
        raise Problem("A job for this story is running or waiting. Let it finish or remove it first.")


# --- generator ----------------------------------------------------------------

@api.get("/film/{item_id}")
def view(item_id: str):
    film = Film(item_id)
    data = film.view()
    made = film.home / "final.mp4"
    if made.exists():
        info = F.P.read_json(film.home / "final.json", {}) or {}
        data["final"] = {**info, "file": f"{item_id}/final.mp4", "at": int(made.stat().st_mtime), "current": final.is_current(film)}
    return data


@api.post("/film/{item_id}/pick")
def pick(item_id: str, body: dict = Body(...)):
    film, stage = Film(item_id), body.get("stage")
    if stage not in F.STAGES:
        raise Problem("Unknown step")
    shot = film.item(stage, body.get("shot"))
    n, mine = body.get("n"), film.state.setdefault(shot["id"], {}).setdefault(stage, {})
    if n is None:
        mine.pop("pick", None)
    else:
        n = int(number(n, 1, 99))
        if not film.current(shot, stage, n):
            raise Problem("That option no longer matches the story. Make it again.")
        facts = F.P.read_json(film.path(shot, stage, n).with_suffix(".json"), {}) or {}
        if facts.get("too_long"):
            raise Problem(f"This take is {facts['seconds']:.1f} seconds, and the limit for this shot is {film.line_limit(shot):.1f}. "
                          "Shorten the line or split the shot.")
        mine["pick"] = n
    F.save_state(item_id, film.state)
    return {"ok": True}


EDITS = {"voice": ("text", 400), "place": ("place", 400), "view": None, "picture": ("see", 600), "clip": ("move", 400), "sound": ("make_sound", 300)}


@api.post("/film/{item_id}/redo")
def redo(item_id: str, body: dict = Body(...)):
    """Ask for more options, or change the description and start this step of the shot again."""
    film, stage = Film(item_id), body.get("stage")
    if stage not in EDITS:
        raise Problem("Unknown step")
    shot = film.item(stage, body.get("shot"))
    field, most = EDITS[stage] or (None, 0)  # a camera view has no text of its own
    value = field and text(body.get("text"), most, "description")
    holder = shot["scene"] if stage == "place" else shot
    mine = film.state.setdefault(shot["id"], {}).setdefault(stage, {})
    mine.pop("pick", None)
    if field and value != holder[field]:
        holder[field] = value
        mine.pop("count", None)
        store.save("stories", film.story)
    else:
        have = [n for n in range(1, F.count(film.state, shot["id"], stage) + 1) if film.current(shot, stage, n)]
        mine["count"] = (max(have) if have else 0) + F.MORE[stage]
    F.save_state(item_id, film.state)
    return {"ok": True}


@api.post("/film/{item_id}/volume")
def volume(item_id: str, body: dict = Body(...)):
    s = store.get("stories", item_id)
    gain = round(number(body.get("gain"), -30, 12))
    if body.get("story") in ("music_gain", "cut_gain"):
        s[body["story"]] = gain
    for scene in s["scenes"]:
        if scene["id"] == body.get("scene"):
            scene["background_gain"] = gain
        for shot in scene["shots"]:
            if shot["id"] == body.get("shot"):
                if body.get("index") is None:
                    shot["make_gain"] = gain
                else:
                    shot["sounds"][int(number(body["index"], 0, len(shot["sounds"]) - 1))]["gain"] = gain
    store.save("stories", s)
    return {"ok": True}


@api.post("/film/{item_id}/rough")
async def rough(item_id: str):
    dest = await run_in_threadpool(lambda: mix.rough(Film(item_id)))
    return {"file": f"{item_id}/rough.mp4", "at": int(dest.stat().st_mtime)}


# --- finishing and cleanup ----------------------------------------------------

PARTS = {"voice": "Voice takes", "place": "Backgrounds", "view": "Camera views", "picture": "Pictures", "clip": "Sample clips", "sound": "Sound options", "big": "Enlarged clips"}


@api.get("/film/{item_id}/cleanup")
def cleanup_list(item_id: str):
    store.get("stories", item_id)
    groups, final_size = {}, 0
    for f in F.home(item_id).rglob("*"):
        if f.is_file():
            if f.name == "final.mp4":
                final_size = f.stat().st_size
                continue
            name = PARTS.get(f.stem.split("_")[0].split(".")[0], "Drafts and notes")
            row = groups.setdefault(name, {"name": name, "files": 0, "bytes": 0})
            row["files"] += f.suffix not in (".key", ".json")  # small notes about a file are not worth counting
            row["bytes"] += f.stat().st_size
    return {"rows": sorted(groups.values(), key=lambda r: -r["bytes"]), "bytes": sum(r["bytes"] for r in groups.values()),
            "final": final_size}


@api.post("/film/{item_id}/accept")
def accept(item_id: str):
    """Keep the final video, then delete every temporary part of this story."""
    idle(item_id)
    film = Film(item_id)
    if not (film.home / "final.mp4").exists() or not final.is_current(film):
        raise Problem("The final video does not match the story any more. Render it again first.")
    info = F.P.read_json(film.home / "final.json", {}) or {}
    video, folder = store.new_id(), store.root("videos")
    folder.mkdir(parents=True, exist_ok=True)
    os.replace(film.home / "final.mp4", folder / f"{video}.mp4")
    if (film.home / "final.jpg").exists():
        os.replace(film.home / "final.jpg", folder / f"{video}.jpg")
    store.save("videos", {"id": video, "title": film.story["title"], "story": item_id, **info})
    return {"video": video, "freed": store.remove(film.home)}


@api.post("/film/{item_id}/discard")
def discard(item_id: str):
    idle(item_id)
    store.get("stories", item_id)
    return {"freed": store.remove(F.home(item_id)) if F.home(item_id).exists() else 0}


@api.get("/videos")
def videos():
    return [{**v, "bytes": store.size(store.root("videos") / f"{v['id']}.mp4")} for v in store.all_items("videos")]


@api.patch("/videos/{item_id}")
def rename_video(item_id: str, body: dict = Body(...)):
    v = store.get("videos", item_id)
    v["title"] = text(body.get("title"), 100, "title")
    return store.save("videos", v)


@api.post("/videos/{item_id}/show")
def show_video(item_id: str):
    store.get("videos", item_id)
    subprocess.Popen(["explorer", "/select,", str(store.root("videos") / f"{item_id}.mp4")])
    return {"ok": True}


@api.delete("/videos/{item_id}")
def delete_video(item_id: str):
    return {"freed": store.delete("videos", item_id)}
