import time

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
