import json
import subprocess

import pytest

from lib import comfy, graphs, manifest
from lib import process as P
from studio import audio, film as F
from studio import cuts, mix, store, stories
from studio.film import Film
from studio.jobs import clips, effects, final, lines, pictures, places, views
from studio.store import Problem
from tests.test_studio import folders, queue  # noqa: F401


@pytest.fixture
def story(monkeypatch):
    monkeypatch.setattr(stories, "queue", queue())
    v = store.create("voices", name="Narrator", ready=True, exaggeration=0.5, cfg_weight=0.4)
    (store.folder("voices", v["id"]) / "sample.wav").write_bytes(b"voice")
    c = store.create("characters", name="Mira", description="A tall sailor in a red coat", voice=v["id"], picked=True, ready=True)
    for view in ("front", "side", "back", "face", "three_quarter"):
        (store.folder("characters", c["id"]) / f"{view}.png").write_bytes(view.encode())
    for name, group in (("Rain", "background"), ("Door", "effect")):
        s = store.create("sounds", name=name, group=group, ready=True, seconds=1.0)
        audio.ffmpeg("-f", "lavfi", "-i", "sine=300:d=1", store.folder("sounds", s["id"]) / "sound.flac")
    sound = {s["name"]: s["id"] for s in store.all_items("sounds")}
    base = {"see": "Mira at a door", "move": "She waves", "characters": [c["id"]]}
    made = stories.new_story({"title": "Trial", "narrator": v["id"], "scenes": [{"place": "Harbour", "background": sound["Rain"], "shots": [
        {**base, "speech": "narrator", "text": "It was raining in the harbour."},
        {**base, "speech": "on", "speaker": c["id"], "text": "Is anyone home?", "framing": "close"},
        {**base, "speech": "none", "seconds": 2, "sounds": [{"sound": sound["Door"], "at": 0.5}], "make_sound": "footsteps"}]}]})
    return made["id"]


def make(film, stage, seconds=1.5):
    """Stands in for the real jobs: small real files with the right keys."""
    for shot, n in film.missing(stage):
        dest = film.path(shot, stage, n)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if stage == "voice":
            audio.ffmpeg("-f", "lavfi", "-i", f"sine={400 + n * 50}:d={seconds}", dest)
            words = audio.split_words(shot["text"])
            P.write_json(dest.with_suffix(".json"), {"seconds": seconds, "match": 1, "heard": "", "too_long": False,
                                                     "words": audio.fill_times(words, {0: 0.0, len(words): seconds})})
        elif stage in ("place", "view", "picture"):
            dest.write_bytes(f"{stage} {shot['id']} {n}".encode())
        elif stage == "clip":
            rate = 25 if film.talks(shot) else 16
            audio.ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=832x480:r={rate}", "-frames:v", film.frames(shot), "-pix_fmt", "yuv420p", dest)
        else:
            audio.ffmpeg("-f", "lavfi", "-i", "sine=200:d=2", dest)
        manifest.mark(dest, film.key(shot, stage, n))


def approve_all(sid, *stages):
    for stage in stages:
        make(Film(sid), stage)
        for s in Film(sid).items(stage):
            if Film(sid).needs(s, stage):
                stories.pick(sid, {"shot": s["id"], "stage": stage, "n": 1})
    return Film(sid)


def test_a_complete_story_has_no_problems(story):
    assert F.check(store.get("stories", story)) == []


@pytest.mark.parametrize("change, words", [
    ({"see": ""}, "what we see"), ({"move": ""}, "what moves"), ({"text": ""}, "write the line"),
    ({"text": "word " * 60}, "Split it"), ({"speech": "on", "characters": []}, "choose who speaks")])
def test_check_names_what_is_missing(story, change, words):
    s = store.get("stories", story)
    s["scenes"][0]["shots"][0].update(change)
    assert any(words in p["text"] and p["shot"] for p in F.check(s))


def test_saving_drops_unknown_fields_and_keeps_seeds(story):
    s = store.get("stories", story)
    seed = s["scenes"][0]["shots"][0]["seed"]
    s["scenes"][0]["shots"][0].update(seed=5, evil="x", framing="nonsense", see="a" * 5000)
    s["scenes"][0]["shots"].append({"id": s["scenes"][0]["shots"][0]["id"], "see": "copy"})
    shot = stories.save_story(story, s)["story"]["scenes"][0]["shots"]
    assert shot[0]["seed"] == seed and "evil" not in shot[0] and shot[0]["framing"] == "medium" and len(shot[0]["see"]) == 600
    assert shot[3]["id"] != shot[0]["id"]


