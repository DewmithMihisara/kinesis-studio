"""Moves a camera through a picture whose 3D shape was measured. Runs in ComfyUI's Python, which has numpy and OpenCV.

Usage: python view_worker.py picture.png shape.glb jobs.json
Each job: {"out", "gap", "turn", "tilt", "closer"}: degrees around the place, degrees up or down, and how far to go in (0 to 1).
Every object keeps its place, because only the camera moves. "gap" is a mask of the parts the picture never showed.
If a move would show too much that was never seen, a smaller move is made.
"""
import json
import struct
import sys

import cv2
import numpy as np



MOST_HIDDEN = 0.2  # largest part of the new picture that may have to be painted
FAR = 3  # anything further away than this many times the middle of the place counts as a flat backdrop, like the sky
STEP = 1.04  # neighbouring points with a larger jump in distance belong to different objects


def read_glb(path):
    data = open(path, "rb").read()
    size = struct.unpack("<I", data[12:16])[0]
    head, body = json.loads(data[20:20 + size]), data[20 + size + 8:]
    part = head["meshes"][0]["primitives"][0]

    def read(index, kind, width):
        a = head["accessors"][index]
        v = head["bufferViews"][a["bufferView"]]
        start = v.get("byteOffset", 0) + a.get("byteOffset", 0)
        return np.frombuffer(body, kind, a["count"] * width, start).reshape(-1, width)
    index = head["accessors"][part["indices"]]
    faces = read(part["indices"], {5125: "<u4", 5123: "<u2"}[index["componentType"]], 1).reshape(-1, 3)
    points = read(part["attributes"]["POSITION"], "<f4", 3) * [1, -1, -1]  # to x right, y down, z forward
    return points.astype(np.float64), read(part["attributes"]["TEXCOORD_0"], "<f4", 2), faces.astype(np.int64)


def focal(points, uv, w, h):
    """The measured camera, from where each point sits in the picture."""
    x, y = uv[:, 0] * w - w / 2, uv[:, 1] * h - h / 2
    a, b = points[:, 0] / points[:, 2], points[:, 1] / points[:, 2]
    return (a @ x + b @ y) / (a @ a + b @ b)


def surface(points, uv, w, h):
    """The measured points as a full grid, one per pixel: (points, faces, distance to the middle of the place)."""
    f = focal(points, uv, w, h)
    middle = np.median(points[uv[:, 1] > 0.5, 2])  # the lower half, because the sky says nothing about the place
    z = np.full((h, w), np.inf)
    z[np.clip((uv[:, 1] * h).astype(int), 0, h - 1), np.clip((uv[:, 0] * w).astype(int), 0, w - 1)] = points[:, 2]
    z = np.minimum(z, middle * FAR).astype(np.float32)
    x, y = np.meshgrid(np.arange(w) + 0.5 - w / 2, np.arange(h) + 0.5 - h / 2)
    grid = np.stack([x / f * z, y / f * z, z], 2).reshape(-1, 3).astype(np.float64)
    # The outline of a near object is mixed into the pixels just behind it, so those are left out.
    keep = z <= cv2.erode(z, np.ones((5, 5), np.uint8)) * STEP ** 3
    n = np.arange(h * w).reshape(h, w)
    faces = np.concatenate([np.stack([n[:-1, :-1], n[:-1, 1:], n[1:, :-1]], 2), np.stack([n[1:, 1:], n[1:, :-1], n[:-1, 1:]], 2)]).reshape(-1, 3)
    depths = z.reshape(-1)[faces]
    faces = faces[(depths.max(1) < depths.min(1) * STEP) & keep.reshape(-1)[faces].all(1)]
    return grid, faces, f, middle


def turn_matrix(turn, tilt):
    t, p = np.radians(turn), np.radians(tilt)
    ry = np.array([[np.cos(t), 0, np.sin(t)], [0, 1, 0], [-np.sin(t), 0, np.cos(t)]])
    rx = np.array([[1, 0, 0], [0, np.cos(p), -np.sin(p)], [0, np.sin(p), np.cos(p)]])
    return ry @ rx


