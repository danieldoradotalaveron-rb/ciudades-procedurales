"""Street furniture knocked down: toppled bench, bent lamp post, fallen sign post, bollards. Real sizes: bench
1.8 x 0.6 x 0.85 m, lamp post 6-9 m, sign post ~3.2 m, bollard 0.24 x 0.9 m. Origin at the footprint centre, z = 0 low.

``kind`` selects the object; the parameters shared by all of them are ``lean_deg`` (0 = standing, 90 = lying) and
``damage`` (0..1: missing slats, bends, torn-out bollards). Materials: metal_burnt, wood, glass, concrete_broken, stone.
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from src.procgen.mesh import Mesh
from . import base
from ._solid_parts import centre_xy, check_lod, finish, lump, params_from_dict, rod, rot_matrix, xform

NAME = "street_furniture_down"
KINDS = ("bench", "lamp_post", "sign_post", "bollards")


@dataclass(frozen=True)
class Params:
    kind: str = "bench"
    length_m: float = 1.8           # bench length / post height / bollard row spacing x count handled by count
    lean_deg: float = 90.0
    bend_deg: float = 30.0          # lamp/sign: extra bend of the upper part
    bend_at: float = 0.6            # fraction of the height where the bend is
    damage: float = 0.3
    count: int = 5                  # bollards in the row
    spacing_m: float = 1.6
    material: str = "metal_burnt"   # bollards: metal_burnt | stone | concrete_broken
    yaw_deg: float = 0.0

    @classmethod
    def from_dict(cls, d: Any) -> "Params":
        return params_from_dict(cls, d, num={
            "length_m": (0.4, 14.0), "lean_deg": (0.0, 90.0), "bend_deg": (0.0, 120.0), "bend_at": (0.1, 0.95),
            "damage": (0.0, 1.0), "count": (1, 40), "spacing_m": (0.3, 6.0), "yaw_deg": (-360.0, 360.0),
        }, choices={"kind": KINDS, "material": ("metal_burnt", "stone", "concrete_broken")})


def _bench(p: Params, rng: np.random.Generator, lod: str) -> list[Mesh]:
    L, D = p.length_m, 0.6
    if lod == "far":
        return xform([base.box((0, 0, 0.425), (L, D, 0.85), 0.0, "wood")], rot_matrix(-p.lean_deg * 0.9, 0, 0))
    out: list[Mesh] = []
    for i in range(5):    # seat slats
        if rng.uniform() < p.damage * 0.5:
            continue
        out.append(base.box((0, -0.2 + i * 0.1, 0.45), (L, 0.08, 0.04), 0.0, "wood"))
    for i in range(3):    # back slats
        if rng.uniform() < p.damage * 0.5:
            continue
        out.append(base.box((0, -0.27, 0.56 + i * 0.1), (L, 0.04, 0.08), 0.0, "wood", tilt_deg=(-8, 0)))
    for x in (-L / 2 + 0.15, L / 2 - 0.15):   # cast legs
        out.append(base.box((x, 0, 0.22), (0.05, 0.5, 0.44), 0.0, "metal_burnt"))
        out.append(base.box((x, -0.27, 0.44), (0.05, 0.05, 0.8), 0.0, "metal_burnt", tilt_deg=(-8, 0)))
    return xform(out, rot_matrix(-p.lean_deg, 0, 0))


def _post(p: Params, rng: np.random.Generator, lod: str, lamp: bool) -> list[Mesh]:
    H = p.length_m
    n = 2 if lod == "far" else 6
    r0, r1 = (0.09, 0.05) if lamp else (0.035, 0.03)
    sides = 8 if lod == "near" else 5
    lean = math.radians(p.lean_deg)
    d_low = np.array([math.sin(lean), 0.0, math.cos(lean)])
    bend = math.radians(p.bend_deg * (0.5 + 0.5 * p.damage))
    d_up = np.array([math.sin(lean + bend), 0.0, math.cos(lean + bend)])
    pts = [np.zeros(3)]
    for i in range(1, n + 1):
        t = i / n
        up = max(0.0, t - p.bend_at) / max(1e-6, 1 - p.bend_at)
        d = d_low if t <= p.bend_at else d_low * (1 - up * 0.6) + d_up * (up * 0.6)
        pts.append(pts[-1] + d / np.linalg.norm(d) * (H / n))
    out = [rod(pts[i], pts[i + 1], r0 + (r1 - r0) * i / n, "metal_burnt", sides, r0 + (r1 - r0) * (i + 1) / n) for i in range(n)]
    out.append(lump(rng, (0, 0, 0.1), (0.5, 0.5, 0.25), "concrete_broken", 0.0))        # torn base block
    tip, dirv = pts[-1], (pts[-1] - pts[-2]) / np.linalg.norm(pts[-1] - pts[-2])
    if lamp:
        side = np.array([0.0, 1.0, 0.0])
        out.append(rod(tip, tip + side * 1.2, 0.035, "metal_burnt", sides))
        out.append(base.box(tuple(tip + side * 1.2), (0.6, 0.3, 0.18), 0.0, "metal_burnt"))
        if lod == "near" and rng.uniform() > p.damage:
            out.append(base.box(tuple(tip + side * 1.2 - [0, 0, 0.1]), (0.5, 0.25, 0.04), 0.0, "glass"))
    else:
        plate = base.box((0, 0, 0), (0.6, 0.02, 0.6), 0.0, "metal_burnt", tilt_deg=(0, float(rng.uniform(-10, 10))))
        out += xform([plate], np.eye(3), tuple(tip - dirv * 0.35))
        out.append(rod(tip - dirv * 0.05, tip - dirv * 0.05 + np.array([0, 0.0, 0.0001]) + dirv * 0.05, 0.02, "metal_burnt", 4))
    return out


def _bollards(p: Params, rng: np.random.Generator, lod: str) -> list[Mesh]:
    out: list[Mesh] = []
    sides = 10 if lod == "near" else 5
    for i in range(p.count):
        x = (i - (p.count - 1) / 2) * p.spacing_m + rng.uniform(-0.1, 0.1)
        u = rng.uniform()
        if u < p.damage * 0.3:
            continue                                    # torn out, only a stump
        height = p.length_m if p.length_m < 3 else 0.9
        lean = 0.0 if u > p.damage else float(rng.uniform(25, 90))
        b = base.cylinder((0, 0, 0), 0.12, height, sides, p.material, radius_top=0.11)
        out += xform([b], rot_matrix(0, lean, rng.uniform(0, 360)), (x, rng.uniform(-0.15, 0.15), 0))
    if not out:
        out.append(lump(rng, (0, 0, 0.1), (0.3, 0.3, 0.2), p.material))
    return out


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    check_lod(lod)
    p = params
    rng = base.seeded_rng(seed, NAME)
    if p.kind == "bench":
        parts = _bench(p, rng, lod)
    elif p.kind == "bollards":
        parts = _bollards(p, rng, lod)
    else:
        parts = _post(p, rng, lod, p.kind == "lamp_post")
    parts = xform(parts, rot_matrix(0, 0, p.yaw_deg))
    return finish(centre_xy(parts))