def test_an_old_window_cannot_overwrite_newer_text(story):
    s = store.get("stories", story)
    stories.save_story(story, json.loads(json.dumps(s)))
    with pytest.raises(Problem, match="another window"):
        stories.save_story(story, s)


def test_only_the_changed_shot_is_made_again(story):
    film = approve_all(story, *F.STAGES)
    assert all(film.approved(s) for s in F.STAGES)
    first, second, third = film.shots
    stories.redo(story, {"shot": first["id"], "stage": "picture", "text": "Mira on a boat"})
    film = Film(story)
    first, second, third = film.shots
    assert {s["id"] for s, _ in film.missing("picture")} == {first["id"]}
    assert len(film.missing("picture")) == 4 and film.missing("clip") == []  # the clip waits for a new picture
    assert not film.picked(first, "clip") and film.picked(second, "clip") and film.picked(third, "clip")
    assert film.picked(first, "voice")


def test_redo_with_the_same_text_adds_options(story):
    film = approve_all(story, "voice", "place", "view", "picture")
    s = film.shots[0]
    stories.redo(story, {"shot": s["id"], "stage": "picture", "text": s["see"]})
    film = Film(story)
    assert [n for _, n in film.missing("picture")] == [5, 6] and film.current(s, "picture", 1)


def test_one_background_is_used_by_every_shot_and_only_its_scene_is_remade(story):
    s = store.get("stories", story)
    s["scenes"].append({"place": "Market", "shots": [{"see": "Stalls", "move": "Flags wave"}, {"see": "Fruit", "move": "A cat walks"}]})
    stories.save_story(story, s)
    film = approve_all(story, *F.STAGES)
    assert [x["camera"] for x in film.shots] == ["front", "left", "right", "front", "left"]
    assert film.background(film.shots[0]) == film.picked(film.places[0], "place")
    assert film.background(film.shots[1]).parent.name == film.places[0]["id"] + "_left"
    stories.redo(story, {"shot": film.places[1]["id"], "stage": "place", "text": "Night market"})
    film = Film(story)
    assert [bool(film.picked(x, "picture")) for x in film.shots] == [True, True, True, False, False]
    assert {x["id"] for x, _ in film.missing("place")} == {film.places[1]["id"]} and film.missing("view") == []
    assert film.waits(film.shots[4], "picture") == "place" and stories.view(story)["places"][1]["place"] == "Night market"


def test_changing_the_camera_remakes_only_that_picture(story):
    film = approve_all(story, *F.STAGES)
    s = store.get("stories", story)
    s["scenes"][0]["shots"][2]["camera"] = "high"
    stories.save_story(story, s)
    film = Film(story)
    assert [bool(film.picked(x, "picture")) for x in film.shots] == [True, True, False]
    assert film.waits(film.shots[2], "picture") == "view" and [v["camera"] for v, _ in film.missing("view")] == ["high"]


def test_another_version_of_a_view_needs_no_text(story):
    film = approve_all(story, "place", "view")
    stories.redo(story, {"shot": film.views[0]["id"], "stage": "view"})
    assert [n for _, n in Film(story).missing("view")] == [2]


def test_stories_written_before_cameras_still_open(story):
    s = store.get("stories", story)
    for shot in s["scenes"][0]["shots"]:
        del shot["camera"]
    store.save("stories", s)
    assert [x["camera"] for x in stories.story(story)["story"]["scenes"][0]["shots"]] == ["front", "left", "right"]
    assert len(Film(story).views) == 2


def test_volume_and_order_do_not_remake_anything(story):
    film = approve_all(story, *F.STAGES)
    stories.volume(story, {"shot": film.shots[2]["id"], "index": 0, "gain": -10})
    s = store.get("stories", story)
    s["scenes"][0]["shots"].reverse()
    stories.save_story(story, s)
    assert all(Film(story).approved(st) for st in F.STAGES)


