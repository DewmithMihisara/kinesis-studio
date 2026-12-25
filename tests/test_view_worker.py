"""The camera move, checked on a small made-up place: a red block in front of a blue wall."""
import json
import struct
import subprocess

import pytest

from lib import process as P
from studio import audio

PYTHON = P.ROOT / "tools" / "comfy-env" / "Scripts" / "python.exe"
W, H = 320, 180


def glb(path):
    points, uv = [], []
    for y in range(H):
        for x in range(W):
            z = 2.0 if 130 <= x < 190 and 60 <= y < 120 else 4.0
            points += [(x + 0.5 - W / 2) / 300 * z, -(y + 0.5 - H / 2) / 300 * z, -z]
            uv += [(x + 0.5) / W, (y + 0.5) / H]
    parts = [struct.pack(f"<{len(points)}f", *points), struct.pack(f"<{len(uv)}f", *uv), struct.pack("<3I", 0, 1, W)]
    views, at = [], 0
    for b in parts:
        views.append({"buffer": 0, "byteOffset": at, "byteLength": len(b)})
        at += len(b)
    head = json.dumps({"bufferViews": views, "accessors": [
        {"bufferView": 0, "componentType": 5126, "count": W * H, "type": "VEC3"}, {"bufferView": 1, "componentType": 5126, "count": W * H, "type": "VEC2"},
        {"bufferView": 2, "componentType": 5125, "count": 3, "type": "SCALAR"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2}]}]}).encode()
    head += b" " * (-len(head) % 4)
    body = b"".join(parts)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(body)) + struct.pack("<I4s", len(head), b"JSON") + head
                     + struct.pack("<I4s", len(body), b"BIN\0") + body)


def pixels(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return lambda x, y: raw[(y * W + x) * 3:(y * W + x) * 3 + 3]


@pytest.mark.skipif(not PYTHON.exists(), reason="ComfyUI is not installed")
def test_the_camera_moves_and_gaps_continue_the_wall_not_the_block(tmp_path):
    picture = tmp_path / "in.png"
    audio.ffmpeg("-f", "lavfi", "-i", f"color=blue:s={W}x{H},format=rgb24,drawbox=130:60:60:60:red:fill", "-frames:v", "1", picture)
    glb(tmp_path / "a.glb")
    jobs = [{"out": str(tmp_path / f"{n}.png"), "gap": str(tmp_path / f"{n}_gap.png"), **move}
            for n, move in (("same", {}), ("left", {"turn": 12}))]
    P.write_json(tmp_path / "jobs.json", jobs)
    done = subprocess.run([str(PYTHON), str(P.ROOT / "studio/jobs/view_worker.py"), str(picture), str(tmp_path / "a.glb"), str(tmp_path / "jobs.json")],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr

    def red(name):
        at = pixels(tmp_path / f"{name}.png")
        return [x for x in range(W) if at(x, 90)[0] > 180 and at(x, 90)[2] < 90]
    same, left = red("same"), red("left")
    assert abs(min(same) - 130) <= 5 and abs(max(same) - 189) <= 5  # no move: the same place, apart from the thin outline that is painted again
    middle = (min(left) + max(left)) / 2
    assert abs(middle - 159.5) > 15 and 40 < len(left) < 75  # the block is still one block, seen from elsewhere
    gap, at = pixels(tmp_path / "left_gap.png"), pixels(tmp_path / "left.png")
    unseen = [x for x in range(W) if gap(x, 90)[0] > 128]
    assert unseen and all(at(x, 90)[2] > at(x, 90)[0] for x in unseen if not min(left) <= x <= max(left))
