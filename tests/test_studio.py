import subprocess
import sys
import time

import psutil
import pytest

from lib import process as P
from studio import queue as Q
from studio import store, timing
from studio.monitor import Safety
from studio.store import Problem

LIMITS = P.read_json(P.ROOT / "config" / "safety.json")


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "RUN", tmp_path / "run")
    monkeypatch.setattr(store, "DATA", tmp_path / "data")
    P.beat()


def reading(commit=20.0, temp=40, overall="ok"):
    return {"gpu": {"temp": temp, "vram_used": 2, "vram_total": 8}, "commit_used": commit, "commit_total": 64.0,
            "overall": overall, "notes": [{"text": "Hot", "advice": "Wait"}]}


class FakeMonitor:
    config = LIMITS

    def __init__(self, **kw):
        self.latest = reading(**kw)


class FakeCutoff:
    state = {"phase": "idle"}


def queue(**kw):
    return Q.Queue(FakeMonitor(**kw), FakeCutoff())


# --- storage ---

def test_items_are_saved_and_deleted():
    v = store.create("voices", name="Ana")
    assert store.get("voices", v["id"])["name"] == "Ana"
    assert [x["id"] for x in store.all_items("voices")] == [v["id"]]
    store.delete("voices", v["id"])
    assert store.all_items("voices") == []


@pytest.mark.parametrize("bad", ["", "..", "../../lib", "a" * 11, "ABCDEF0123", "0123456789/..", "C:\\Windows"])
def test_bad_ids_are_refused(bad):
    with pytest.raises(Problem):
        store.delete("voices", bad)


def test_deletes_cannot_leave_the_studio(tmp_path):
    outside = tmp_path / "precious.txt"
    outside.write_text("keep")
    for path in (outside, tmp_path, store.root("voices"), store.root("work") / ".." / ".." / "precious.txt", P.ROOT / "lib"):
        with pytest.raises(Problem):
            store.remove(path)
    assert outside.exists()


def test_things_in_use_are_protected():
    v, s = store.create("voices", name="Ana"), store.create("sounds", name="Rain")
    c = store.create("characters", name="Kai", voice=v["id"])
    st = store.create("stories", title="Storm", narrator=None, characters=[],
                      scenes=[{"background": s["id"], "shots": [{"characters": [c["id"]], "sounds": []}]}])
    for kind, item in (("voices", v), ("sounds", s), ("characters", c)):
        with pytest.raises(Problem, match="Kai" if kind == "voices" else "Storm"):
            store.delete(kind, item["id"])
    store.delete("stories", st["id"])
    store.delete("characters", c["id"])
    store.delete("voices", v["id"])


# --- time and memory ---

def test_estimates_learn_from_real_runs():
    assert timing.estimate("clips", [["clip", 81]]) == 30 + 334
    for _ in range(5):
        timing.record_unit("clip", 81, 200)
    timing.record_job("clips", 10, 25)
    assert timing.estimate("clips", [["clip", 81]]) == 210
    assert timing.memory_gb("clips") == 25
    assert timing.estimate("clips", [["never seen", 1]]) is None


def test_preflight():
    assert Q.preflight("clips", reading(commit=10), LIMITS)[0] == "ok"
    assert Q.preflight("clips", reading(commit=24), LIMITS)[0] == "close"
    assert Q.preflight("clips", reading(commit=40), LIMITS)[0] == "no"
    assert Q.preflight("clips", reading(overall="danger"), LIMITS)[0] == "no"
    assert Q.preflight("clips", {}, LIMITS)[0] == "no"


def test_warning_counts_down():
    s = Safety(LIMITS)
    hot = {"gpu_age": 0, "gpu": {"temp": 83, "vram_used": 4, "vram_total": 8}, "commit_used": 10, "commit_total": 64,
           "disks": {}}
    s.evaluate(hot, 100)
    assert s.notes[0]["level"] == "danger" and s.notes[0]["stops_in"] == 5
    s.evaluate(hot, 103)
    assert s.notes[0]["stops_in"] == 2
    s.evaluate({**hot, "gpu": {**hot["gpu"], "temp": 76}}, 104)
    assert s.notes[0]["level"] == "warn" and s.notes[0]["stops_in"] is None