def test_job_plans_follow_the_approvals(story):
    p = {"id": story}
    assert lines.plan(p) == [["line", 4]] and places.plan(p) == [["place", 1]] * 4
    assert views.plan(p) == [] and pictures.plan(p) == []  # both wait for a background
    approve_all(story, "place")
    assert views.plan(p) == [["shape", 2], ["view", 1], ["view", 1]] and len(pictures.plan(p)) == 4  # the front shot needs no view
    assert clips.plan(p) == [] and effects.plan(p) == []
    approve_all(story, "voice", "place", "view", "picture")
    assert [k for k, _ in clips.plan(p)] == ["clip", "clip", "clip", "talk"]  # the first is the movement of the talking shot
    with pytest.raises(Problem, match="Approve"):
        final.plan(p)
    approve_all(story, "clip", "sound")
    assert [k for k, _ in final.plan(p)] == ["upscale"] * 3 + ["assemble"]


def test_a_take_that_is_too_long_cannot_be_approved(story):
    film = Film(story)
    make(film, "voice")
    s = film.shots[0]
    P.write_json(film.path(s, "voice", 1).with_suffix(".json"), {"seconds": 9.0, "too_long": True})
    with pytest.raises(Problem, match="limit"):
        stories.pick(story, {"shot": s["id"], "stage": "voice", "n": 1})


def probe(f, what, stream):
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", stream, "-count_frames", "-show_entries", f"stream={what}",
                           "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.strip()


def test_rough_cut_final_and_cleanup(story):
    film = approve_all(story, *F.STAGES)
    rough = mix.rough(film)
    before = rough.stat().st_mtime_ns
    assert mix.rough(Film(story)).stat().st_mtime_ns == before  # reused when nothing changed
    use = {}
    for s in film.shots:
        big, key = final._big(film, s)
        big.write_bytes(film.picked(s, "clip").read_bytes())
        manifest.mark(big, key)
        use[s["id"]] = big
    out = film.home / "final.mp4"
    length = mix.build(film, out, use, True)
    manifest.mark(out, mix.key(film, True, use))
    P.write_json(film.home / "final.json", {"seconds": length})
    assert probe(out, "width,height,r_frame_rate,nb_read_frames", "v:0") == f"1920,1080,24/1,{round(length * 24)}"
    assert abs(float(probe(out, "duration", "a:0").split(",")[0]) - length) < 0.05

    listed = stories.cleanup_list(story)
    real = sum(f.stat().st_size for f in film.home.rglob("*") if f.is_file() and f.name != "final.mp4")
    assert listed["bytes"] == real
    done = stories.accept(story)
    assert not film.home.exists() and (store.root("videos") / f"{done['video']}.mp4").exists()
    assert store.get("stories", story) and len(store.all_items("sounds")) == 2 and len(store.all_items("characters")) == 1
    assert stories.videos()[0]["title"] == "Trial"
    stories.delete_video(done["video"])
    assert stories.videos() == [] and list(store.root("videos").iterdir()) == []


def test_accept_refuses_a_video_that_no_longer_matches(story):
    film = Film(story)
    film.home.mkdir(parents=True)
    (film.home / "final.mp4").write_bytes(b"old")
    with pytest.raises(Problem, match="Render it again"):
        stories.accept(story)
    assert film.home.exists()


def test_an_unfinished_character_is_reported_and_does_not_break_the_page(story):
    c = store.all_items("characters")[0]
    store.save("characters", {**c, "ready": False})
    page = stories.view(story)
    assert page["problems"] and page["shots"][0]["stages"]["picture"]["options"] == []