def draw(picture, place, job, much=1.0, scale=2):
    """The picture from the new camera, the gaps in it, and how far away each part is."""
    points, faces, f, middle = place
    h, w = picture.shape[:2]
    r = turn_matrix(job.get("turn", 0) * much, job.get("tilt", 0) * much)
    eye = np.array([0, 0, middle]) + r @ np.array([0, 0, -middle * (1 - job.get("closer", 0) * much)])
    p = (points - eye) @ r  # world to the new camera
    W, H = round(w * scale), round(h * scale)
    colour, depth = np.zeros(H * W * 3, np.uint8).reshape(-1, 3), np.full(H * W, np.inf)
    f = f * scale
    z = np.maximum(p[:, 2], 1e-6)
    sx, sy = (p[:, 0] / z * f + W / 2)[faces], (p[:, 1] / z * f + H / 2)[faces]
    # Surfaces seen from behind were never in the picture.
    front = (sx[:, 1] - sx[:, 0]) * (sy[:, 2] - sy[:, 0]) - (sx[:, 2] - sx[:, 0]) * (sy[:, 1] - sy[:, 0])
    keep = (sx.max(1) > 0) & (sx.min(1) < W) & (sy.max(1) > 0) & (sy.min(1) < H) & (front > 0) & (p[:, 2][faces] > middle * 0.03).all(1)
    faces, sx, sy = faces[keep], sx[keep], sy[keep]
    big = cv2.resize(picture, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    from_x, from_y = (np.arange(h * w) % w + 0.5) * 2, (np.arange(h * w) // w + 0.5) * 2
    # Enough samples inside each small triangle to leave no pinholes.
    steps = np.clip(np.ceil(np.maximum(sx.max(1) - sx.min(1), sy.max(1) - sy.min(1)) * 1.5), 1, 24).astype(int)
    for n in np.unique(steps):
        some = np.where(steps == n)[0]
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
        ok = i + j <= n
        b = np.stack([i[ok], j[ok], n - i[ok] - j[ok]], 1) / n
        for chunk in np.array_split(some, max(1, len(some) * len(b) // 4_000_000 + 1)):
            fc = faces[chunk]
            q = np.einsum("kc,tcd->tkd", b, p[fc]).reshape(-1, 3)
            x, y = np.floor(q[:, 0] / q[:, 2] * f + W / 2).astype(int), np.floor(q[:, 1] / q[:, 2] * f + H / 2).astype(int)
            u, v = (from_x[fc] @ b.T).reshape(-1), (from_y[fc] @ b.T).reshape(-1)
            inside = (x >= 0) & (x < W) & (y >= 0) & (y < H)
            at, zz, u, v = (y * W + x)[inside], q[inside, 2], u[inside], v[inside]
            nearer = zz < depth[at]
            at, zz, u, v = at[nearer], zz[nearer], u[nearer], v[nearer]
            order = np.argsort(-zz)  # nearest written last
            at, zz, u, v = at[order], zz[order], u[order], v[order]
            depth[at] = zz
            colour[at] = big[np.clip(v.astype(int), 0, h * 2 - 1), np.clip(u.astype(int), 0, w * 2 - 1)]
    colour, depth = colour.reshape(H, W, 3), depth.reshape(H, W)
    empty = np.isinf(depth).astype(np.uint8)
    # Close pinholes, then keep only the real gaps.
    small = cv2.morphologyEx(empty, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    pin = ((empty == 1) & (small == 0)).astype(np.uint8)
    colour = cv2.inpaint(colour, pin, 3, cv2.INPAINT_TELEA) if pin.any() else colour
    out = cv2.resize(colour, (w, h), interpolation=cv2.INTER_AREA)
    gap = cv2.resize(small * 255, (w, h), interpolation=cv2.INTER_AREA) > 60
    gap = cv2.dilate(gap.astype(np.uint8), np.ones((7, 7), np.uint8))  # the ragged edge pixels are redrawn too
    far = cv2.resize(np.where(np.isinf(depth), 0, depth).astype(np.float32), (w, h), interpolation=cv2.INTER_NEAREST)
    return out, gap, far


def nearest(known, axis, back):
    """For every pixel, the index along the axis of the closest known pixel before it (or after it), and -1 when there is none."""
    k = np.flip(known, axis) if back else known
    n = np.arange(k.shape[axis]).reshape((-1, 1) if axis == 0 else (1, -1))
    i = np.maximum.accumulate(np.where(k, n, -1), axis)
    return np.where(np.flip(i, axis) < 0, -1, k.shape[axis] - 1 - np.flip(i, axis)) if back else i


def guess(image, gap, far, middle):
    """Rough colours for the gaps. A gap opens behind an object, so it continues what is further away, never the object."""
    h, w = gap.shape
    known, rows, cols = (gap == 0) & (far > 0), np.arange(h)[:, None], np.arange(w)[None, :]
    # A near object at the edge of the picture must not be stretched outwards when its row also shows the distance.
    distance = np.percentile(np.where(known, far, 0), 95, axis=1)[:, None]
    known &= (far >= distance * 0.6) | (distance < middle * (FAR + 1) / 2)

    def side(axis):
        one, two = nearest(known, axis, False), nearest(known, axis, True)
        here = cols if axis == 1 else rows

        def take(i):
            at = (np.broadcast_to(rows, (h, w)), i) if axis == 1 else (i, np.broadcast_to(cols, (h, w)))
            return image[at].astype(np.float32), np.where(i < 0, 0, far[at]), np.abs(i - here) + 1.0
        (c1, z1, d1), (c2, z2, d2) = take(one), take(two)
        most = np.maximum(z1, z2)
        a, b = (z1 > most * 0.87) / d1, (z2 > most * 0.87) / d2
        total = np.maximum(a + b, 1e-9)
        return (c1 * (a / total)[:, :, None] + c2 * (b / total)[:, :, None]), most
    (across, za), (down, zd) = side(1), side(0)
    fill = np.where((za >= zd * 0.6)[:, :, None] & (za > 0)[:, :, None], across, down)
    # Soften the streaks without letting the surroundings bleed in.
    soft = gap.astype(np.float32)
    weight = cv2.GaussianBlur(soft, (0, 0), 6)
    fill = cv2.GaussianBlur(fill * soft[:, :, None], (0, 0), 6) / np.maximum(weight, 1e-3)[:, :, None]
    return np.where(gap[:, :, None] > 0, np.clip(fill, 0, 255).astype(np.uint8), image)


def strength(picture, place, job):
    """1 for the whole move, or less when too much of the result would be unknown."""
    for much in (1.0, 0.85, 0.7, 0.55):
        if draw(picture, place, job, much, 0.5)[1].mean() <= MOST_HIDDEN:
            return much
    return 0.45


if __name__ == "__main__":
    picture = cv2.imdecode(np.fromfile(sys.argv[1], np.uint8), cv2.IMREAD_COLOR)
    points, uv, _ = read_glb(sys.argv[2])
    place = surface(points, uv, picture.shape[1], picture.shape[0])
    for job in json.load(open(sys.argv[3], encoding="utf-8")):
        much = strength(picture, place, job)
        image, gap, far = draw(picture, place, job, much)
        cv2.imencode(".png", guess(image, gap, far, place[3]))[1].tofile(job["out"])
        cv2.imencode(".png", gap * 255)[1].tofile(job["gap"])
        print(json.dumps({"out": job["out"], "hidden": round(float(gap.mean()), 3), "move": much}), flush=True)