# --- queue ---

def test_queue_refuses_duplicates_and_asks_when_close():
    q = queue()
    q.add("practice", {})
    with pytest.raises(Problem):
        q.add("practice", {})
    with pytest.raises(Problem):
        q.add("rm -rf", {})
    q.monitor.latest = reading(commit=55)
    assert "confirm" in q.add("practice", {"n": 2})
    assert "job" in q.add("practice", {"n": 2}, confirmed=True)
    q.monitor.latest = reading(commit=62)
    with pytest.raises(Problem):
        q.add("practice", {"n": 3}, confirmed=True)


def test_queue_waits_while_hot(monkeypatch):
    q = queue(temp=70)
    started = []
    monkeypatch.setattr(q, "_launch", started.append)
    q.add("practice", {})
    q.step()
    assert not started and "cool" in q.note
    q.monitor.latest = reading()
    q.step()
    assert len(started) == 1


def test_queue_order_resume_and_restart(monkeypatch):
    q = queue()
    ids = [q.add("practice", {"n": n})["job"]["id"] for n in range(3)]
    q.jobs[0]["state"] = "running"
    q._save()
    q2 = queue()  # the app was closed and opened again
    assert [j["state"] for j in q2.jobs] == ["stopped", "waiting", "waiting"]
    started = []
    monkeypatch.setattr(q2, "_launch", started.append)
    q2.step()
    assert not started  # nothing restarts by itself
    q2.resume()
    q2.step()
    assert started[0]["id"] == ids[0]


def test_no_resume_while_in_danger():
    q = queue(overall="danger")
    with pytest.raises(Problem):
        q.resume()


def test_real_practice_job_runs_and_stop_is_kept(monkeypatch):
    monkeypatch.setenv("STUDIO_RUN_DIR", str(P.RUN))
    monkeypatch.setenv("STUDIO_PORT", "1")  # no app is listening, so no readings
    q = queue()
    P.write_json(P.RUN / "practice_done.json", 3)
    q.add("practice", {})
    P.set_stop_after_shot(True)
    end = time.time() + 40
    while time.time() < end and q.jobs[0]["state"] in ("waiting", "running"):
        P.beat()
        q.step()
        time.sleep(0.2)
    assert q.jobs[0]["state"] == "paused", q.jobs[0]
    assert P.read_json(P.RUN / "practice_done.json") == 4
    assert timing._load()["units"]["practice"][0]["size"] == 12


# --- libraries ---

@pytest.fixture
def web():
    from fastapi.testclient import TestClient
    from studio import server
    server.queue.jobs.clear()
    server.queue.monitor.latest = reading()
    return TestClient(server.app, base_url=f"http://127.0.0.1:{server.PORT}", headers={"X-Studio": "1"})


def tone(path, seconds, kind="sine=440"):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"{kind}:duration={seconds}", str(path)], check=True)
    return path.read_bytes()


