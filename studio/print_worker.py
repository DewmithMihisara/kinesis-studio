"""Gives a finished video the texture of a printed comic. Runs in ComfyUI's Python, which has numpy and OpenCV.

Usage: python print_worker.py in.mp4 out.mp4
Fine dots in the half shadows, shading in soft steps, and colours printed slightly apart near the edges. This is calculated, not
drawn by a model, and the dots stay in the same place in every frame, so nothing flickers. The sound is copied unchanged.
"""
import subprocess
import sys

import cv2
import numpy as np

STEPS, FLAT = 5, 0.45


def pattern(w, h):
    """(dot screen from 0 to 1, how far each point is from the middle)"""
    k = h / 736
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    turn, size = np.deg2rad(30), 5 * k
    u, v = (x * np.cos(turn) + y * np.sin(turn)) / size, (y * np.cos(turn) - x * np.sin(turn)) / size
    screen = (np.cos(2 * np.pi * u) + np.cos(2 * np.pi * v)) / 4 + 0.5
    far = np.clip((np.hypot((x / w - 0.5) / 0.5, (y / h - 0.45) / 0.6) - 0.45) * 1.6, 0, 1)
    return screen.astype(np.float32), far.astype(np.float32)


def finish(image, screen, far):
    h, w = image.shape[:2]
    k = h / 736
    small = cv2.resize(image, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA) if h > 800 else image
    calm = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255, (0, 0), 3 * k * small.shape[0] / h)
    tone = cv2.resize(calm, (w, h), interpolation=cv2.INTER_LINEAR)
    paint = cv2.bilateralFilter(image, 7, 30, 7).astype(np.float32) / 255
    light = cv2.cvtColor(paint, cv2.COLOR_BGR2GRAY)
    base = np.floor(light * STEPS)
    level = (base + np.clip((light * STEPS - base - 0.5) / 0.25 + 0.5, 0, 1)) / STEPS
    out = paint * (1 + FLAT * ((level + 0.02) / (light + 0.02) - 1))[..., None]
    half = np.clip((tone - 0.08) / 0.12, 0, 1) * np.clip((0.72 - tone) / 0.2, 0, 1)  # no dots in black or in bright light
    ink = 1 / (1 + np.exp(np.clip((0.35 + tone * 0.6 - screen) * 14, -30, 30)))
    glow = 1 / (1 + np.exp((0.72 - screen) * 14))
    out *= (1 - 0.30 * half * ink + 0.10 * half * glow / (light + 0.15))[..., None]
    out = np.clip(out, 0, 1)
    s = max(1, round(3 * k))
    red, blue = out[..., 2].copy(), out[..., 0].copy()
    red[:, s:], blue[:, :-s] = out[:, :-s, 2], out[:, s:, 0]
    out[..., 2] += (red - out[..., 2]) * far
    out[..., 0] += (blue - out[..., 0]) * far
    grey = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)[..., None]
    return np.round(np.clip(grey + (out - grey) * 1.12, 0, 1) * 255).astype(np.uint8)


def main(source, dest):
    film = cv2.VideoCapture(source)
    w, h, fps = (film.get(p) for p in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FPS))
    w, h = int(w), int(h)
    save = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(round(fps)),
                             "-i", "-", "-i", source, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                             "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", dest], stdin=subprocess.PIPE)
    screen, far = pattern(w, h)
    before = done = None
    while True:
        ok, image = film.read()
        if not ok:
            break
        # Stepped animation shows most drawings twice.
        if before is None or cv2.absdiff(before, image).max() > 6:
            before, done = image, finish(image, screen, far).tobytes()
        save.stdin.write(done)
    save.stdin.close()
    sys.exit(save.wait() or (0 if done else 1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
