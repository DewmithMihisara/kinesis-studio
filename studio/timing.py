"""Learns how long each kind of work takes on this PC, and how much memory each kind of job needs."""
import statistics

from lib import process as P

KEEP = 20
SEED = P.read_json(P.ROOT / "config" / "timing_seed.json")


def _path():
    return P.RUN / "timing.json"


def _load():
    return P.read_json(_path(), None) or {"units": {}, "start": {}, "memory_gb": {}}


def _add(group, key, value):
    data = _load()
    data[group][key] = (data[group].get(key, []) + [value])[-KEEP:]
    P.write_json(_path(), data)


def record_unit(kind, size, seconds):
    _add("units", kind, {"size": size, "seconds": round(seconds, 1)})


def record_job(job_type, overhead, memory_gb):
    _add("start", job_type, round(max(0, overhead), 1))
    if memory_gb is not None:
        _add("memory_gb", job_type, round(memory_gb, 1))


def unit_seconds(kind, size):
    """Median of recent runs of about this size, or the nearest size there is. None if this kind has never run."""
    past = _load()["units"].get(kind) or SEED["units"].get(kind)
    if not past:
        return None
    gap = min(abs(r["size"] - size) for r in past)
    near = [r for r in past if abs(r["size"] - size) <= max(gap, size * 0.05)][-5:]
    return statistics.median(r["seconds"] * size / r["size"] for r in near)


def start_seconds(job_type):
    past = _load()["start"].get(job_type)
    return statistics.median(past[-5:]) if past else SEED["start"].get(job_type, 20)


def estimate(job_type, units):
    """Seconds for a job made of [kind, size] units, or None when a kind has never been measured."""
    if not units:
        return 0
    times = [unit_seconds(k, s) for k, s in units]
    return None if None in times else round(start_seconds(job_type) + sum(times))


def memory_gb(job_type):
    past = _load()["memory_gb"].get(job_type)
    return max(past[-5:]) if past else SEED["memory_gb"].get(job_type)