def test_web_protection(web):
    assert web.post("/api/stop", headers={"X-Studio": ""}).status_code == 403
    assert web.get("/api/items/voices", headers={"host": "evil.example"}).status_code == 403
    assert web.get("/api/items/voices", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    for path in ("/web/../server.py", "/web/%2e%2e/server.py", "/web/..%5cserver.py", "/media/voices/..%2f..%2fx.png",
                 "/media/lib/graphs.py"):
        assert web.get(path).status_code in (403, 404, 409), path


def test_voice_upload(web, tmp_path):
    good = tone(tmp_path / "a.mp3", 8)
    url = "/api/voices?name=Ana&permission="
    assert web.post(url + "false", content=good).status_code == 409
    v = web.post(url + "true", content=good).json()
    assert 7 < v["seconds"] < 9 and not v["ready"]
    assert web.get(f"/media/voices/{v['id']}/sample.wav").status_code == 200
    assert "5" in web.post(url + "true", content=tone(tmp_path / "b.wav", 2)).json()["detail"]
    assert web.post(url + "true", content=b"MZ not a sound").status_code == 409
    assert web.post(url + "true", content=b"").status_code == 409
    assert len(store.all_items("voices")) == 1 and len(list(store.root("voices").iterdir())) == 1  # nothing left behind
    assert web.patch(f"/api/voices/{v['id']}", json={"exaggeration": 9}).json()["exaggeration"] == 1
    assert web.delete(f"/api/items/voices/{v['id']}").json()["freed"] > 0


def test_sound_upload_loops(web, tmp_path):
    s = web.post("/api/sounds/upload?name=Hum&kind=background&tag=Low, low,night", content=tone(tmp_path / "a.wav", 10)).json()
    assert s["loops"] and 8 < s["seconds"] < 9 and s["tags"] == ["low", "night"]
    assert web.post("/api/sounds/upload?name=Hum&kind=other", content=b"x").status_code == 409


def test_sound_choice_deletes_the_rest(web, tmp_path):
    s = web.post("/api/sounds/describe", json={"prompt": "rain on a tin roof", "group": "effect"}).json()
    home = store.folder("sounds", s["id"])
    for n in (1, 2, 3):
        tone(home / f"option_{n}.flac", n)
    assert web.post(f"/api/sounds/{s['id']}/choose", json={"option": 2}).json()["seconds"] == 2
    assert sorted(f.name for f in home.iterdir()) == ["item.json", "sound.flac"]


def png(path, size="300x500"):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=red:s={size}", "-frames:v", "1", str(path)], check=True)
    return path.read_bytes()


def test_character_from_picture_to_choice(web, tmp_path):
    from studio.jobs import sheet
    body = {"look": "studio", "description": "red coat"}
    assert web.post("/api/characters", json=body).status_code == 409  # permission first
    c = web.post("/api/characters", json={**body, "permission": True}).json()
    url = f"/api/characters/{c['id']}"
    assert web.post(url + "/picture", content=b"#EXTM3U\nhttp://example.com/a.ts").status_code == 409
    assert web.post(url + "/picture", content=png(tmp_path / "a.jpg", "3000x4000")).json()["pictures"] == 1
    assert len(sheet.plan({"id": c["id"]})) == 12
    home = store.folder("characters", c["id"])
    for n in (1, 2, 3):
        for v in sheet.SHEET:
            png(home / f"sheet{n}_{v}.png", "20x20")
    assert web.post(url + "/choose", json={"sheet": 2, "name": "Kai"}).status_code == 409  # needs a description
    ok = web.post(url + "/choose", json={"sheet": 2, "name": "Kai", "description": "red coat"})
    assert ok.json()["picked"] == 2
    assert sorted(f.name for f in home.iterdir()) == ["back.png", "face.png", "front.png", "item.json", "side.png"]
    assert len(sheet.plan({"id": c["id"]})) == 5


def test_idle_comfyui_is_closed_only_when_nothing_uses_it(monkeypatch):
    q, closed, names = queue(), [], ["ComfyUI", "Studio job"]
    monkeypatch.setattr(P, "registered", lambda: [(n, n) for n in names])
    monkeypatch.setattr(P, "kill_tree", closed.append)
    q.quiet_since = time.time() - Q.IDLE_CLOSE - 1
    q._close_idle()
    assert closed == []
    names.remove("Studio job")
    q.quiet_since = time.time() - Q.IDLE_CLOSE - 1
    q._close_idle()
    assert closed == ["ComfyUI"]


def test_children_end_when_the_studio_is_killed(tmp_path):
    note = tmp_path / "child.txt"
    code = ("import subprocess, sys, time, pathlib; from lib import process as P; assert P.tie_children(); "
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], creationflags=P.NO_WINDOW); "
            f"pathlib.Path({str(note)!r}).write_text(str(c.pid)); time.sleep(60)")
    parent = subprocess.Popen([sys.executable, "-c", code], cwd=P.ROOT)
    end = time.time() + 10
    while time.time() < end and not (note.exists() and note.read_text()):
        time.sleep(0.1)
    child = psutil.Process(int(note.read_text()))
    child.parent().kill()
    child.wait(5)
    assert not child.is_running()
    parent.wait(5)
