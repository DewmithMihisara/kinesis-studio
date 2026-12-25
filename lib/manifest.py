"""Episode manifests, shot timing, and the fingerprints that decide whether a file is still current."""
import hashlib
import json
import math
from pathlib import Path

from lib import process as P

PAD = 0.6  # seconds of picture around the narration


def folder(episode: str) -> Path:
    return P.ROOT / "episodes" / episode


def load(episode: str) -> dict:
    data = P.read_json(folder(episode) / f"{episode}.json")
    if not data:
        raise SystemExit(f"Cannot read the manifest for {episode}")
    return data


def frames_for(seconds: float, fps: int = 16, limit: int = 81) -> int:
    """Round up to a length Wan accepts (4n+1 frames)."""
    frames = 4 * math.ceil((math.ceil(round((seconds + PAD) * fps, 6)) - 1) / 4) + 1
    if frames > limit:
        raise ValueError(f"{seconds:.1f} s of narration is too long for one shot; split it in two")
    return frames


def fingerprint(*parts, files=()) -> str:
    h = hashlib.sha256(json.dumps(parts, sort_keys=True).encode())
    for f in files:
        with open(f, "rb") as fh:
            h.update(hashlib.file_digest(fh, "sha256").digest())
    return h.hexdigest()


def current(path: Path, key: str) -> bool:
    return path.exists() and (P.read_json(path.with_name(path.name + ".key")) or {}).get("key") == key


def mark(path: Path, key: str) -> None:
    P.write_json(path.with_name(path.name + ".key"), {"key": key})
