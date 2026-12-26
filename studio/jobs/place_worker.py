"""Puts the drawn characters onto the untouched background. Runs in ComfyUI's Python, which has numpy and OpenCV.

Usage: python place_worker.py job.json
The job: {"picture", "mask", "background", "out", "blur", "floor", "rush"}. The picture model redraws the whole place when it adds a
character, with other light each time. So only the character is taken from its picture. Its colours are moved by the same
amount as the place changed, and with "floor" its shadow on the ground is kept.
"""
import json
import sys

import cv2
import numpy as np


def soft(x, size):
    return cv2.GaussianBlur(x, (0, 0), size)


def lab(x):
    return cv2.cvtColor(x, cv2.COLOR_BGR2LAB)


def match(picture, background, mask, strength=0.7):
    """Give the character the light of the approved place: undo the average change the model made to everything else."""
    clear = mask < 0.02
    if clear.mean() < 0.05:  # the character fills the picture, so there is nothing to compare
        return picture
    a, b = lab(picture), lab(background)
    change = np.clip((b[clear].mean(0) - a[clear].mean(0)) * strength, [-14, -12, -12], [14, 12, 12])
    # The darkest and the lightest parts keep their level, so black lines stay black and white cloth stays white.
    level = a[..., :1] / 100
    a = a + change * np.clip(4 * level * (1 - level), 0.25, 1).astype(np.float32)
    return np.clip(cv2.cvtColor(a.astype(np.float32), cv2.COLOR_LAB2BGR), 0, 1)


def ground(picture, background, mask):
    """How much darker the model made the floor around the feet, as a factor for the approved background."""
    rows = np.where(mask.max(1) > 0.5)[0]
    if not len(rows):
        return np.ones_like(mask)
    size, top, low = mask.shape[1] / 90, rows[0], rows[-1]
    a, b = soft(lab(picture)[..., 0], size), soft(lab(background)[..., 0], size)
    clear = mask < 0.02
    factor = (a + 5) / (b + 5) / np.median(((a + 5) / (b + 5))[clear])
    near = soft((mask > 0.5).astype(np.float32), mask.shape[1] / 25)
    y = np.arange(mask.shape[0], dtype=np.float32)[:, None]
    near = np.clip(near * 3, 0, 1) * np.clip((y - (top + (low - top) * 0.75)) / max(1, (low - top) * 0.15), 0, 1)
    return 1 - near * (1 - np.clip(factor, 0.45, 1))


def rush(x, reach=0.14, steps=28):
    """Speed blur that streams out from the middle. The middle itself stays sharp."""
    h, w = x.shape[:2]
    total = np.zeros_like(x)
    for i in range(steps):
        turn = cv2.getRotationMatrix2D((w / 2, h * 0.45), 0, 1 + reach * i / (steps - 1))
        total += cv2.warpAffine(x, turn, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return total / steps


def place(picture, mask, background, blur=0, floor=False, speed=False):
    picture, background = (x.astype(np.float32) / 255 for x in (picture, background))
    mask = np.clip((mask.astype(np.float32) / 255 - 0.08) / 0.84, 0, 1)
    if mask.mean() < 0.01:  # nobody was found, so keep what the model drew
        return np.round(picture * 255).astype(np.uint8)
    figure = match(picture, background, mask)
    # The edge is half old background, so its colour is taken from just inside the figure.
    inside = (cv2.erode(mask, np.ones((3, 3), np.uint8)) > 0.9).astype(np.float32)
    spread = soft(figure * inside[..., None], 1.6) / np.maximum(soft(inside, 1.6), 1e-4)[..., None]
    known = np.clip(soft(inside, 1.6) * 20, 0, 1)[..., None]
    figure = np.where(inside[..., None] > 0, figure, spread * known + figure * (1 - known))
    behind = background
    if floor:
        behind = behind * ground(picture, background, mask)[..., None]
    if blur:
        behind = soft(behind, blur * mask.shape[1] / 1248)
    if speed:
        behind = rush(behind)
    out = figure * mask[..., None] + behind * (1 - mask[..., None])
    return np.round(out * 255).clip(0, 255).astype(np.uint8)


if __name__ == "__main__":
    job = json.load(open(sys.argv[1], encoding="utf-8"))
    read = lambda name, how=cv2.IMREAD_COLOR: cv2.imread(job[name], how)
    done = place(read("picture"), read("mask", cv2.IMREAD_GRAYSCALE), read("background"), job.get("blur", 0), job.get("floor", False), job.get("rush", False))
    cv2.imwrite(job["out"], done)