def test_steady_keeps_the_length_and_covers_the_first_frames(tmp_path):
    raw, dest = tmp_path / "raw.mp4", tmp_path / "out.mp4"
    audio.ffmpeg("-f", "lavfi", "-i", "color=red:s=64x64:r=25:d=0.2,format=yuv420p", "-f", "lavfi", "-i", "color=blue:s=64x64:r=25:d=0.8,format=yuv420p",
                 "-filter_complex", "[0][1]concat=n=2", raw)
    clips.steady(raw, dest)
    assert probe(dest, "r_frame_rate,nb_read_frames", "v:0") == "25/1,25"
    first = subprocess.run(["ffmpeg", "-v", "error", "-i", str(dest), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           capture_output=True).stdout[:3]
    assert first[2] > 200 and first[0] < 40


# --- fast cuts -----------------------------------------------------------------

@pytest.fixture
def fast(story):
    """One line over three pictures (voice only, hands, face again), then a short second line."""
    s = store.get("stories", story)
    cast, who = s["scenes"][0]["shots"][1]["characters"], s["scenes"][0]["shots"][1]["speaker"]
    base = {"see": "Mira", "move": "She turns", "characters": cast}
    s.update(pace="fast", motion="smooth")
    s["scenes"][0]["shots"] = [
        {**base, "speech": "off", "speaker": who, "text": "They told me, I needed a plan for today."},
        {**base, "speech": "same", "framing": "detail"}, {**base, "speech": "same", "lips": True, "framing": "close"},
        {**base, "speech": "on", "speaker": who, "text": "Priorities, baby."}]
    return stories.save_story(story, s)["story"]["id"]


def test_one_line_runs_over_several_pictures_without_a_gap(fast):
    film = Film(fast)
    assert film.problems() == [] and [film.needs(s, "voice") for s in film.shots] == [True, False, False, True]
    make(film, "voice", 2.4)
    for s in (film.shots[0], film.shots[3]):
        stories.pick(fast, {"shot": s["id"], "stage": "voice", "n": 1})
    film = Film(fast)
    beats = list(film.beats(film.shots[0]).values())
    assert beats[0][0] == 0 and all(a[1] == b[0] for a, b in zip(beats, beats[1:]))
    assert abs(beats[-1][1] / F.FPS - (2.4 + 2 * F.EDGE)) < 0.05
    starts = film.words(film.shots[0])[1]
    for cut in (beats[1][0], beats[2][0]):  # every cut is at the start of a word
        assert min(abs(cut / F.FPS - t) for t in starts) < 0.03
    assert [film.talks(s) for s in film.shots] == [False, False, True, True]


def test_the_voice_stays_with_the_mouth_after_a_cut(fast):
    film = approve_all(fast, *F.STAGES)
    for s in film.shots:
        start = film.beats(s)[s["id"]][0] / F.FPS
        # the moment of the recording that is heard on the first visible frame, seen from the clip and from the mix
        assert abs((film.offset(s) - film.voice_at(s)) - (start - film.lead_in(s))) < 0.001
        rate = 25 if film.talks(s) else 16
        assert film.frames(s) / rate >= film.offset(s) + film.seconds(s) and (film.talks(s) or film.frames(s) % 4 == 1)


def test_moving_a_cut_remakes_the_mouth_and_not_the_voice(fast):
    film = approve_all(fast, *F.STAGES)
    s = store.get("stories", fast)
    s["scenes"][0]["shots"][2]["cut"] = 7
    stories.save_story(fast, s)
    film = Film(fast)
    a, b, c, d = film.shots
    assert film.approved("voice") and film.approved("picture") and not film.picked(c, "clip") and film.picked(d, "clip")
    assert abs(film.beats(a)[c["id"]][0] / F.FPS - film.words(a)[1][7]) < 0.03


def test_the_video_has_no_silence_at_the_cuts(fast):
    film = approve_all(fast, *F.STAGES)
    use, out = {s["id"]: film.picked(s, "clip") for s in film.shots}, film.home / "fast.mp4"
    length = mix.build(film, out, use, True)
    assert length == pytest.approx(sum(film.seconds(s) for s in film.shots)) and length < 2 * 1.5 + 0.3
    assert probe(out, "width,height,nb_read_frames", "v:0") == f"1920,1080,{round(length * 24)}"
    done = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out), "-af", "silencedetect=noise=-38dB:d=0.15", "-f", "null", "-"],
                          capture_output=True, text=True)
    assert "silence_start" not in done.stderr


@pytest.mark.parametrize("change, words", [
    ({0: {"speech": "none"}}, "no line comes before"), ({0: {"speech": "narrator"}}, "narrator is never seen"),
    ({2: {"characters": []}}, "add the person who speaks")])
def test_check_explains_a_line_that_cannot_keep_going(fast, change, words):
    s = store.get("stories", fast)
    for i, c in change.items():
        s["scenes"][0]["shots"][i].update(c)
    assert any(words in p["text"] for p in F.check(s))


def test_normal_stories_keep_their_timing_and_have_a_still_camera(story):
    film = approve_all(story, *F.STAGES)
    assert not any(film.tight(s) or film.camera_move(s) or film.offset(s) for s in film.shots)
    assert all(film.lead_in(s) == F.LEAD for s in film.shots)


