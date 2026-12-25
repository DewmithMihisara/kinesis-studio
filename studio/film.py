"""How a story becomes shots: checks, prompts, lengths, and which generated parts still match the story.

The story holds what the person wrote. Choices and approvals live in work/<story>/state.json, and every generated file
has a key made from everything that went into it. Change the text of one shot and only that shot's keys change.
"""
import math

from lib import graphs, manifest
from lib import process as P
from studio import store

LEAD = 0.3  # seconds of picture before a line starts
TAIL = 0.4
FPS = 24
STAGES = ("voice", "picture", "clip", "sound")
FIRST = {"voice": 2, "picture": 4, "clip": 1, "sound": 3}  # options made at first
MORE = {"voice": 2, "picture": 2, "clip": 1, "sound": 2}  # extra options for each Redo
SUFFIX = {"voice": "wav", "picture": "png", "clip": "mp4", "sound": "flac"}
SPEECH = ("none", "narrator", "off", "on")
TALK_LIMIT = 6.0
LETTERS = 17  # letters spoken per second, measured on the sample and rounded down
FRAMING = {
    "wide": ("Wide shot showing the whole place", ("front", "three_quarter")),
    "medium": ("Medium shot from the waist up", ("three_quarter", "face")),
    "close": ("Close-up, head and shoulders", ("face", "three_quarter")),
    "side": ("Medium shot from the side", ("side", "three_quarter")),
    "behind": ("Shot from behind", ("back", "three_quarter")),
}
MOTION_STYLE = "Consistent character design, smooth natural movement."


def config():
    return P.read_json(P.ROOT / "config" / "style.json")


def line_limit(shot):
    return TALK_LIMIT if shot["speech"] == "on" else round(81 / 16 - manifest.PAD, 1)


def spoken_guess(text):
    return round(len(text) / LETTERS, 1)


def check(story) -> list[dict]:
    """Everything that would stop this story from being made, in plain words."""
    out, voices = [], {v["id"]: v for v in store.all_items("voices")}
    people = {c["id"]: c for c in store.all_items("characters")}
    sounds = {s["id"] for s in store.all_items("sounds") if s.get("ready")}

    def bad(text, shot=None, scene=None):
        out.append({"text": text, "shot": shot, "scene": scene})
    if not story["scenes"] or not store.shots(story):
        bad("Add at least one shot.")
    if any(s["speech"] == "narrator" for s in store.shots(story)) and story["narrator"] not in voices:
        bad("Choose a voice for the narrator.")
    number = 0
    for n, scene in enumerate(story["scenes"], 1):
        if not scene["place"]:
            bad(f"Scene {n}: say where it takes place.", scene=scene["id"])
        if scene["background"] and scene["background"] not in sounds:
            bad(f"Scene {n}: the background sound no longer exists.", scene=scene["id"])
        for s in scene["shots"]:
            number += 1

            def fix(text):
                bad(f"Shot {number}: {text}", s["id"])
            if not s["see"]:
                fix("describe what we see.")
            if not s["move"]:
                fix("describe what moves.")
            for c in s["characters"]:
                if not people.get(c, {}).get("ready"):
                    fix(f"{people[c]['name']} still needs the extra views. Draw them on the Characters page." if c in people
                        else "a character no longer exists.")
            if s["speech"] != "none":
                if not s["text"]:
                    fix("write the line, or choose no speech.")
                if spoken_guess(s["text"]) > line_limit(s):
                    fix(f"the line is about {spoken_guess(s['text']):.0f} seconds. Split it into two shots of up to "
                        f"{line_limit(s):.0f} seconds.")
            if s["speech"] in ("on", "off"):
                who = people.get(s["speaker"])
                if not who:
                    fix("choose who speaks.")
                elif who.get("voice") not in voices:
                    fix(f"give {who['name']} a voice on the Characters page.")
                elif s["speech"] == "on" and s["speaker"] not in s["characters"]:
                    fix(f"{who['name']} speaks on screen, so add them to the shot.")
            if any(e["sound"] not in sounds for e in s["sounds"]):
                fix("a sound effect no longer exists.")
    return out


# --- state and files ----------------------------------------------------------

def home(story_id):
    return store.folder("work", story_id)


def load_state(story_id):
    return P.read_json(home(story_id) / "state.json", {}) or {}


def save_state(story_id, state):
    P.write_json(home(story_id) / "state.json", state)


def choice(state, shot_id, stage):
    return state.get(shot_id, {}).get(stage, {})


