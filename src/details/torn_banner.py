"""Ripped banners, posters and flags: cloth strips hanging from a frame, a wall or a flagpole. Metres, Z up, origin at
the centre of the foot of the support, lowest point (the support's foot) at z = 0.

* ``frame``: two posts and a top bar; ``width_m`` wide, cloth of up to ``drop_m`` hanging from the bar at ``height_m``.
* ``wall``: a broken wall slab ``width_m`` x ``height_m``; the cloth hangs from its top edge.
* ``pole``: a pole of ``height_m``; a flag ``width_m`` long and ``drop_m`` high is torn into strips from the pole.

Materials: 'cloth', 'metal_burnt' (frame, pole), 'concrete_broken' (wall).
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from src.procgen.mesh import Mesh

from . import _geom_b as g
from .base import box, cylinder, group_by_material, seeded_rng

NAME = "torn_banner"
MOUNTS = ("frame", "wall", "pole")


@dataclass(frozen=True, slots=True)
class Params:
    mount: str = "frame"
    width_m: float = 6.0
    height_m: float = 5.0        # height of the support (top bar / top of the wall / top of the pole)
    drop_m: float = 3.0          # length of the longest strip (flag: height of the flag)
    strips: int = 8
    tear: float = 0.5            # 0 = nearly whole, 1 = shredded: shorter, narrower, more varied strips
    sway_deg: float = 12.0       # how far strips swing out of the vertical (flag: droop of the tip)
    billow_m: float = 0.15       # out-of-plane wave amplitude

    def __post_init__(self) -> None:
        g.one_of("mount", self.mount, MOUNTS)
        g.in_range("width_m", self.width_m, 0.4, 40.0)
        g.in_range("height_m", self.height_m, 0.5, 20.0)
        g.in_range("drop_m", self.drop_m, 0.3, 20.0)
        g.need(self.mount == "pole" or self.drop_m <= self.height_m, "drop_m cannot exceed height_m")
        g.in_int("strips", self.strips, 1, 40)
        g.in_range("tear", self.tear, 0.0, 1.0)
        g.in_range("sway_deg", self.sway_deg, 0.0, 60.0)
        g.in_range("billow_m", self.billow_m, 0.0, 2.0)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Params":
        return g.parse(cls, d)


def _strip(rng: np.random.Generator, anchor: np.ndarray, phi0: float, length: float, width: float, bend: float,
           billow: float, rows: int, taper: float) -> Mesh:
    t = np.linspace(0.0, 1.0, rows)
    phi = np.radians(phi0) * (1.0 - bend * t)
    seg = length / (rows - 1)
    d = np.stack([np.sin(phi), np.zeros(rows), -np.cos(phi)], axis=1)
    centre = anchor + np.cumsum(np.vstack([np.zeros(3), d[:-1] * seg]), axis=0)
    ph = rng.uniform(0, 2 * math.pi)
    centre[:, 1] += billow * np.sin(2 * math.pi * rng.uniform(0.6, 1.6) * t + ph) * t
    w = width * np.clip(1.0 - taper * t ** 2, 0.15, 1.0) * (0.5)
    w[-1] *= rng.uniform(0.25, 1.0)             # ragged tip
    perp = np.stack([np.cos(phi), np.zeros(rows), np.sin(phi)], axis=1)
    return g.ribbon(centre - perp * w[:, None], centre + perp * w[:, None], "cloth")


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    rng = seeded_rng(seed, NAME)
    near = lod == "near"
    p = params
    rows = 10 if near else 3
    n = p.strips if near else max(1, min(p.strips, 4))
    parts: list[Mesh] = []
    W, H = p.width_m, p.height_m
    if p.mount == "frame":
        for sx in (-1, 1):
            parts.append(cylinder((sx * (W / 2 + 0.08), 0, 0), 0.07, H + 0.1, 8 if near else 4, "metal_burnt"))
        parts.append(box((0, 0, H + 0.05), (W + 0.3, 0.08, 0.08), material="metal_burnt"))
        if near:
            for sx in (-1, 1):
                parts.append(box((sx * (W / 2 + 0.5), 0.6, 0.9), (0.05, 0.05, 1.8), material="metal_burnt",
                                 tilt_deg=(-35 if True else 0, 0)))
        base_y, top_z = 0.0, H
    elif p.mount == "wall":
        th = rng.uniform(0.2, 0.35)
        rim = np.cumsum(rng.uniform(-0.25, 0.25, 6))
        parts.append(box((0, 0, H / 2), (W, th, H), material="concrete_broken"))
        if near:
            for i in range(6):   # broken top edge
                bw = W / 6
                parts.append(box((-W / 2 + bw * (i + 0.5), 0, H + 0.1 * rim[i] + 0.05), (bw * 0.9, th * 0.9, 0.1 + abs(rim[i]) * 0.2),
                                 material="concrete_broken", yaw_deg=rng.uniform(-5, 5)))
        base_y, top_z = th / 2 + 0.03, H
    else:
        parts.append(cylinder((0, 0, 0), 0.06, H, 8 if near else 4, "metal_burnt", radius_top=0.035))
        base_y, top_z = 0.0, H
    sway = p.sway_deg
    if p.mount == "pole":
        fh = p.drop_m
        for i in range(n):
            zc = top_z - fh * (i + 0.5) / n
            length = W * (1.0 - p.tear * rng.uniform(0.0, 0.75))
            if rng.random() < p.tear * 0.25:
                length *= 0.3
            parts.append(_strip(rng, np.array([0.06, base_y, zc]), 90.0 - rng.uniform(0, 15), length,
                                fh / n * rng.uniform(0.7, 1.05) , 0.2 + sway / 150.0 + rng.uniform(-0.05, 0.1), p.billow_m,
                                rows, 0.35 + 0.5 * p.tear))
    else:
        slot = W / n
        for i in range(n):
            x = -W / 2 + slot * (i + 0.5) + rng.uniform(-0.1, 0.1) * slot
            length = p.drop_m * (1.0 - p.tear * rng.uniform(0.0, 0.8))
            if rng.random() < p.tear * 0.3:
                length *= 0.25
            parts.append(_strip(rng, np.array([x, base_y, top_z - 0.06]), rng.uniform(-sway, sway), length,
                                slot * rng.uniform(0.6, 1.0) * (1.0 - 0.4 * p.tear), 0.0, p.billow_m, rows, 0.1 + 0.6 * p.tear))
    return group_by_material(parts)
