"""Everything the studio keeps: voices, characters, sounds, stories, their temporary work, and videos."""
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from lib import process as P

DATA = Path(os.environ.get("STUDIO_DATA_DIR", P.ROOT)).resolve()
KINDS = ("voices", "characters", "sounds")


class Problem(Exception):
    """Something the person can fix. The message is shown as it is."""


def root(kind) -> Path:
    if kind in KINDS:
        return DATA / "library" / kind
    if kind in ("stories", "work", "videos"):
        return DATA / kind
    raise Problem("Unknown kind of item")


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def folder(kind, item_id) -> Path:
    if not re.fullmatch(r"[0-9a-f]{10}", str(item_id)):
        raise Problem("That item does not exist")
    return root(kind) / item_id


def inside(path: Path) -> Path:
    """The path, only if it is really inside one of the studio's own folders (links are followed first)."""
    real = Path(path).resolve()
    if not any(real != base and real.is_relative_to(base) for base in (root(k).resolve() for k in
                                                                       (*KINDS, "stories", "work", "videos"))):
        raise Problem("That path is outside the studio's folders")
    return real


def file(kind, item_id) -> Path:
    if kind == "videos":
        folder(kind, item_id)
        return root(kind) / f"{item_id}.json"
    return folder(kind, item_id) / "item.json"


def get(kind, item_id) -> dict:
    data = P.read_json(file(kind, item_id))
    if data is None:
        raise Problem("That item does not exist")
    return data


def save(kind, data) -> dict:
    data["updated"] = time.time()
    data.setdefault("created", data["updated"])
    P.write_json(file(kind, data["id"]), data)
    return data


def create(kind, **fields) -> dict:
    return save(kind, {"id": new_id(), **fields})


def all_items(kind) -> list[dict]:
    pattern = "*.json" if kind == "videos" else "*/item.json"
    items = [P.read_json(p) for p in root(kind).glob(pattern)]
    return sorted((i for i in items if i), key=lambda i: -i.get("created", 0))


def shots(story):
    return [shot for scene in story.get("scenes", []) for shot in scene.get("shots", [])]


def used_by(kind, item_id) -> list[str]:
    """Names of the things that would break if this item disappeared."""
    names = []
    if kind == "voices":
        names += [f"character {c.get('name') or 'without a name'}" for c in all_items("characters")
                  if c.get("voice") == item_id]
    if kind in KINDS:
        for story in all_items("stories"):
            uses = {
                "voices": lambda: item_id == story.get("narrator"),
                "characters": lambda: any(item_id in s.get("characters", []) or item_id == s.get("speaker")
                                          for s in shots(story)) or item_id in story.get("characters", []),
                "sounds": lambda: any(item_id == sc.get("background") for sc in story.get("scenes", []))
                or item_id in (story.get("music"), story.get("cut_sound"))
                or any(item_id == e.get("sound") for s in shots(story) for e in s.get("sounds", [])),
            }[kind]()
            if uses:
                names.append(f"story {story.get('title') or 'without a title'}")
    return names


def remove(path: Path) -> int:
    """Delete one studio file or folder for good. Returns the bytes freed."""
    real = inside(path)
    freed = size(real)
    if real.is_dir():
        shutil.rmtree(real)
    else:
        real.unlink(missing_ok=True)
    return freed


def delete(kind, item_id) -> int:
    get(kind, item_id)
    users = used_by(kind, item_id)
    if users:
        raise Problem("Still used by " + ", ".join(users) + ". Replace it there first.")
    if kind == "videos":
        return sum(remove(root("videos") / f"{item_id}.{end}") for end in ("mp4", "jpg", "json"))
    freed = remove(folder(kind, item_id))
    if kind == "stories" and folder("work", item_id).exists():
        freed += remove(folder("work", item_id))
    return freed


def size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.exists() else 0


def storage() -> list[dict]:
    rows = [("Voices", root("voices")), ("Characters", root("characters")), ("Sounds", root("sounds")),
            ("Stories", root("stories")), ("Work in progress", root("work")), ("Finished videos", root("videos")),
            ("AI models", P.ROOT / "tools" / "ComfyUI" / "models"), ("Voice models", P.ROOT / "tools" / "voice-models"),
            ("Download cache", P.ROOT / "tools" / "cache")]
    return [{"name": n, "bytes": size(p)} for n, p in rows]
