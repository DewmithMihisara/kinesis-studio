"""Suggests extra pictures for one spoken line, with fixed rules, so a talking shot becomes several quick cuts."""
import re

from studio import film as F
from studio import store
from studio.store import Problem

EACH = 1.5  # seconds per picture to aim for
HELD = re.compile(r"\b(?:hold(?:s|ing)?|check(?:s|ing)?|carr(?:ies|ying)|eat(?:s|ing)?|drink(?:s|ing)?|us(?:es|ing)|grab(?:s|bing)?)\s+"
                  r"((?:an?|the|his|her|their|its)\s+[^,.;]+?)(?=\s+(?:in|with|and|while|as|on|at|to|near|from|lower|higher|up|down)\b|[,.;]|$)", re.I)
SHOES = re.compile(r"\b(?:[\w-]+ )?(?:sneakers|shoes|boots|trainers|sandals)\b", re.I)


def held(text):
    """Things the story says are in someone's hands."""
    return list(dict.fromkeys(m.group(1) for m in HELD.finditer(text)))


def suggest(story, shot):
    if shot["speech"] in ("none", "same") or not shot["text"]:
        raise Problem("Choose the shot where the line starts. Extra pictures are made for a spoken line.")
    if len(F.group(story, shot)) > 1:
        raise Problem("This line already runs over several pictures.")
    count = min(4, round(F.spoken_guess(shot["text"]) / EACH) - 1)
    if count < 1:
        raise Problem("This line is short enough for one picture.")
    people = {c["id"]: c for c in store.all_items("characters")}
    who = people.get(shot["speaker"]) if shot["speech"] in ("on", "off") else people.get((shot["characters"] or [None])[0])
    ideas = pictures(shot, who)
    cameras = [c for c in ("front", "left", "right") if c != shot.get("camera")]
    return [{"id": store.new_id(), "characters": [], "speech": "same", "speaker": None, "text": "", "seconds": 3.0, "sounds": [],
             "make_sound": "", "make_gain": 0, "lips": False, "push": "auto", "cut": None, "camera": cameras[i % 2],
             **ideas[i % len(ideas)]} for i in range(count)]


def pictures(shot, who):
    """Pictures to cut to, best first. Things and faces take turns, so the speaker is seen again."""
    if not who:
        return [{"framing": "wide", "see": "A quiet detail of the place", "move": "Light and dust move slowly"}]
    name, cast = who["name"], [who["id"]]
    things = [{"framing": "detail", "characters": cast, "see": f"{name}'s hand holds {t}, large in the picture",
               "move": f"The fingers move a little. The hand keeps holding {t} the whole time"} for t in held(shot["see"])[:2]]
    shoes = SHOES.search(shot["see"]) or SHOES.search(who.get("description", ""))
    if shoes:
        things.append({"framing": "detail", "characters": cast, "see": f"{name}'s {shoes.group(0)} on the floor, seen from low down, feet only",
                       "move": "One foot taps to a beat"})
    faces = [{"framing": "medium" if shot["framing"] == "close" else "close", "characters": cast, "lips": shot["speech"] in ("on", "off"),
              "see": f"{name} looks straight at us with one eyebrow raised and a slight smirk",
              "move": "The head tilts and the eyebrows move with the words"},
             {"framing": "side", "characters": cast, "see": f"{name} from the side with a relaxed smile", "move": f"{name} nods slowly"}]
    out = []
    while things or faces:
        out += [kind.pop(0) for kind in (things, faces) if kind]
    return out
