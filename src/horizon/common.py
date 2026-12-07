"""Shared bits of the horizon layer: ids, loop constants, quad builders, snippet loader.

Reserved ids: material 87 (unused so far, kept free for a future geometry variant), FX kinds 49-51.
Seeds: rng(cfg["seed"], 87, k)  (base 1830).
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np

from src.architecture.city import STRIDE

HERE = Path(__file__).resolve().parent
LOOP_S = 15.0
FPS = 30
FRAMES = 450

KIND_MUSHROOM, KIND_DOME, KIND_RING = 49, 50, 51
MAT_HORIZON = 87                     # reserved (not used by this layer yet)
SEED_SALT = 87                       # rng(cfg["seed"], 87, k)

DECK_Z = 620.0                       # lighting.frag DECK_Z (the deck the ring / flash lights from below)
FAR_PLANE = 14000.0                  # cfg camera.far: billboards must sit inside it
PX_PER_RAD = 960.0 / (2.0 * math.tan(math.radians(15.0)))    # art px (540x960 grid) per radian, vfov 30 deg


def frame_of(t):
    return int(math.floor(t * FPS + 0.5)) % FRAMES


def facing_quads(centers, widths, heights, right, up, kinds, seeds, p0, p1, anchor_bottom=False):
    """Camera-facing quads spanned by `right`/`up` (3,) each; (n*6, 12).  uv.y = 0 at the bottom edge."""
    n = len(centers)
    centers = np.asarray(centers, np.float64).reshape(n, 3)
    V = np.zeros((n, 6, STRIDE), np.float32)
    y0 = 0.0 if anchor_bottom else -0.5
    corners = [(-0.5, y0, 0.0, 0.0), (0.5, y0, 1.0, 0.0), (0.5, y0 + 1.0, 1.0, 1.0),
               (-0.5, y0, 0.0, 0.0), (0.5, y0 + 1.0, 1.0, 1.0), (-0.5, y0 + 1.0, 0.0, 1.0)]
    w = np.asarray(widths, np.float64).reshape(n); h = np.asarray(heights, np.float64).reshape(n)
    for k, (cx, cy, u, v) in enumerate(corners):
        V[:, k, 0:3] = centers + right[None] * (cx * w)[:, None] + up[None] * (cy * h)[:, None]
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 5] = 1.0
    V[:, :, 8] = np.asarray(kinds, np.float32).reshape(-1, 1) if np.ndim(kinds) else float(kinds)
    V[:, :, 9] = np.asarray(seeds, np.float32).reshape(n, 1)
    V[:, :, 10] = np.asarray(p0, np.float32).reshape(n, 1)
    V[:, :, 11] = np.asarray(p1, np.float32).reshape(n, 1)
    return V.reshape(-1, STRIDE)


def oriented_quads(centers, axis_a, axis_b, kinds, seeds, p0, p1):
    """Quads with per-particle span vectors axis_a / axis_b (n,3) (full extents); uv.x along a, uv.y along b."""
    n = len(centers)
    centers = np.asarray(centers, np.float64).reshape(n, 3)
    axis_a = np.asarray(axis_a, np.float64).reshape(n, 3); axis_b = np.asarray(axis_b, np.float64).reshape(n, 3)
    V = np.zeros((n, 6, STRIDE), np.float32)
    corners = [(-0.5, -0.5, 0.0, 0.0), (0.5, -0.5, 1.0, 0.0), (0.5, 0.5, 1.0, 1.0),
               (-0.5, -0.5, 0.0, 0.0), (0.5, 0.5, 1.0, 1.0), (-0.5, 0.5, 0.0, 1.0)]
    for k, (ca, cb, u, v) in enumerate(corners):
        V[:, k, 0:3] = centers + axis_a * ca + axis_b * cb
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 5] = 1.0
    V[:, :, 8] = np.asarray(kinds, np.float32).reshape(-1, 1) if np.ndim(kinds) else float(kinds)
    V[:, :, 9] = np.asarray(seeds, np.float32).reshape(n, 1)
    V[:, :, 10] = np.asarray(p0, np.float32).reshape(n, 1)
    V[:, :, 11] = np.asarray(p1, np.float32).reshape(n, 1)
    return V.reshape(-1, STRIDE)


def snippet(tag):
    txt = (HERE / "shader_snippets.glsl").read_text()
    m = re.search(r"// >>> PASTE \[%s\].*?\n(.*?)// <<< end \[%s\]" % (re.escape(tag), re.escape(tag)), txt, re.S)
    if not m:
        raise RuntimeError(f"block {tag} not found in shader_snippets.glsl")
    return m.group(1)


def all_snippets():
    return {k: snippet(k) for k in ("HF1", "HF2", "HS0", "HS1", "HS2", "HV2", "HL1")}
