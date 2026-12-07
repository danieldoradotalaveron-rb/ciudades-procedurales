"""Puddles and stains on the ground: flat irregular blobs (rain water with a raised dirty rim, soot / ash patches,
oil sheen over a wet halo). Height is 1-4 cm, base at z = 0, origin at the centre of the cluster.

Materials: 'water', 'oil', 'ash' (soot and ash), 'concrete_broken' (the rim).
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from src.procgen.mesh import Mesh

from . import _geom_b as g
from .base import group_by_material, seeded_rng

NAME = "stain_puddle"
KINDS = ("water", "soot", "oil")


@dataclass(frozen=True, slots=True)
class Params:
    kind: str = "water"
    radius_m: float = 1.2        # radius of the main blob
    blobs: int = 1               # main blob plus (blobs - 1) satellites
    spread_m: float = 0.0        # satellites sit within this radius of the centre
    irregularity: float = 0.35   # 0 = round, 0.8 = very lobed
    lobes: int = 5
    height_m: float = 0.012      # surface height above the ground (1 to 3 cm)
    rim: bool = True             # raised dirty rim (water and oil only)
    rim_frac: float = 0.12       # rim width as a fraction of the radius

    def __post_init__(self) -> None:
        g.one_of("kind", self.kind, KINDS)
        g.in_range("radius_m", self.radius_m, 0.05, 40.0)
        g.in_int("blobs", self.blobs, 1, 60)
        g.in_range("spread_m", self.spread_m, 0.0, 80.0)
        g.in_range("irregularity", self.irregularity, 0.0, 0.8)
        g.in_int("lobes", self.lobes, 2, 9)
        g.in_range("height_m", self.height_m, 0.005, 0.03)
        g.in_range("rim_frac", self.rim_frac, 0.03, 0.4)
        g.need(isinstance(self.rim, bool), "rim must be a boolean")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Params":
        return g.parse(cls, d)


def _radii(rng: np.random.Generator, n: int, base: float, irr: float, lobes: int) -> np.ndarray:
    t = np.linspace(0.0, 2 * math.pi, n, endpoint=False)
    r = np.ones(n)
    for k in range(2, lobes + 1):
        r += irr * rng.uniform(0.2, 1.0) / k * np.cos(k * t + rng.uniform(0, 2 * math.pi))
    return base * np.clip(r, 0.35, None)


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    rng = seeded_rng(seed, NAME)
    n = 48 if lod == "near" else 14
    p = params
    parts: list[Mesh] = []
    for b in range(p.blobs):
        if b == 0:
            cx = cy = 0.0
            rad = p.radius_m
        else:
            ang, d = rng.uniform(0, 2 * math.pi), p.spread_m * math.sqrt(rng.uniform(0.05, 1.0))
            cx, cy, rad = d * math.cos(ang), d * math.sin(ang), p.radius_m * rng.uniform(0.25, 0.8)
        h = min(0.03, p.height_m * rng.uniform(0.8, 1.0)) + 0.0006 * b   # tiny offsets keep blobs from z-fighting
        r = _radii(rng, n, rad, p.irregularity, p.lobes)
        rimmed = p.rim and p.kind != "soot"
        if rimmed:
            parts.append(g.blob(r, cx, cy, h + 0.012, 0.0, inner=1.0 - p.rim_frac, material="concrete_broken"))
            r = r * (1.0 - p.rim_frac * 0.5)
        if p.kind == "water":
            parts.append(g.blob(r, cx, cy, h, 0.0, material="water"))
        elif p.kind == "soot":
            parts.append(g.blob(r, cx, cy, h, 0.0, material="ash"))
            if lod == "near":   # a darker, smaller core of heavier fallout
                parts.append(g.blob(_radii(rng, n, rad * 0.55, p.irregularity, p.lobes), cx + rad * 0.1, cy, h + 0.004,
                                    0.0, material="ash"))
        else:
            parts.append(g.blob(r, cx, cy, h, 0.0, material="water"))
            off = rad * 0.25
            parts.append(g.blob(_radii(rng, n, rad * 0.7, p.irregularity, p.lobes), cx + rng.uniform(-off, off),
                                cy + rng.uniform(-off, off), h + 0.006, 0.0, material="oil"))
    return group_by_material(parts)
