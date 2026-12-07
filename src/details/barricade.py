"""Improvised barricade: a line of stacked pallets, furniture, sandbags, concrete blocks and wrecked cars with barbed
wire along the top. The line runs along x, ``length_m`` long and about ``height_m`` tall; origin at the footprint
centre, lowest point z = 0. ``mix`` gives the weight of each item type (pallet, furniture, sandbag, block, car).
Materials: wood, cloth, concrete_broken, stone, metal_burnt.
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from src.procgen.mesh import Mesh
from . import base
from ._solid_parts import centre_xy, check_lod, finish, params_from_dict, rod, rot_matrix, xform

NAME = "barricade"
ITEMS = ("pallet", "furniture", "sandbag", "block", "car")
_FOOT = {"pallet": (1.2, 0.8, 0.15), "furniture": (0.9, 0.5, 1.0), "sandbag": (0.55, 0.32, 0.18),
         "block": (1.2, 0.6, 0.6), "car": (4.5, 1.8, 1.4)}


@dataclass(frozen=True)
class Params:
    length_m: float = 6.0
    height_m: float = 1.5
    mix: tuple = (3.0, 2.0, 1.0, 0.0, 0.0)   # weights of pallet, furniture, sandbag, block, car
    wire: float = 0.5                         # 0..1: density of barbed wire on top
    disorder: float = 0.3                     # 0..1: yaw/tilt/offset jitter

    @classmethod
    def from_dict(cls, d: Any) -> "Params":
        p = params_from_dict(cls, d, num={"length_m": (1.0, 60.0), "height_m": (0.3, 4.0), "mix": (0.0, 100.0),
                                          "wire": (0.0, 1.0), "disorder": (0.0, 1.0)}, any_order=("mix",))
        if sum(p.mix) <= 0:
            raise ValueError("barricade.mix: at least one weight must be positive")
        return p


def _item(kind: str, rng: np.random.Generator, lod: str) -> tuple[list[Mesh], tuple[float, float, float]]:
    """Mesh of one item centred on x = y = 0 standing on z = 0, and its footprint (sx, sy, sz)."""
    sx, sy, sz = _FOOT[kind]
    near = lod == "near"
    if kind == "pallet":
        if not near:
            return [base.box((0, 0, sz / 2), (sx, sy, sz), 0.0, "wood")], (sx, sy, sz)
        parts = [base.box((0, y, sz - 0.011), (sx, 0.1, 0.022), 0.0, "wood") for y in (-0.33, 0.0, 0.33)]
        parts += [base.box((x, 0, 0.06), (0.1, sy, 0.1), 0.0, "wood") for x in (-0.55, 0.0, 0.55)]
        return parts, (sx, sy, sz)
    if kind == "furniture":
        w, d, h = sx * rng.uniform(0.7, 1.3), sy * rng.uniform(0.8, 1.2), sz * rng.uniform(0.4, 1.9)
        return [base.box((0, 0, h / 2), (w, d, h), 0.0, "wood")], (w, d, h)
    if kind == "sandbag":
        return [base.box((0, 0, sz / 2), (sx, sy, sz), 0.0, "cloth", tilt_deg=(0, 0))], (sx, sy, sz)
    if kind == "block":
        return [base.box((0, 0, sz / 2), (sx, sy, sz), 0.0, str(rng.choice(["concrete_broken", "stone"])))], (sx, sy, sz)
    parts = [base.box((0, 0, 0.3 + 0.35), (sx, sy, 0.6), 0.0, "metal_burnt"),
             base.box((-0.2, 0, 0.95 + 0.25), (sx * 0.5, sy * 0.9, 0.5), 0.0, "metal_burnt")]
    if near:
        parts += [base.box((x, s * 0.85, 0.2), (0.7, 0.2, 0.4), 0.0, "ash") for x in (-1.4, 1.4) for s in (-1, 1)]
    return parts, (sx, sy, sz)


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    check_lod(lod)
    p = params
    rng = base.seeded_rng(seed, NAME)
    w = np.asarray(p.mix, dtype=np.float64) / sum(p.mix)
    meshes: list[Mesh] = []
    x = 0.0
    tops: list[tuple[float, float]] = []   # (x, z) of the column tops, for the wire
    while x < p.length_m:
        col_h, col_items = 0.0, 0
        footprint_x = 0.0
        while col_h < p.height_m * rng.uniform(0.75, 1.0) and col_items < 12:
            kind = ITEMS[int(rng.choice(len(ITEMS), p=w))]
            parts, (sx, sy, sz) = _item(kind, rng, lod)
            if kind == "car" and col_items > 0:
                continue
            across = kind == "car"     # cars lie across the line
            yaw = (90.0 if across else 0.0) + rng.uniform(-1, 1) * 35 * p.disorder
            tilt = (rng.uniform(-1, 1) * 12 * p.disorder, rng.uniform(-1, 1) * 12 * p.disorder) if kind in ("pallet", "sandbag") else (0, 0)
            off = rng.uniform(-1, 1) * 0.25 * p.disorder
            R = rot_matrix(tilt[0], tilt[1], yaw)
            meshes += xform(parts, R, (x + (sy if across else sx) / 2, off, col_h))
            col_h += sz * (1.0 if kind != "car" else 1.0)
            footprint_x = max(footprint_x, sy if across else sx)
            col_items += 1
            if kind == "car":
                break
        x += max(footprint_x, 0.3) * 0.95
        tops.append((x - footprint_x / 2, col_h))
    n_wire = int(round(p.wire * 3)) if lod == "near" else 0
    for k in range(n_wire):
        z0 = max(t[1] for t in tops) + 0.12 + 0.15 * k
        pts = []
        for i in range(int(p.length_m / 0.35) + 1):
            xx = min(i * 0.35, x)
            pts.append(np.array([xx, 0.12 * math.sin(i * 1.9 + k) * (1 if i % 2 else -1), z0 + 0.12 * (i % 2)]))
        for a, b in zip(pts[:-1], pts[1:]):
            meshes.append(rod(a, b, 0.008, "metal_burnt", 4))
    return finish(centre_xy(meshes))
