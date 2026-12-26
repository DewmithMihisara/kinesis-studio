"""How a story becomes shots: checks, prompts, lengths, and which generated parts still match the story.

The story holds what the person wrote. Choices and approvals live in work/<story>/state.json, and every generated file
has a key made from everything that went into it. Change the text of one shot and only that shot's keys change.
"""
import math
import re

from lib import graphs, manifest
from lib import process as P
from studio import audio, store

LEAD = 0.3  # seconds of picture before a line starts
TAIL = 0.4
FPS = 24
# "place" is the empty background of a scene, "view" is that same place from another camera. The rest belong to a shot.
STAGES = ("voice", "place", "view", "picture", "clip", "sound")
FIRST = {"voice": 2, "place": 4, "view": 1, "picture": 4, "clip": 1, "sound": 3}  # options made at first
MORE = {"voice": 2, "place": 2, "view": 1, "picture": 2, "clip": 1, "sound": 2}  # extra options for each Redo
SUFFIX = {"voice": "wav", "place": "png", "view": "png", "picture": "png", "clip": "mp4", "sound": "flac"}
# Degrees around the place, degrees up or down, and how far to step in. Front is the approved background itself.
CAMERAS = {
    "front": ("Front", None),
    "left": ("From the left", {"turn": 24, "closer": 0.12}),
    "right": ("From the right", {"turn": -24, "closer": 0.12}),
    "high": ("From above", {"tilt": -22}),
    "low": ("From below", {"tilt": 16}),
}
SPEECH = ("none", "narrator", "off", "on", "same")  # "same": the line of an earlier shot keeps going over this picture
PACES = ("normal", "fast")
MOVES = ("auto", "still", "push", "punch", "shake", "tilt")
EDGE = 0.04  # fast talk: seconds of picture before and after a line
PRE = 0.25  # a clip in a fast cut is made a little longer at the start, so the cut lands on movement, not on a still picture
SHORTEST = 0.4  # seconds a picture stays on screen, at least
TALK_LIMIT = 6.0
LETTERS = 17  # letters spoken per second, measured on the sample and rounded down
FRAMING = {
    "wide": ("Wide shot, the whole body is visible", ("front", "three_quarter")),
    "medium": ("Medium shot: large and near the camera, cut off at the waist by the bottom edge of the picture, so no legs or feet are visible", ("three_quarter", "face")),
    "close": ("Close-up: very near the camera, the head and shoulders fill the height of the picture and are cut off at the chest by the bottom edge", ("face", "three_quarter")),
    "side": ("Medium shot in side view: large and near the camera, cut off at the waist by the bottom edge of the picture", ("side", "three_quarter")),
    "detail": ("Extreme close view of the hands and the object only, filling the picture. The face is outside the picture", ("front", "three_quarter")),
    "action": ("Dynamic action shot with a very wide lens, very near to him or her and tilted: strong foreshortening, the body leans or leaps diagonally "
               "across the picture, the nearest hand is very large in front of the camera, clothes fly in the wind, a pose full of energy", ("face", "front")),
    "behind": ("Shot from behind: the back is towards the camera and the face is not visible", ("back", "three_quarter")),
}
CROP = {"wide": 1, "medium": 0.85, "close": 0.65, "side": 0.85, "detail": 0.45, "action": 0.9, "behind": 0.85}  # part of the background a shot shows
BLUR = {"wide": 0, "medium": 2.5, "close": 6, "side": 2.5, "detail": 8, "action": 1.5, "behind": 2.5}  # how soft the place is behind the character
# Which of the character's face pictures fits the words of a shot. The first match counts.
MOODS = (("smirk", r"smirk|cocky|confident|raised eyebrow|eyebrow raised|cool|sly"), ("happy", r"smil|grin|laugh|happy|joy|cheer"),
         ("worried", r"worr|scared|afraid|nervous|shock|surpris|sad"), ("determined", r"determined|angry|serious|focus|glare|stern"))
MOTION_STYLE = "The camera does not move. The background and every object in it stay exactly in place. Consistent character design, smooth natural movement."
ACTION_STYLE = ("The camera leans a little and comes slightly closer. It stays in the same place: the walls, windows, furniture and the bright coloured "
                "light stay exactly the same the whole time. Consistent character design, dynamic full-body action, big fast smooth movement.")