def test_words_that_were_not_heard_get_a_time_in_between():
    assert audio.split_words("Yo, yo\u2014they told me") == ["Yo,", "yo\u2014", "they", "told", "me"]
    assert audio.fill_times(["aa", "bb", "cc", "dd"], {0: 0.0, 2: 1.0, 4: 3.0}) == [0.0, 0.5, 1.0, 2.0]


def test_suggested_cuts_use_what_is_in_the_hands(story):
    s = store.get("stories", story)
    shot = s["scenes"][0]["shots"][1]
    shot.update(see="Mira stands there holding a half-eaten snack in one hand and checking her phone in the other, in red boots",
                text="Yo, yo, yo, they told me I needed a really good plan for all of today and tomorrow.")
    store.save("stories", s)
    more = stories.suggest(story, {"shot": shot["id"]})["shots"]
    assert F.held(shot["see"]) == ["a half-eaten snack", "her phone"]
    assert len(more) == 2 and "snack" in more[0]["see"] and more[1]["lips"]
    s["scenes"][0]["shots"][2:2] = more
    assert stories.save_story(story, s)["problems"] == []
    with pytest.raises(Problem, match="already runs"):
        stories.suggest(story, {"shot": shot["id"]})


# --- the same place and light in every shot --------------------------------------

def test_a_character_is_placed_on_the_untouched_background(tmp_path):
    from lib import comfy
    from studio.jobs.pictures import WORKER
    paths = {k: str(tmp_path / f"{k}.png") for k in ("picture", "mask", "background", "out")}
    audio.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x180", "-frames:v", "1", paths["background"])
    # the model made the whole place darker and drew a light box in the middle
    audio.ffmpeg("-i", paths["background"], "-vf", "eq=brightness=-0.2,drawbox=120:40:80:140:0xDDAA88:fill", paths["picture"])
    audio.ffmpeg("-f", "lavfi", "-i", "color=black:s=320x180", "-vf", "drawbox=120:40:80:140:white:fill", "-frames:v", "1", paths["mask"])
    P.write_json(tmp_path / "job.json", {**paths, "blur": 0, "floor": False})
    subprocess.run([str(comfy.PYTHON), str(WORKER), str(tmp_path / "job.json")], check=True)

    def pixels(name):
        return subprocess.run(["ffmpeg", "-v", "error", "-i", paths[name], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    out, kept, drawn = pixels("out"), pixels("background"), pixels("picture")
    row = lambda data, y, a, b: data[(y * 320 + a) * 3:(y * 320 + b) * 3]
    assert all(row(out, y, 0, 118) == row(kept, y, 0, 118) and row(out, y, 203, 320) == row(kept, y, 203, 320) for y in range(180))
    middle = (100 * 320 + 160) * 3
    assert all(abs(a - b) < 45 for a, b in zip(out[middle:middle + 3], drawn[middle:middle + 3])) and out[middle] >= drawn[middle]


def test_new_stories_keep_the_light_and_old_ones_change_only_when_asked(story):
    film = approve_all(story, *F.STAGES)
    assert film.steady and all(film.cut_out(s) for s in film.shots) and "dusk" not in film.story["look"]
    s = store.get("stories", story)
    del s["steady"]
    store.save("stories", s)
    old = Film(story)
    assert not old.steady and not any(old.cut_out(s) for s in old.shots) and not old.approved("picture") and old.approved("place")


def test_the_face_picture_follows_the_mood_of_the_shot(story):
    s = store.get("stories", story)
    shot = s["scenes"][0]["shots"][1]
    shot["see"] = "Mira gives a slight smirk"
    store.save("stories", s)
    film = Film(story)
    assert film.refs(film.shots[1])[0][0].name == "face.png"  # not drawn yet
    (store.folder("characters", shot["characters"][0]) / "smirk.png").write_bytes(b"smirk")
    film = Film(story)
    assert film.refs(film.shots[1])[0][0].name == "smirk.png" and film.refs(film.shots[0])[0][1].name == "face.png"


# --- music and sound on cuts ------------------------------------------------------

def test_music_and_cut_sounds_are_mixed_in_and_change_only_the_video(fast):
    film = approve_all(fast, *F.STAGES)
    use = {s["id"]: film.picked(s, "clip") for s in film.shots}
    before = mix.key(film, True, use)
    s = store.get("stories", fast)
    door = next(x["id"] for x in store.all_items("sounds") if x["name"] == "Door")
    s.update(music=door, music_gain=-3, cut_sound=door)
    stories.save_story(fast, s)
    film = Film(fast)
    assert all(film.approved(x) for x in F.STAGES) and mix.key(film, True, use) != before
    length = mix.build(film, film.home / "m.mp4", use, False)
    assert length == pytest.approx(sum(film.seconds(x) for x in film.shots))
    assert [m["key"] for m in film.view()["music"]] == ["music_gain", "cut_gain"]
    stories.volume(fast, {"story": "music_gain", "gain": -12})
    assert store.get("stories", fast)["music_gain"] == -12
    with pytest.raises(Problem, match="Still used by story"):
        store.delete("sounds", door)


# --- the comic film look ----------------------------------------------------------

def test_a_talking_shot_starts_from_a_movement_clip(story):
    film = approve_all(story, "place", "view", "voice", "picture")
    shot = next(s for s in film.shots if film.talks(s))
    frames = film.moves_first(shot)
    assert frames and frames % 4 == 1 and 33 <= frames <= 81
    assert frames / 16 >= film.frames(shot) / graphs.TALK_FPS
    assert ["clip", frames] in clips.plan({"id": story}) and "mouth movement" not in film.move_prompt(shot)
    s = store.get("stories", story)
    s["steady"] = False
    store.save("stories", s)
    assert not any(Film(story).moves_first(x) for x in Film(story).shots)


def test_the_print_changes_the_final_only(fast):
    film = approve_all(fast, *F.STAGES)
    use = {s["id"]: film.picked(s, "clip") for s in film.shots}
    before = mix.key(film, True, use), mix.key(film, False, use)
    s = store.get("stories", fast)
    s["print"] = True
    store.save("stories", s)
    film = Film(fast)
    assert all(film.approved(x) for x in F.STAGES)
    assert mix.key(film, True, use) != before[0] and mix.key(film, False, use) == before[1]


def test_the_print_keeps_length_and_sound_and_its_dots_stand_still(tmp_path):
    plain, out = tmp_path / "plain.mp4", tmp_path / "out.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0x804030:s=640x360:r=24:d=1", "-f", "lavfi", "-i", "sine=d=1",
                    "-c:v", "libx264", "-crf", "10", "-c:a", "aac", "-shortest", str(plain)], check=True)
    subprocess.run([str(comfy.PYTHON), str(mix.PRINTER), str(plain), str(out)], check=True)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True).stdout
    size = 640 * 360
    assert len(raw) == 24 * size and max(raw[:size]) - min(raw[:size]) > 8
    assert sum(abs(a - b) for a, b in zip(raw[:size], raw[20 * size:21 * size])) / size < 1.5
    kinds = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout
    assert "audio" in kinds