def count(state, shot_id, stage):
    return choice(state, shot_id, stage).get("count", FIRST[stage])


class Film:
    """One story with its files, as they are now."""

    def __init__(self, story_id):
        self.story = store.get("stories", story_id)
        self.id, self.state, self.home = story_id, load_state(story_id), home(story_id)
        self.voices = {v["id"]: v for v in store.all_items("voices")}
        self.people = {c["id"]: c for c in store.all_items("characters")}
        self.shots = store.shots(self.story)
        self.scene_of = {s["id"]: sc for sc in self.story["scenes"] for s in sc["shots"]}

    def shot(self, shot_id):
        found = next((s for s in self.shots if s["id"] == shot_id), None)
        if not found:
            raise store.Problem("That shot no longer exists.")
        return found

    def path(self, shot, stage, n):
        return self.home / shot["id"] / f"{stage}_{n}.{SUFFIX[stage]}"

    # What each stage needs ------------------------------------------------

    def needs(self, shot, stage):
        return {"voice": shot["speech"] != "none", "sound": bool(shot["make_sound"])}.get(stage, True)

    def voice_of(self, shot):
        if shot["speech"] == "narrator":
            return self.voices.get(self.story["narrator"])
        return self.voices.get(self.people.get(shot["speaker"], {}).get("voice"))

    def refs(self, shot):
        """(files, text that says who is in which reference picture)"""
        files, who, two = [], [], len(shot["characters"]) > 1
        for cid in shot["characters"]:
            c = self.people[cid]
            mine = [store.folder("characters", cid) / f"{v}.png" for v in FRAMING[shot["framing"]][1]]
            at = f"reference images {len(files) + 1} and {len(files) + 2}"
            files += mine
            who.append(f"{c['name']} is the character in {at}: {c['description']}")
        text = ""
        if who:
            text = (". ".join(who) + ". Keep exactly the same face, hair, outfit and colours as in the reference images. "
                    + (f"Exactly {len(who)} characters, each appearing once. " if two else f"{self.people[shot['characters'][0]]['name']} appears only once. ")
                    + "Replace the plain studio background with the scene described. ")
        return files, text

    def picture_prompt(self, shot):
        scene = self.scene_of[shot["id"]]
        talk = ""
        if shot["speech"] == "on":
            talk = f"{self.people[shot['speaker']]['name']} faces the camera with the face large and clearly lit, mouth closed. "
        return (f"{FRAMING[shot['framing']][0]}. {shot['see'].rstrip('.')}. Place: {scene['place']}, {scene['time']}. {talk}"
                f"{self.refs(shot)[1]}{self.story['look']}")

    def clip_prompt(self, shot):
        if shot["speech"] == "on":
            speak = f"{self.people[shot['speaker']]['name']} speaks with clear, natural mouth movement. "
        else:
            speak = "Nobody speaks and mouths stay closed. " if shot["characters"] else ""
        return f"{shot['move'].rstrip('.')}. {speak}{MOTION_STYLE}"

    # Keys: a file is current only while its key matches -------------------

    def key(self, shot, stage, n):
        if stage == "voice":
            v = self.voice_of(shot)
            sample = [] if not v or v.get("builtin") else [store.folder("voices", v["id"]) / "sample.wav"]
            if not v or not all(f.exists() for f in sample):
                return None
            return manifest.fingerprint("chatterbox", v["exaggeration"], v["cfg_weight"], shot["text"], n, files=sample)
        if stage == "picture":
            if any(not self.people.get(c, {}).get("ready") for c in {*shot["characters"], *([shot["speaker"]] if shot["speech"] == "on" else [])}):
                return None
            files, _ = self.refs(shot)
            return manifest.fingerprint("klein-9b-q4", self.picture_prompt(shot), shot["seed"], n, files=files)
        if stage == "clip":
            still, voice = self.picked(shot, "picture"), self.picked(shot, "voice")
            if not still or self.needs(shot, "voice") and not voice:
                return None
            files = [still] + ([voice] if shot["speech"] == "on" else [])
            return manifest.fingerprint("infinitetalk" if shot["speech"] == "on" else "wan2.2-q4ks", self.clip_prompt(shot),
                                        self.frames(shot), shot["seed"], n, files=files)
        clip = self.picked(shot, "clip")
        return clip and manifest.fingerprint("mmaudio", shot["make_sound"], shot["seed"], n, files=[clip])

    def current(self, shot, stage, n):
        key = self.key(shot, stage, n)
        return bool(key) and manifest.current(self.path(shot, stage, n), key)

    def picked(self, shot, stage):
        """The approved file for this stage, or None. Approval lapses when the file no longer matches the story."""
        n = choice(self.state, shot["id"], stage).get("pick")
        return self.path(shot, stage, n) if n and self.current(shot, stage, n) else None

    def missing(self, stage, shot_id=None):
        """[(shot, n)] still to make. An approved stage needs nothing more."""
        out = []
        for s in self.shots:
            if shot_id and s["id"] != shot_id or not self.needs(s, stage) or self.picked(s, stage):
                continue
            out += [(s, n) for n in range(1, count(self.state, s["id"], stage) + 1)
                    if self.key(s, stage, n) and not self.current(s, stage, n)]
        return out

    def approved(self, stage):
        return all(self.picked(s, stage) for s in self.shots if self.needs(s, stage))

    # Lengths --------------------------------------------------------------

    def spoken(self, shot):
        voice = self.picked(shot, "voice")
        return (P.read_json(voice.with_suffix(".json"), {}) or {}).get("seconds") if voice else None

    def frames(self, shot):
        """Frames in the made clip: 25 a second for lip-sync, 16 for the rest."""
        if shot["speech"] == "none":
            return min(81, math.ceil((shot["seconds"] * 16 - 1) / 4) * 4 + 1)
        if shot["speech"] == "on":
            return math.ceil((LEAD + self.spoken(shot) + TAIL) * graphs.TALK_FPS)
        return manifest.frames_for(self.spoken(shot))

    def seconds(self, shot):
        return self.frames(shot) / (graphs.TALK_FPS if shot["speech"] == "on" else 16)

    def guess_seconds(self, shot):
        if shot["speech"] == "none":
            return shot["seconds"]
        return (self.spoken(shot) or spoken_guess(shot["text"])) + manifest.PAD

    def drop_stale(self, shot, stage):
        """Delete options that no longer match the story, so old versions do not pile up."""
        for f in (self.home / shot["id"]).glob(f"{stage}_*.{SUFFIX[stage]}"):
            n = f.stem.rsplit("_", 1)[1]
            if n.isdigit() and self.key(shot, stage, int(n)) and not self.current(shot, stage, int(n)):
                for old in (f, f.with_name(f.name + ".key"), f.with_suffix(".json")):
                    if old.exists():
                        store.remove(old)

    # For the page ---------------------------------------------------------

    def view(self):
        shots, names = [], {s["id"]: s["name"] for s in store.all_items("sounds")}
        for number, s in enumerate(self.shots, 1):
            row = {"id": s["id"], "number": number, "see": s["see"], "move": s["move"], "speech": s["speech"], "text": s["text"],
                   "make_sound": s["make_sound"], "sounds": [{**e, "name": names.get(e["sound"], "Missing sound")} for e in s["sounds"]], "gain": s["make_gain"],
                   "speaker": "Narrator" if s["speech"] == "narrator" else self.people.get(s["speaker"], {}).get("name"),
                   "seconds": round(self.guess_seconds(s), 1), "stages": {}}
            for stage in STAGES:
                if not self.needs(s, stage):
                    row["stages"][stage] = {"needed": False, "approved": True, "options": []}
                    continue
                options = []
                for n in range(1, count(self.state, s["id"], stage) + 1):
                    if self.current(s, stage, n):
                        f = self.path(s, stage, n)
                        options.append({"n": n, "file": f.relative_to(store.root("work")).as_posix(),
                                        "at": int(f.stat().st_mtime), **(P.read_json(f.with_suffix(".json"), {}) or {})})
                pick = choice(self.state, s["id"], stage).get("pick")
                row["stages"][stage] = {"needed": True, "options": options, "wanted": count(self.state, s["id"], stage),
                                        "pick": pick if any(o["n"] == pick for o in options) else None,
                                        "approved": bool(self.picked(s, stage))}
            shots.append(row)
        scenes = [{"id": sc["id"], "number": n, "background": names.get(sc["background"]), "gain": sc["background_gain"]}
                  for n, sc in enumerate(self.story["scenes"], 1)]
        return {"story": {"id": self.id, "title": self.story["title"]}, "lead": LEAD, "scenes": scenes,
                "work": store.size(self.home), "shots": shots, "problems": check(self.story),
                "approved": {st: self.approved(st) for st in STAGES}}
