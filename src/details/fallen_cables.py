"""Fallen cables: sagging power lines and tram catenary between (possibly leaning) poles, spans cut so the wire
trails to the ground, and tangled wire loops lying on the street. Wires are thin tubes. Metres, Z up, origin at the
centre of the pole row, lowest point at z = 0.

Materials: 'metal_burnt' (wire, steel masts), 'wood' (wooden poles).
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from src.procgen.mesh import Mesh

from . import _geom_b as g
from .base import box, cylinder, ground_at_zero, group_by_material, seeded_rng

NAME = "fallen_cables"


@dataclass(frozen=True, slots=True)
class Params:
    poles: int = 3                  # 0 or >= 2; N poles give N - 1 spans
    span_m: float = 30.0
    pole_height_m: float = 8.0
    pole_material: str = "wood"     # 'wood' or 'metal_burnt'
    wires: int = 3                  # wires per span
    wire_spacing_m: float = 0.5     # distance between wires on the cross-arm
    wire_radius_m: float = 0.012
    sag_m: float = 0.8              # mid-span sag of an intact span
    cut_prob: float = 0.4           # chance a span has been cut and trails to the ground
    lean_deg: float = 10.0          # poles lean up to this angle in a random direction
    tangles: int = 2                # loose tangled wire loops on the ground
    tangle_radius_m: float = 1.5

    def __post_init__(self) -> None:
        g.in_int("poles", self.poles, 0, 14)
        g.need(self.poles != 1, "poles must be 0 or at least 2")
        g.in_range("span_m", self.span_m, 5.0, 80.0)
        g.in_range("pole_height_m", self.pole_height_m, 3.0, 16.0)
        g.one_of("pole_material", self.pole_material, ("wood", "metal_burnt"))
        g.in_int("wires", self.wires, 1, 8)
        g.in_range("wire_spacing_m", self.wire_spacing_m, 0.05, 1.5)
        g.in_range("wire_radius_m", self.wire_radius_m, 0.004, 0.04)
        g.in_range("sag_m", self.sag_m, 0.0, 8.0)
        g.in_range("cut_prob", self.cut_prob, 0.0, 1.0)
        g.in_range("lean_deg", self.lean_deg, 0.0, 80.0)
        g.in_int("tangles", self.tangles, 0, 14)
        g.in_range("tangle_radius_m", self.tangle_radius_m, 0.3, 8.0)
        g.need(self.poles >= 2 or self.tangles >= 1, "need at least 2 poles or 1 tangle")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Params":
        return g.parse(cls, d)


def _span_points(a: np.ndarray, b: np.ndarray, sag: float, r: float, n: int) -> np.ndarray:
    t = np.linspace(0.0, 1.0, n)[:, None]
    pts = a + (b - a) * t
    pts[:, 2] -= sag * 4 * t[:, 0] * (1 - t[:, 0])
    pts[:, 2] = np.maximum(pts[:, 2], r)
    return pts


def _trailing(a: np.ndarray, b: np.ndarray, sag: float, r: float, n: int, rng: np.random.Generator,
              tail_m: float) -> np.ndarray:
    """From anchor ``a`` the wire falls towards ``b`` (on the ground) and then snakes along the ground."""
    land = np.array([b[0], b[1], r])
    head = _span_points(a, land, sag * 0.5, r, n)
    head[-1, 2] = r
    ang = math.atan2(land[1] - a[1], land[0] - a[0]) + rng.uniform(-1.0, 1.0)
    k = max(3, n // 3)
    tail = [head[-1]]
    for _ in range(k):
        ang += rng.normal(0, 0.55)
        step = tail_m / k
        nxt = tail[-1] + np.array([step * math.cos(ang), step * math.sin(ang), 0.0])
        nxt[2] = r + (0.04 * rng.random() if rng.random() < 0.3 else 0.0)
        tail.append(nxt)
    return np.vstack([head, np.array(tail[1:])])


def _tangle(center: np.ndarray, radius: float, r: float, rng: np.random.Generator, n: int) -> np.ndarray:
    turns = rng.uniform(2.0, 4.0)
    t = np.linspace(0.0, turns * 2 * math.pi, n * 2)
    rad = radius * (0.35 + 0.65 * np.abs(np.sin(0.37 * t + rng.uniform(0, 6.28))))
    drift = np.stack([np.cos(0.21 * t + rng.uniform(0, 6.28)), np.sin(0.17 * t + rng.uniform(0, 6.28))], axis=1) * radius * 0.4
    x = center[0] + rad * np.cos(t) + drift[:, 0]
    y = center[1] + rad * np.sin(t) * 0.8 + drift[:, 1]
    z = r + 0.05 * (1 + np.sin(2.3 * t + rng.uniform(0, 6.28))) * rng.uniform(0.5, 1.0)
    return np.stack([x, y, z], axis=1)


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    rng = seeded_rng(seed, NAME)
    near = lod == "near"
    p = params
    n_pts, sides = (24, 5) if near else (7, 3)
    r = p.wire_radius_m
    parts: list[Mesh] = []
    tops: list[list[np.ndarray]] = []
    for i in range(p.poles):
        x = (i - (p.poles - 1) / 2) * p.span_m + rng.normal(0, 0.4)
        y = rng.normal(0, 0.5)
        lean, psi = rng.uniform(0, p.lean_deg), rng.uniform(0, 360)
        rot = g.rotation(ry=lean, rz=psi)
        h = p.pole_height_m
        rb = 0.14 if p.pole_material == "wood" else 0.1
        pole = [cylinder((0, 0, 0), rb, h, 8 if near else 4, p.pole_material, radius_top=rb * 0.6)]
        width = (p.wires - 1) * p.wire_spacing_m
        if near:
            pole.append(box((0, 0, h - 0.25), (0.12, width + 0.5, 0.1), material=p.pole_material))
        parts += g.xform(pole, rot, (x, y, 0.0))
        tops.append([rot @ np.array([0.0, (k - (p.wires - 1) / 2) * p.wire_spacing_m, h - 0.2]) + np.array([x, y, 0.0])
                     for k in range(p.wires)])
    for i in range(p.poles - 1):
        cut = rng.random() < p.cut_prob
        sag = p.sag_m * rng.uniform(0.7, 1.3)
        end_free = rng.random() < 0.5
        land_u = rng.uniform(0.45, 0.9)
        lateral = rng.normal(0, 1.5)
        for k in range(p.wires):
            a, b = tops[i][k], tops[i + 1][k]
            if cut:
                src, dst = (a, b) if not end_free else (b, a)
                land = src + (dst - src) * land_u + np.array([0.0, lateral + k * p.wire_spacing_m * 0.5, 0.0])
                pts = _trailing(src, land, max(sag, 0.5), r, n_pts, rng, tail_m=p.span_m * rng.uniform(0.15, 0.4))
            else:
                pts = _span_points(a, b, sag + rng.normal(0, 0.05), r, n_pts)
            parts.append(g.tube(pts, r, sides, "metal_burnt"))
    span_total = max(1, p.poles - 1) * p.span_m
    for _ in range(p.tangles):
        c = np.array([rng.uniform(-0.5, 0.5) * span_total * (1 if p.poles else 0.0), rng.normal(0, 2.0 + p.tangle_radius_m), 0.0])
        parts.append(g.tube(_tangle(c, p.tangle_radius_m, r * 1.2, rng, n_pts), r * 1.2, sides, "metal_burnt"))
    return group_by_material(ground_at_zero(parts))
