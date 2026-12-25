import json
import subprocess
import sys
import time

import psutil
import pytest

from dashboard.cutoff import Cutoff
from dashboard.monitor import Safety, read_memory
from lib import process as P

CFG = json.loads((P.ROOT / "config" / "safety.json").read_text())
SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


@pytest.fixture(autouse=True)
def run_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "RUN", tmp_path)
    P.beat()


def reading(**kw):
    s = {"gpu_age": 0, "gpu": {"temp": 60, "vram_used": 4, "vram_total": 8},
         "commit_used": 10, "commit_total": 40, "disks": {"D:\\": 200}}
    s.update(kw)
    return s


def hot(t):
    return reading(gpu={"temp": t, "vram_used": 7.9, "vram_total": 8})


def test_heat_must_last_before_tripping():
    s = Safety(CFG)
    assert s.evaluate(hot(88), 0)[1] == []
    assert s.evaluate(hot(82), 4)[1] == []
    assert s.evaluate(hot(82), 5)[1]
    assert s.evaluate(hot(70), 11)[1] == []
    assert s.evaluate(hot(88), 12)[1] == []  # timer restarted


def test_full_vram_only_warns():
    levels, trips = Safety(CFG).evaluate(hot(60), 0)
    assert levels["vram"] == "warn" and not trips


def test_limits_stay_strict():
    assert CFG["gpu_temp_c"]["cutoff"] <= 82 and CFG["commit_percent"]["cutoff"] <= 92
    assert "auto_cutoff" not in CFG  # the automatic stop has no off switch


def test_disk_and_lost_gpu_trip():
    assert Safety(CFG).evaluate(reading(disks={"D:\\": 5}), 0)[1]
    assert Safety(CFG).evaluate(reading(gpu_age=11), 0)[1]


def test_memory_reading_is_sane():
    m = read_memory()
    assert 0 < m["ram_used"] < m["ram_total"] <= m["commit_total"]


def test_launch_refused_when_blocked_or_unguarded():
    P.block("test")
    with pytest.raises(P.Blocked):
        P.launch(SLEEP, "x")
    P.unblock()
    (P.RUN / "heartbeat.json").unlink()
    with pytest.raises(P.Blocked):
        P.launch(SLEEP, "x")


def test_reused_pid_is_not_touched():
    other = subprocess.Popen(SLEEP)
    try:
        P.write_json(P.RUN / "procs" / f"{other.pid}.json", {"pid": other.pid, "created": 1.0, "name": "old"})
        assert P.registered() == []
        assert other.poll() is None
    finally:
        other.kill()


def test_cutoff_kills_hung_tree_but_not_others():
    outsider = subprocess.Popen(SLEEP)
    code = ("import subprocess,sys,time; "
            "subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); time.sleep(60)")
    job = P.launch([sys.executable, "-c", code], "hung job")
    try:
        time.sleep(1.5)
        tree = psutil.Process(job.pid).children(recursive=True)
        assert tree
        c = Cutoff(grace=1)
        assert c.fire("test")
        end = time.time() + 12
        while c.state["phase"] == "stopping" and time.time() < end:
            time.sleep(0.1)
        assert c.state["phase"] == "stopped"
        assert job.poll() is not None and not any(p.is_running() for p in tree)
        assert outsider.poll() is None
        assert P.blocked()
    finally:
        outsider.kill()
