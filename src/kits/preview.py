"""CPU preview of a kit: shaded orthographic/oblique views with a painter's algorithm (no GPU, no engine). For quick looks
and contact sheets of states; the real picture comes from the renderer."""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageDraw

PALETTE = {"stone": (176, 168, 150), "concrete_broken": (150, 150, 146), "metal_burnt": (150, 96, 70), "glass": (90, 130, 150),
           "wood": (130, 100, 70), "ash": (60, 60, 60)}


def render(meshes, size=(360, 360), yaw_deg=35.0, pitch_deg=20.0, extent: float | None = None, bg=(22, 24, 30)) -> Image.Image:
    img = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(img)
    tris, cols = [], []
    for m in meshes:
        t = m.positions[m.faces].astype(np.float64)
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        tris.append(t)
        cols.append((np.tile(np.array(PALETTE.get(m.material, (170, 170, 170)), float), (len(t), 1)), n))
    T = np.concatenate(tris)
    C = np.concatenate([c for c, _ in cols])
    N = np.concatenate([n for _, n in cols])
    a, e = math.radians(yaw_deg), math.radians(pitch_deg)
    ca, sa, ce, se = math.cos(a), math.sin(a), math.cos(e), math.sin(e)
    # view: rotate about Z by yaw, then tilt by pitch; screen x = rotated x, screen y = z*ce + y'*se, depth = y'*ce - z*se
    def proj(P):
        x = P[..., 0] * ca - P[..., 1] * sa
        y = P[..., 0] * sa + P[..., 1] * ca
        return x, P[..., 2] * ce + y * se, y * ce - P[..., 2] * se
    sx, sy, dp = proj(T)
    ext = extent or max(np.ptp(sx), np.ptp(sy)) * 1.08
    cx, cy = (sx.min() + sx.max()) / 2, (sy.min() + sy.max()) / 2
    k = min(size) / ext
    order = np.argsort(-dp.mean(axis=1))
    light = np.array([0.5, -0.6, 0.65])
    light /= np.linalg.norm(light)
    ld = np.array([light[0] * ca - light[1] * sa, light[0] * sa + light[1] * ca, light[2]])
    lam = np.clip(N @ light, 0, 1) * 0.65 + 0.35
    for i in order:
        pts = [(size[0] / 2 + (sx[i, j] - cx) * k, size[1] * 0.92 - (sy[i, j] - sy.min()) * k) for j in range(3)]
        d.polygon(pts, fill=tuple(int(v) for v in C[i] * lam[i]))
    return img


def sheet(rows: list[list], labels: list[str] | None = None, cell=(300, 300)) -> Image.Image:
    """rows: list of lists of meshes-lists; returns a grid image."""
    h = len(rows)
    w = max(len(r) for r in rows)
    out = Image.new("RGB", (w * cell[0], h * cell[1]), (12, 12, 16))
    for y, r in enumerate(rows):
        for x, meshes in enumerate(r):
            out.paste(render(meshes, cell), (x * cell[0], y * cell[1]))
    return out
