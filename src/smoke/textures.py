"""Deterministic procedural textures: tileable 3D fbm noise, blue noise
(void-and-cluster), and the signed-distance field of an anonymous human profile
used to bias the two signature smoke columns."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage

from src.core.common import ROOT, rng
from src.core.scene import paths

CACHE = ROOT / "assets" / "textures"
CACHE.mkdir(parents=True, exist_ok=True)


def _value_noise_3d(n, grid, r):
    g = r.random((grid, grid, grid)).astype(np.float32)
    # tileable trilinear upsampling
    idx = np.arange(n) * grid / n
    i0 = np.floor(idx).astype(int) % grid
    i1 = (i0 + 1) % grid
    f = (idx - np.floor(idx)).astype(np.float32)
    f = f * f * (3 - 2 * f)
    def lerp_axis(a, axis):
        a0 = np.take(a, i0, axis=axis); a1 = np.take(a, i1, axis=axis)
        shape = [1, 1, 1]; shape[axis] = n
        ff = f.reshape(shape)
        return a0 * (1 - ff) + a1 * ff
    a = lerp_axis(g, 0); a = lerp_axis(a, 1); a = lerp_axis(a, 2)
    return a


def noise3d(n=128, seed=7):
    p = CACHE / f"noise3d_{n}.npy"
    if p.exists():
        return np.load(p)
    r = rng(seed, 3)
    fbm = np.zeros((n, n, n), np.float32)
    amp, tot = 0.5, 0.0
    for o, grid in enumerate([8, 16, 32, 64]):
        fbm += amp * _value_noise_3d(n, grid, r)
        tot += amp; amp *= 0.5
    fbm /= tot
    low = _value_noise_3d(n, 6, r) * 0.6 + _value_noise_3d(n, 12, r) * 0.4
    tex = np.stack([fbm, low], axis=-1).astype(np.float16)
    np.save(p, tex)
    return tex


def blue_noise(n=64, seed=11):
    """Void-and-cluster blue noise, values in [0,1)."""
    p = CACHE / f"bluenoise_{n}.npy"
    if p.exists():
        return np.load(p)
    r = rng(seed, 5)
    sigma = 1.9
    def energy(b):
        return ndimage.gaussian_filter(b.astype(np.float32), sigma, mode="wrap")
    binary = np.zeros((n, n), bool)
    init = r.random((n, n)) < 0.1
    binary[:] = init
    # initial pattern relaxation
    for _ in range(n * n // 4):
        e = energy(binary)
        c = np.unravel_index(np.argmax(np.where(binary, e, -1)), e.shape)
        binary[c] = False
        e = energy(binary)
        v = np.unravel_index(np.argmin(np.where(binary, 9e9, e)), e.shape)
        if v == c:
            binary[c] = True
            break
        binary[v] = True
    rank = np.zeros((n, n), np.int32)
    ones = binary.sum()
    b = binary.copy()
    for k in range(ones - 1, -1, -1):
        e = energy(b)
        c = np.unravel_index(np.argmax(np.where(b, e, -1)), e.shape)
        b[c] = False
        rank[c] = k
    b = binary.copy()
    for k in range(ones, n * n):
        e = energy(b)
        v = np.unravel_index(np.argmin(np.where(b, 9e9, e)), e.shape)
        b[v] = True
        rank[v] = k
    bn = (rank + 0.5) / (n * n)
    np.save(p, bn.astype(np.float32))
    return bn.astype(np.float32)


PROFILE = [  # anonymous human profile facing +x, normalised (x right, y up)
    (0.00, 0.00), (0.04, 0.16), (0.08, 0.26), (0.24, 0.31), (0.36, 0.38), (0.40, 0.43), (0.36, 0.47),
    (0.43, 0.515), (0.39, 0.555), (0.56, 0.615), (0.49, 0.69), (0.42, 0.77), (0.44, 0.86), (0.36, 0.95),
    (0.20, 1.00), (0.00, 0.99), (-0.20, 0.93), (-0.34, 0.78), (-0.33, 0.58), (-0.24, 0.42), (-0.19, 0.28),
    (-0.18, 0.14), (-0.18, 0.00),
]


def profile_sdf(n=256):
    """Signed distance (negative inside) of the profile polygon; units: profile widths (~1.0 = full box)."""
    p = CACHE / f"profile_sdf_{n}.npy"
    if p.exists():
        return np.load(p)
    img = np.zeros((n, n), np.uint8)
    pts = np.array([((x + 1) * 0.5 * (n - 1), (1 - y) * (n - 1)) for x, y in PROFILE], np.int32)
    cv2.fillPoly(img, [pts], 255)
    # soften the polygon a little so the silhouette is organic
    img = cv2.GaussianBlur(img, (0, 0), 2.0)
    inside = img > 127
    d_in = ndimage.distance_transform_edt(inside)
    d_out = ndimage.distance_transform_edt(~inside)
    sdf = (d_out - d_in) / n
    sdf = sdf[::-1].astype(np.float32)  # row 0 = bottom (y=0)
    np.save(p, sdf)
    return sdf


if __name__ == "__main__":
    t = noise3d(); print("noise", t.shape, t.dtype, float(t[..., 0].mean()))
    b = blue_noise(); print("blue", b.shape)
    s = profile_sdf(); print("sdf", s.shape, s.min(), s.max())
    cv2.imwrite(str(paths().previews / "profile_sdf.png"), np.clip(128 + s[::-1] * 600, 0, 255).astype(np.uint8))