def test_a_tilted_camera_never_shows_past_the_picture(tmp_path):
    out = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=640x360:r=24:d=1", "-vf",
                          "drawbox=c=black:t=3" + mix.camera(["tilt", 1.19, 0.3, 12], 24), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
    assert not out.stderr and len(out.stdout) == 24 * 640 * 360 and min(out.stdout) > 200


def test_an_action_shot_moves_the_camera_and_blurs_the_place(story):
    film = approve_all(story, "place", "view", "voice", "picture")
    shot = film.shots[0]
    calm = film.clip_prompt(shot)
    shot["framing"] = "action"
    assert "does not move" in calm and "camera leans" in film.clip_prompt(shot) and "wide lens" in film.picture_prompt(shot)
    assert set(F.CROP) == set(F.BLUR) == set(F.FRAMING)


def test_a_sound_shorter_than_three_seconds_can_be_saved(tmp_path):
    raw, out = tmp_path / "raw.flac", tmp_path / "out.flac"
    audio.ffmpeg("-f", "lavfi", "-i", "anoisesrc=d=1.6:r=44100", raw)
    audio.convert(raw, out, "loudnorm=I=-22:TP=-3:LRA=11,aresample=48000", "-ac", "2")
    assert abs(audio.seconds(out) - 1.6) < 0.05
