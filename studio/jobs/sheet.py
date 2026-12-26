"""Draws character sheets from the uploaded images, and the remaining views once a sheet is chosen."""
from lib import comfy, graphs
from lib import process as P
from studio import store

SHEETS = 3
FULL, FACE = (832, 1216), (1024, 1024)
WHOLE = "the whole body from the top of the head to the soles of the shoes, small in the picture, with empty space above and below"
HEAD = "tight head portrait facing the camera, the head fills the picture from the hair to the collar, "
SHEET = {
    "front": ("symmetrical front view like a character turnaround sheet, body and head squared straight at the camera, "
              "arms relaxed at the sides, " + WHOLE, FULL),
    "side": ("strict side profile view facing left, arms relaxed at the sides, " + WHOLE, FULL),
    "back": ("straight back view, facing away from the camera, face not visible, " + WHOLE, FULL),
    "face": (HEAD + "calm neutral expression, mouth closed", FACE),
}
REST = {
    "smirk": (HEAD + "exaggerated animated film acting: a cheeky lopsided smirk, one corner of the mouth pulled high up into the cheek, one eyebrow "
              "raised high with a wrinkled forehead above it and the other eyebrow low, head tilted", FACE),
    "three_quarter": ("three-quarter view, body turned slightly to one side, relaxed standing pose, " + WHOLE, FULL),
    "happy": (HEAD + "exaggerated animated film acting: a big open-mouthed laughing smile that shows the upper teeth, cheeks pushed up, "
              "both eyebrows raised high and curved", FACE),
    "worried": (HEAD + "exaggerated animated film acting: worried and surprised, eyes opened very wide with white visible around the irises, the inner "
                "ends of the eyebrows pulled up high and together, deep forehead wrinkles, mouth open", FACE),
    "determined": (HEAD + "exaggerated animated film acting: determined and tough, eyebrows pulled low over narrowed eyes, clenched jaw, "
                   "lips pressed together, chin lowered", FACE),
}


def title(params):
    c = store.get("characters", params["id"])
    return f"Character sheets: {c.get('name') or 'new character'}" if not c.get("picked") else f"Extra views: {c['name']}"


def _todo(c):
    """(file, view, sheet number or None) for every picture still missing."""
    home = store.folder("characters", c["id"])
    if c.get("picked"):
        return [(home / f"{v}.png", v, None) for v in {**SHEET, **REST} if not (home / f"{v}.png").exists()]
    return [(home / f"sheet{n}_{v}.png", v, n) for n in range(1, SHEETS + 1) for v in SHEET
            if not (home / f"sheet{n}_{v}.png").exists()]


def plan(params):
    return [["image", 1]] * len(_todo(store.get("characters", params["id"])))


def prompt(c, view, redraw):
    what = {**SHEET, **REST}[view][0]
    looks = P.read_json(P.ROOT / "config" / "style.json")["looks"]
    style = looks[{"studio": "bold"}.get(c["look"], c["look"])]["style"] if c["look"] != "keep" else \
        "exactly the same drawing style, line work and colouring as the reference image"
    about = f": {c['description']}" if c.get("description") else ""
    keep = ("Redraw the person or creature in the reference images as an original animated film character"
            if redraw else "Keep exactly the same character as in the reference images")
    if view in REST and REST[view][1] == FACE:  # the calm face must not hold the expression back
        keep = "The character in the reference image acts out a new facial expression, clearly different from the reference. Keep the identity"
        about = ". Only the head, neck and collar are in the picture"  # clothes named here were drawn onto the neck
    return (f"{what[0].upper()}{what[1:]}. {keep}{about}. The same face, hairstyle, outfit and colours. "
            f"Illustrated character art, not a photograph: {style}. One single character, plain light grey studio background, "
            "no text.")


def run(params, ctx):
    c = store.get("characters", params["id"])
    home, todo = store.folder("characters", c["id"]), _todo(c)
    sources = sorted(home.glob("source_*.png"))
    views = list({**SHEET, **REST})
    comfy.start()
    for i, (dest, view, sheet) in enumerate(todo, 1):
        label = view.replace("_", " ").capitalize()
        ctx.at(i, len(todo), f"Sheet {sheet}: {label}" if sheet else label)
        if sheet and view == "front":
            refs = sources[:3]
        elif sheet:  # later views follow this sheet's own front view, so each sheet agrees with itself
            refs = [home / f"sheet{sheet}_front.png", *sources[:1]]
        else:
            refs = [home / "face.png", *sources[:1]] if view == "front" else \
                [home / "face.png"] if (REST.get(view) or SHEET[view])[1] == FACE else [home / "front.png", home / "face.png"]
        names = [comfy.put(r, f"{c['id']}_{r.name}") for r in refs]
        with ctx.unit("image"):
            r = comfy.run(graphs.klein(prompt(c, view, view == "front" and c["look"] != "keep"),
                                       c["seed"] + (sheet or 0) * 100 + views.index(view), *SHEET.get(view, REST.get(view))[1],
                                       refs=names))
            comfy.take(r["files"], dest)
    comfy.free()
    if c.get("picked"):
        c = store.get("characters", params["id"])
        c["ready"] = True
        store.save("characters", c)