KEEP_PLACE = ("Reference image 1 is the finished background: keep it exactly as it is, the same camera, furniture, objects, colours and light, "
              "with nothing added, removed or moved")

HELD = re.compile(r"\b(?:hold(?:s|ing)?|check(?:s|ing)?|carr(?:ies|ying)|eat(?:s|ing)?|drink(?:s|ing)?|us(?:es|ing)|grab(?:s|bing)?)\s+"
                  r"((?:an?|the|his|her|their|its)\s+[^,.;]+?)(?=\s+(?:in|with|and|while|as|on|at|to|near|from|lower|higher|up|down)\b|[,.;]|$)", re.I)


def held(text):
    """Things the story says are in someone's hands."""
    return list(dict.fromkeys(m.group(1) for m in HELD.finditer(text)))


def config():
    return P.read_json(P.ROOT / "config" / "style.json")


def group(story, shot):
    """The shots that share one line: the shot with the line, then every shot right after it where the line keeps going."""
    for scene in story["scenes"]:
        shots = scene["shots"]
        for i, s in enumerate(shots):
            if s["id"] == shot["id"]:
                first = i
                while first and shots[first]["speech"] == "same":
                    first -= 1
                last = first + 1
                while last < len(shots) and shots[last]["speech"] == "same":
                    last += 1
                return shots[first:last]
    return [shot]


def talks(story, shot):
    """Is the speaker's mouth seen moving in this shot?"""
    return shot["speech"] == "on" or shot["speech"] == "same" and bool(shot.get("lips")) and group(story, shot)[0]["speech"] in ("on", "off")


def is_tight(story, shot):
    """Is this shot cut to the line, without the extra time a normal shot has around it?"""
    return shot["speech"] == "same" or shot["speech"] != "none" and (story.get("pace") == "fast" or len(group(story, shot)) > 1)


def picture_limit(story, shot):
    """The longest time this picture can stay on screen."""
    if talks(story, shot):
        return TALK_LIMIT
    return round(81 / 16 - (PRE if is_tight(story, shot) else manifest.PAD), 1)


def line_limit(story, shot):
    return round(sum(picture_limit(story, s) for s in group(story, shot)), 1)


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
    if any(story.get(k) and story[k] not in sounds for k in ("music", "cut_sound")):
        bad("The music or the sound on cuts no longer exists. Choose another one in the story settings.")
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
            if s["speech"] == "same":
                lead = group(story, s)[0]
                if lead["speech"] in ("same", "none"):
                    fix("no line comes before it in this scene. Choose who speaks, or make it a silent shot.")
                elif s.get("lips") and lead["speech"] == "narrator":
                    fix("the narrator is never seen, so the mouth cannot move. Turn off the moving mouth.")
                elif s.get("lips") and lead["speaker"] not in s["characters"]:
                    fix("add the person who speaks to the picture, or turn off the moving mouth.")
            for c in s["characters"]:
                if not people.get(c, {}).get("ready"):
                    fix(f"{people[c]['name']} still needs the extra views. Draw them on the Characters page." if c in people
                        else "a character no longer exists.")
            if s["speech"] not in ("none", "same"):
                if not s["text"]:
                    fix("write the line, or choose no speech.")
                if spoken_guess(s["text"]) > line_limit(story, s):
                    fix(f"the line is about {spoken_guess(s['text']):.0f} seconds. "
                        + (f"Split it into two shots of up to {line_limit(story, s):.0f} seconds." if len(group(story, s)) == 1 else
                           f"These pictures can show {line_limit(story, s):.0f}. Add another shot where the line keeps going."))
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


