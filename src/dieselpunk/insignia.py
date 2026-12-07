"""Two INVENTED faction emblems as RGBA textures, cached in assets/textures/.

EAST  "split ring and compass star": bone-white roundel, a rust ring broken on
      the two diagonals, a bold four-pointed star (long vertical points) in rust.
WEST  "wheel and chevrons": off-white roundel, a thick slate ring, two stacked
      upward chevrons in slate, a short slate base bar.

Both are drawn with signed-distance maths on a supersampled grid, then area
down-sampled, so 64 px and 256 px variants stay crisp. Neither resembles any
real political or military symbol (no swastika, SS runes, iron cross,
hammer-and-sickle, five-pointed red star, sun-wheel or lambda).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from src.core.common import ROOT
from .materials import EAST, WEST

RUST = (0.55, 0.12, 0.08)
BONE = (0.86, 0.82, 0.72)
SLATE = (0.06, 0.06, 0.07)
OFFWHITE = (0.90, 0.88, 0.84)

TEX_DIR = ROOT / "assets" / "textures"
SIZES = (64, 256)


def _grid(n):
    s = (np.arange(n) + 0.5) / n * 2 - 1
    x, y = np.meshgrid(s, -s)          # y up (row 0 = top of the image)
    return x, y


def _aa(sdf, px):
    """Coverage from a signed distance (negative inside), ~1 px anti-aliasing."""
    return np.clip(0.5 - sdf / px, 0.0, 1.0)


def _paint(rgba, cov, col):
    cov = cov[..., None]
    rgba[..., :3] = rgba[..., :3] * (1 - cov) + np.asarray(col)[None, None, :] * cov
    rgba[..., 3:] = np.maximum(rgba[..., 3:], cov)


def emblem_east(n: int = 1024) -> np.ndarray:
    x, y = _grid(n)
    px = 2.0 / n
    r = np.hypot(x, y)
    rgba = np.zeros((n, n, 4), np.float32)
    # roundel
    _paint(rgba, _aa(r - 0.94, px), BONE)
    # split ring: broken on the two diagonals (gaps of 2 x 17 degrees)
    ring = np.maximum(0.66 - r, r - 0.82)
    ang = np.degrees(np.arctan2(y, x))
    a45 = (ang - 45) % 180                      # 0 at 45 deg and at 225 deg
    gap_mask = (a45 < 17) | (a45 > 163)
    _paint(rgba, _aa(ring, px) * (1 - gap_mask), RUST)
    # four-pointed star: concave diamond |x|^k + |y|^k = 1, stretched vertically
    sx, sy = 0.44, 0.60
    k = 0.62
    f = (np.abs(x) / sx) ** k + (np.abs(y) / sy) ** k - 1.0
    star = _aa(f * 0.25, px)
    _paint(rgba, star, RUST)
    # small bone centre pip so the star reads as a wheel hub at tiny sizes
    _paint(rgba, _aa(r - 0.075, px), BONE)
    return rgba


def emblem_west(n: int = 1024) -> np.ndarray:
    x, y = _grid(n)
    px = 2.0 / n
    r = np.hypot(x, y)
    rgba = np.zeros((n, n, 4), np.float32)
    # roundel with a slightly angular (16-gon) edge: dieselpunk stamping look
    ang = np.arctan2(y, x)
    poly = r * np.cos((ang % (np.pi / 8)) - np.pi / 16) / np.cos(np.pi / 16)
    _paint(rgba, _aa(poly - 0.94, px), OFFWHITE)
    # thick wheel ring
    _paint(rgba, _aa(np.maximum(0.70 - r, r - 0.86), px), SLATE)
    # two upward chevrons (strokes at 45 deg), clipped to the inner disc
    def chevron(y0, half_w, thick):
        d = np.abs((y - y0) + np.abs(x) * 0.85) - thick
        d = np.maximum(d, np.abs(x) - half_w)
        return d
    inner = r - 0.62
    c1 = np.maximum(chevron(0.34, 0.46, 0.085), inner)
    c2 = np.maximum(chevron(0.00, 0.46, 0.085), inner)
    _paint(rgba, _aa(c1, px), SLATE)
    _paint(rgba, _aa(c2, px), SLATE)
    # short base bar
    bar = np.maximum(np.abs(y + 0.40) - 0.065, np.abs(x) - 0.26)
    _paint(rgba, _aa(bar, px), SLATE)
    return rgba


def _downsample(img: np.ndarray, size: int) -> np.ndarray:
    import cv2
    # premultiply before area filtering so edge colour does not bleed black
    pm = img.copy()
    pm[..., :3] *= pm[..., 3:]
    small = cv2.resize(pm, (size, size), interpolation=cv2.INTER_AREA)
    a = np.maximum(small[..., 3:], 1e-4)
    small[..., :3] = np.where(small[..., 3:] > 1e-4, small[..., :3] / a, 0.0)
    return np.clip(small, 0, 1)


def texture_path(faction: int, size: int) -> Path:
    name = "east" if faction == EAST else "west"
    return TEX_DIR / f"insignia_{name}_{size}.png"


def insignia_texture(faction: int, size: int = 256, cache: bool = True) -> np.ndarray:
    """(size,size,4) uint8 straight-alpha RGBA, row 0 = top. Cached as PNG in assets/textures."""
    import cv2
    p = texture_path(faction, size)
    if cache and p.exists():
        img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
        if img is not None and img.ndim == 3 and img.shape[2] == 4 and img.shape[0] == size:
            return cv2.cvtColor(img, cv2.COLOR_BGRA2RGBA)
    hi = emblem_east() if faction == EAST else emblem_west()
    img = (_downsample(hi, size) * 255 + 0.5).astype(np.uint8)
    if cache:
        p.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(p), cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA))
    return img


def generate_all(sizes=SIZES) -> dict:
    """Write every cached emblem PNG; returns {(faction, size): path}."""
    out = {}
    for f in (EAST, WEST):
        for s in sizes:
            insignia_texture(f, s, cache=True)
            out[(f, s)] = texture_path(f, s)
    return out


if __name__ == "__main__":
    for k, v in generate_all().items():
        print(k, v)