def set_cameras(story):
    """Give each shot without a camera its own angle, so the shots of a scene differ."""
    for scene in story["scenes"]:
        for i, s in enumerate(scene["shots"]):
            if s.get("camera") not in CAMERAS:
                s["camera"] = list(CAMERAS)[i % len(CAMERAS)]
    return story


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
        self.story = set_cameras(store.get("stories", story_id))
        self.id, self.state, self.home = story_id, load_state(story_id), home(story_id)
        self.voices = {v["id"]: v for v in store.all_items("voices")}
        self.people = {c["id"]: c for c in store.all_items("characters")}
        self.shots = store.shots(self.story)
        self.fast, self._beats = self.story.get("pace") == "fast", {}
        self.steady = bool(self.story.get("steady"))  # characters are placed on the untouched background
        self.scene_of = {s["id"]: sc for sc in self.story["scenes"] for s in sc["shots"]}

        self.places, self.views = [], []
        for number, sc in enumerate(self.story["scenes"], 1):
            if not sc["shots"]:
                continue
            base = {"scene": sc, "number": number, "seed": int(sc["id"], 16) % 10 ** 8}
            self.places.append({**base, "id": sc["id"]})
            used = {s["camera"] for s in sc["shots"]}
            self.views += [{**base, "id": f"{sc['id']}_{c}", "camera": c} for c in CAMERAS if c in used and c != "front"]

    def items(self, stage):
        """What a stage makes files for: scenes, camera views or shots."""
        return {"place": self.places, "view": self.views}.get(stage, self.shots)

    def item(self, stage, item_id):
        found = next((s for s in self.items(stage) if s["id"] == item_id), None)
        if not found:
            raise store.Problem("That part of the story no longer exists.")
        return found

    def place_of(self, item):
        scene = item.get("scene") or self.scene_of[item["id"]]
        return self.item("place", scene["id"])

    def background(self, shot):
        """The approved background for this shot, seen from its camera, or None."""
        place = self.place_of(shot)
        if shot["camera"] == "front":
            return self.picked(place, "place")
        return self.picked(self.item("view", f"{place['id']}_{shot['camera']}"), "view")

    def path(self, shot, stage, n):
        return self.home / shot["id"] / f"{stage}_{n}.{SUFFIX[stage]}"

    # What each stage needs ------------------------------------------------

    def needs(self, shot, stage):
        return shot["speech"] not in ("none", "same") if stage == "voice" else bool(shot["make_sound"]) if stage == "sound" else True

    def lead(self, shot):
        """The shot whose line is heard in this one."""
        return group(self.story, shot)[0]

    def talks(self, shot):
        return talks(self.story, shot)

    def line_limit(self, shot):
        return line_limit(self.story, shot)

    def speaker(self, shot):
        return self.lead(shot)["speaker"]

    def voice_file(self, shot):
        """The approved recording heard in this shot, or None."""
        return None if self.lead(shot)["speech"] in ("none", "same") else self.picked(self.lead(shot), "voice")

    def voice_of(self, shot):
        if shot["speech"] == "narrator":
            return self.voices.get(self.story["narrator"])
        return self.voices.get(self.people.get(shot["speaker"], {}).get("voice"))

    def refs(self, shot):
        """(files, text that says who is in which reference picture)"""
        files, who, two = [], [], len(shot["characters"]) > 1
        for cid in shot["characters"]:
            c = self.people[cid]
            views = [self.mood(cid, shot) if v == "face" else v for v in FRAMING[shot["framing"]][1]]
            mine = [store.folder("characters", cid) / f"{v}.png" for v in views]
            at = f"reference images {len(files) + 2} and {len(files) + 3}"  # number 1 is the background
            files += mine
            who.append(f"{c['name']} is the character in {at}: {c['description']}")
        text = ""
        if who:
            text = (". ".join(who) + ". Keep exactly the same face, hair, outfit and colours as in the reference images. "
                    + (f"Exactly {len(who)} characters, each appearing once. " if two else f"{self.people[shot['characters'][0]]['name']} appears only once. ")
                    + "Leave out the plain studio background of those pictures. ")
        return files, text

    def mood(self, cid, shot):
        """The face picture that fits what this shot says, if it was drawn."""
        if self.steady:
            for name, words in MOODS:
                if re.search(words, f"{shot['see']} {shot['move']}", re.I) and (store.folder("characters", cid) / f"{name}.png").exists():
                    return name
        return "face"

    def cut_out(self, shot):
        """In a close view of a hand, the cut-out tool keeps the object and loses the hand, so that picture is used as it was drawn."""
        return self.steady and bool(shot["characters"]) and shot["framing"] != "detail"

    def picture_prompt(self, shot):
        talk = ""
        if self.talks(shot):
            talk = f"{self.people[self.speaker(shot)]['name']} faces the camera with the face large and clearly lit, mouth closed. "
        see = shot["see"].rstrip(".")
        if not shot["characters"]:
            return f"{KEEP_PLACE}, except for this: {see}. {self.story['look']}"
        who = "one character" if len(shot["characters"]) == 1 else "two characters"
        if self.steady and shot["framing"] == "detail":
            return (f"Macro photograph style framing with a very shallow depth of field. {see}. The hands and the object are sharp and large. "
                    "Everything behind them is reference image 1, which is completely out of focus: keep it as the same smooth blur, "
                    "with no sharp edges and no recognisable objects in it. Only the hand and forearm are in the picture. Nobody stands in the background. "
                    f"{self.refs(shot)[1]}{self.story['look']}")
        return (f"Add {who} to reference image 1. {KEEP_PLACE}. {FRAMING[shot['framing']][0]}. {see}. {talk}"
                f"The light of the place falls on them{': ' + self.scene_of[shot['id']]['time'].rstrip('.') if self.steady else ''}. {self.refs(shot)[1]}{self.story['look']}")

    def place_prompt(self, place):
        scene = place["scene"]
        return (f"An empty place with no people and no animals. Eye-level wide view of the whole place. {scene['place'].rstrip('.')}. "
                f"{scene['time']}. {self.story['look']}")

    def view_prompt(self):
        return ("Finish this picture of an empty place. The blurred, smeared areas are unfinished: paint them as a plain continuation of "
                "the surface right next to them. Do not add any new object, furniture, picture, lamp, window, person or animal. "
                f"Everything else stays exactly the same. {self.story['look']}")

    def clip_prompt(self, shot):
        if self.talks(shot):
            speak = f"{self.people[self.speaker(shot)]['name']} speaks with clear, natural mouth movement. "
        else:
            speak = "Nobody speaks and mouths stay closed. " if shot["characters"] else ""
        keep = ""
        if self.steady and shot["characters"]:  # otherwise the video model lets things vanish from the hands
            things = held(shot["see"])
            keep = f"{' and '.join(things)[:1].upper()}{' and '.join(things)[1:]} stays in the hand and in view the whole time. " if things else ""
        return f"{shot['move'].rstrip('.')}. {speak}{keep}{ACTION_STYLE if shot['framing'] == 'action' else MOTION_STYLE}"

    # Keys: a file is current only while its key matches -------------------

    def key(self, shot, stage, n):
        if stage == "voice":
            v = self.voice_of(shot)
            sample = [] if not v or v.get("builtin") else [store.folder("voices", v["id"]) / "sample.wav"]
            if not v or not all(f.exists() for f in sample):
                return None
            return manifest.fingerprint("chatterbox", v["exaggeration"], v["cfg_weight"], shot["text"], n, *(["tight 1", *(["lively 2"] if n % 2 == 0 else [])] if self.fast else []), files=sample)
        if stage == "picture":
            if any(not self.people.get(c, {}).get("ready") for c in {*shot["characters"], *([self.speaker(shot)] if self.talks(shot) else [])}):
                return None
            behind = self.background(shot)
            return behind and manifest.fingerprint("klein-9b-q4 on background", self.picture_prompt(shot), CROP[shot["framing"]], shot["seed"], n,
                                                   *(["placed 1", BLUR[shot["framing"]]] if self.cut_out(shot) else ["soft place", BLUR["detail"]] if self.steady and shot["framing"] == "detail" else []), files=[behind, *self.refs(shot)[0]])
        if stage == "place":
            return manifest.fingerprint("klein-9b-q4", self.place_prompt(shot), shot["seed"], n) if shot["scene"]["place"] else None
        if stage == "view":
            front = self.picked(self.place_of(shot), "place")
            return front and manifest.fingerprint("moge-3 klein-9b-q4 2", self.view_prompt(), CAMERAS[shot["camera"]][1], shot["seed"], n, files=[front])
        if stage == "clip":
            still, voice = self.picked(shot, "picture"), self.voice_file(shot)
            if not still or shot["speech"] != "none" and not voice:
                return None
            talk = self.talks(shot)
            return manifest.fingerprint("infinitetalk" if talk else "wan2.2-q4ks", self.clip_prompt(shot), self.frames(shot), shot["seed"], n,
                                        *([self.voice_at(shot)] if talk and self.tight(shot) else []), *(["moves first 1", self.moves_first(shot)] if self.moves_first(shot) else []), files=[still] + ([voice] if talk else []))
        clip = self.picked(shot, "clip")
        return clip and manifest.fingerprint("mmaudio", shot["make_sound"], shot["seed"], n, files=[clip])

    def current(self, shot, stage, n):
        key = self.key(shot, stage, n)
        return bool(key) and manifest.current(self.path(shot, stage, n), key)

    def picked(self, shot, stage):
        """The approved file for this stage, or None. Approval lapses when the file no longer matches the story."""
        n = choice(self.state, shot["id"], stage).get("pick")
        return self.path(shot, stage, n) if n and self.current(shot, stage, n) else None

    def waits(self, item, stage):
        """The earlier stage that must be approved before this one can be made, or None."""
        if stage == "view":
            return None if self.picked(self.place_of(item), "place") else "place"
        if stage == "picture":
            return None if self.background(item) else "view" if self.picked(self.place_of(item), "place") else "place"
        if stage == "clip":
            return "voice" if item["speech"] != "none" and not self.voice_file(item) else None if self.picked(item, "picture") else "picture"
        return "clip" if stage == "sound" and not self.picked(item, "clip") else None

    def missing(self, stage, shot_id=None):
        """[(item, n)] still to make. An approved stage needs nothing more."""
        out = []
        for s in self.items(stage):
            if shot_id and s["id"] != shot_id or not self.needs(s, stage) or self.picked(s, stage):
                continue
            out += [(s, n) for n in range(1, count(self.state, s["id"], stage) + 1)
                    if self.key(s, stage, n) and not self.current(s, stage, n)]
        return out

    def approved(self, stage):
        return all(self.picked(s, stage) for s in self.items(stage) if self.needs(s, stage))

    # Lengths --------------------------------------------------------------

    def spoken(self, shot):
        voice = self.voice_file(shot)
        return (P.read_json(voice.with_suffix(".json"), {}) or {}).get("seconds") if voice else None

    def frames(self, shot):
        """Frames in the made clip: 25 a second for lip-sync, 16 for the rest."""
        if self.tight(shot):
            need = PRE + self.seconds(shot)
            if self.talks(shot):
                return max(33, math.ceil(need * graphs.TALK_FPS) + 1)
            return min(81, max(33, math.ceil(need * 16 / 4) * 4 + 1))
        if shot["speech"] == "none":
            return min(81, math.ceil((shot["seconds"] * 16 - 1) / 4) * 4 + 1)
        if shot["speech"] == "on":
            return math.ceil((LEAD + self.spoken(shot) + TAIL) * graphs.TALK_FPS)
        return manifest.frames_for(self.spoken(shot))

    def moves_first(self, shot):
        """Frames of the movement clip that a talking shot starts from, or None. Lip-sync alone lets the hands drop."""
        if not self.steady or not self.talks(shot):
            return None
        windows = graphs.talk_windows(self.frames(shot))
        length = sum(windows) - graphs.TALK_OVERLAP * (len(windows) - 1)
        need = max(33, math.ceil(length / graphs.TALK_FPS * 16 / 4) * 4 + 1)
        return need if need <= 81 else None  # the movement model makes at most 5 seconds

    def move_prompt(self, shot):
        name = self.people[self.speaker(shot)]["name"]
        return self.clip_prompt(shot).replace(f"{name} speaks with clear, natural mouth movement.", f"{name} talks.")

    def seconds(self, shot):
        """How long the shot is seen."""
        if self.tight(shot):
            start, end = self.beats(shot)[shot["id"]]
            return (end - start) / FPS
        return self.frames(shot) / (graphs.TALK_FPS if shot["speech"] == "on" else 16)

    def guess_seconds(self, shot):
        if shot["speech"] == "none":
            return shot["seconds"]
        if self.tight(shot):
            return self.seconds(shot)
        return (self.spoken(shot) or spoken_guess(shot["text"])) + manifest.PAD

    # Fast cuts --------------------------------------------------------------

    def tight(self, shot):
        return is_tight(self.story, shot)

    def edges(self):
        """Seconds of picture before and after a line."""
        return (EDGE, EDGE) if self.fast else (LEAD, TAIL)

    def lead_in(self, shot):
        """Seconds from the start of a shot with a line to its first word."""
        return self.edges()[0]

    def offset(self, shot):
        """Seconds at the start of the clip that are never shown."""
        return PRE if self.tight(shot) else 0

    def voice_at(self, shot):
        """The second in the clip at which the recording starts. Below zero when the shot begins in the middle of the line."""
        if not self.tight(shot):
            return self.lead_in(shot)
        return round(PRE + self.lead_in(shot) - self.beats(shot)[shot["id"]][0] / FPS, 4)

    def words(self, lead):
        """(length of the line, the second each word starts): measured once a take is approved, estimated before that."""
        voice, mine = self.voice_file(lead), audio.split_words(lead["text"])
        facts = P.read_json(voice.with_suffix(".json"), {}) if voice else {}
        length = facts.get("seconds") or max(0.3, spoken_guess(lead["text"]))
        times = facts.get("words") or []
        return length, times if len(times) == len(mine) else audio.fill_times(mine, {0: 0.0, len(mine): length})

    def beats(self, shot):
        """{shot id: (first frame, end frame)} for the shots that share a line, counted from where the first one starts."""
        shots = group(self.story, shot)
        lead = shots[0]
        if lead["id"] not in self._beats:
            length, starts = self.words(lead)
            words, (before, after) = audio.split_words(lead["text"]), self.edges()
            total, cuts, at, word = math.ceil((before + length + after) * FPS), [0], 0.0, 0
            for i, s in enumerate(shots[1:], 1):
                left = len(shots) - i  # pictures still to place, this one included
                free = range(word + 1, len(words) - left + 1)
                if s.get("cut") in free:
                    word = s["cut"]
                elif free:  # an even share of the line, and rather after a comma or a full stop
                    goal = at + (length - at) / (left + 1)
                    word = min(free, key=lambda w: abs(starts[w] - goal) - (0.3 if words[w - 1][-1] in ".,!?;:\u2014\u2013\u2026" else 0))
                at = starts[word] if free else at + (length - at) / (left + 1)
                cuts.append(round((before + at - EDGE) * FPS))
            least = round(SHORTEST * FPS)
            for i in range(1, len(cuts)):
                cuts[i] = max(cuts[i], cuts[i - 1] + least)
            total = max(total, cuts[-1] + least)
            self._beats[lead["id"]] = {s["id"]: (a, b) for s, a, b in zip(shots, cuts, cuts[1:] + [total])}
        return self._beats[lead["id"]]

    def camera_move(self, shot):
        """[kind, how much closer, height of the point it moves to, frame of the punch-in], or None for a still camera."""
        kind, frames = shot.get("push") or "auto", round(self.seconds(shot) * FPS)
        if kind == "auto":
            if not self.fast:
                return None
            number = [s["id"] for s in self.shots].index(shot["id"])
            kind = "punch" if self.talks(shot) and frames >= 2 * FPS else \
                "push" if number % 2 == 0 or shot["framing"] in ("close", "detail") else "shake"
        if kind == "still":
            return None
        at = frames // 2
        if kind == "punch" and self.tight(shot):  # on the word nearest to the middle
            start = self.beats(shot)[shot["id"]][0]
            words = [round((self.lead_in(shot) + t - EDGE) * FPS) - start for t in self.words(self.lead(shot))[1]]
            at = min([w for w in words if 8 <= w <= frames - 8] or [at], key=lambda w: abs(w - frames / 2))
        return [kind, {"push": 1.08, "punch": 1.22, "shake": 1.05, "tilt": 1.19}[kind], 0.3 if self.talks(shot) else 0.45, at]

    def problems(self):
        """What the story still needs, and pictures that would have to stay longer than a clip can be."""
        out = check(self.story)
        if not out:
            for number, s in enumerate(self.shots, 1):
                if self.tight(s) and self.seconds(s) > picture_limit(self.story, s) + 0.1:
                    out.append({"text": f"Shot {number}: this picture would stay for {self.seconds(s):.1f} seconds, and the limit is "
                                        f"{picture_limit(self.story, s):.1f}. Start the next picture earlier, or add another one.",
                                "shot": s["id"], "scene": None})
        return out

    def drop_stale(self, shot, stage):
        """Delete options that no longer match the story, so old versions do not pile up."""
        for f in (self.home / shot["id"]).glob(f"{stage}_*.{SUFFIX[stage]}"):
            n = f.stem.rsplit("_", 1)[1]
            if n.isdigit() and self.key(shot, stage, int(n)) and not self.current(shot, stage, int(n)):
                for old in (f, f.with_name(f.name + ".key"), f.with_suffix(".json")):
                    if old.exists():
                        store.remove(old)

    # For the page ---------------------------------------------------------

    def options(self, item, stage):
        if not self.needs(item, stage):
            return {"needed": False, "approved": True, "options": []}
        options = []
        for n in range(1, count(self.state, item["id"], stage) + 1):
            if self.current(item, stage, n):
                f = self.path(item, stage, n)
                options.append({"n": n, "file": f.relative_to(store.root("work")).as_posix(),
                                "at": int(f.stat().st_mtime), **(P.read_json(f.with_suffix(".json"), {}) or {})})
        pick = choice(self.state, item["id"], stage).get("pick")
        return {"needed": True, "options": options, "wanted": count(self.state, item["id"], stage), "waits": self.waits(item, stage),
                "pick": pick if any(o["n"] == pick for o in options) else None, "approved": bool(self.picked(item, stage))}

    def heard_in(self, shot):
        """The recording that plays with this shot's clip, and when it starts."""
        f = self.voice_file(shot)
        return f and {"file": f.relative_to(store.root("work")).as_posix(), "at": int(f.stat().st_mtime), "starts": self.voice_at(shot)}

    def view(self):
        shots, names = [], {s["id"]: s["name"] for s in store.all_items("sounds")}
        for number, s in enumerate(self.shots, 1):
            shots.append({"id": s["id"], "number": number, "see": s["see"], "move": s["move"], "speech": s["speech"], "text": s["text"],
                          "camera": CAMERAS[s["camera"]][0], "scene": self.scene_of[s["id"]]["id"],
                          "make_sound": s["make_sound"], "sounds": [{**e, "name": names.get(e["sound"], "Missing sound")} for e in s["sounds"]],
                          "gain": s["make_gain"], "seconds": round(self.guess_seconds(s), 1),
                          "speaker": "Narrator" if s["speech"] == "narrator" else self.people.get(s["speaker"], {}).get("name"),
                          "voice": self.heard_in(s),
                          "stages": {st: self.options(s, st) for st in ("voice", "picture", "clip", "sound")}})
        scenes = [{"id": sc["id"], "number": n, "background": names.get(sc["background"]), "gain": sc["background_gain"]}
                  for n, sc in enumerate(self.story["scenes"], 1)]
        places = [{"id": p["id"], "number": p["number"], "scene": p["id"], "name": f"Scene {p['number']}", "place": p["scene"]["place"],
                   "stages": {"place": self.options(p, "place")}} for p in self.places]
        views = [{"id": v["id"], "number": v["number"], "scene": v["scene"]["id"], "name": f"Scene {v['number']}, {CAMERAS[v['camera']][0].lower()}",
                  "place": v["scene"]["place"], "stages": {"view": self.options(v, "view")}} for v in self.views]
        return {"story": {"id": self.id, "title": self.story["title"]}, "lead": LEAD,
                "music": [{"key": k + "_gain", "name": names.get(self.story[k]), "gain": self.story.get(k + "_gain", 0)} for k in ["music"] if self.story.get(k)]
                + [{"key": "cut_gain", "name": names.get(self.story["cut_sound"]), "gain": self.story.get("cut_gain", 0)}] * bool(self.story.get("cut_sound")), "scenes": scenes, "places": places, "views": views,
                "work": store.size(self.home), "shots": shots, "problems": self.problems(),
                "approved": {st: self.approved(st) for st in STAGES}}
