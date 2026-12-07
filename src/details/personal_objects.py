"""Abandoned personal objects: suitcases, mattresses, shopping carts, prams and cloth bundles, laid out as a queue,
a camp or a scatter. Metres, Z up, origin at the layout centre, everything resting on z = 0.

Output ``mesh`` (default): list of Mesh by material ('cloth', 'metal_burnt', 'wood'). Output ``instances``: list of
``Instance`` (one per object, ``variant = kind_index * 16 + 8 * toppled + shape`` with ``kind_index`` the position of
the kind in ``KINDS``, ``shape`` 0-7 a variant seed; ``material`` is the main material of the kind).
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from src.procgen.mesh import Mesh

from . import _geom_b as g
from .base import Instance, box, cylinder, group_by_material, seeded_rng

NAME = "personal_objects"
KINDS = ("suitcase", "mattress", "cart", "pram", "bundle")
LAYOUTS = ("queue", "camp", "scatter")
MAIN_MATERIAL = {"suitcase": "cloth", "mattress": "cloth", "cart": "metal_burnt", "pram": "cloth", "bundle": "cloth"}


@dataclass(frozen=True, slots=True)
class Params:
    layout: str = "scatter"
    kinds: tuple = ("suitcase",)
    count: int = 8
    spread_m: float = 8.0        # queue: length; camp and scatter: radius
    min_dist_m: float = 1.0      # centre-to-centre separation for camp and scatter
    topple_prob: float = 0.2     # chance an object lies on its side
    output: str = "mesh"

    def __post_init__(self) -> None:
        g.one_of("layout", self.layout, LAYOUTS)
        g.one_of("output", self.output, ("mesh", "instances"))
        g.need(isinstance(self.kinds, tuple) and len(self.kinds) >= 1 and all(k in KINDS for k in self.kinds),
               f"kinds must be a non-empty list drawn from {list(KINDS)}, got {self.kinds!r}")
        g.in_int("count", self.count, 1, 120)
        g.in_range("spread_m", self.spread_m, 0.5, 80.0)
        g.in_range("min_dist_m", self.min_dist_m, 0.2, 4.0)
        g.in_range("topple_prob", self.topple_prob, 0.0, 1.0)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Params":
        return g.parse(cls, d)


# ---------------------------------------------------------------------------------------- single objects (local frame)
def _suitcase(rng: np.random.Generator, near: bool) -> list[Mesh]:
    w, d, h = rng.uniform(0.45, 0.8), rng.uniform(0.2, 0.32), rng.uniform(0.32, 0.6)
    out = [box((0, 0, h / 2), (w, d, h), material="cloth")]
    if near:
        out.append(box((0, 0, h + 0.02), (w * 0.3, 0.03, 0.04), material="metal_burnt"))
        for sx in (-1, 1):
            out.append(box((sx * (w / 2 - 0.03), 0, 0.03), (0.06, d + 0.01, 0.06), material="metal_burnt"))
            out.append(box((sx * w * 0.28, 0, h - 0.0), (0.05, d + 0.005, 0.02), material="metal_burnt"))
    return out


def _mattress(rng: np.random.Generator, near: bool) -> list[Mesh]:
    length, width, t = rng.uniform(1.8, 2.05), rng.uniform(0.8, 1.5), rng.uniform(0.14, 0.24)
    if not near:
        return [box((0, 0, t / 2), (width, length, t), material="cloth")]
    sag = rng.uniform(-6, 6)
    return [box((0, -length / 4, t / 2), (width, length / 2, t), material="cloth", tilt_deg=(sag, 0)),
            box((0, length / 4, t / 2), (width, length / 2, t * 0.95), material="cloth", tilt_deg=(-sag, 0)),
            box((0, 0, t + 0.004), (width * 1.01, 0.02, 0.01), material="cloth")]


def _cart(rng: np.random.Generator, near: bool) -> list[Mesh]:
    w, l, h = rng.uniform(0.5, 0.6), rng.uniform(0.85, 1.05), rng.uniform(0.4, 0.5)
    z0 = 0.16
    if not near:
        return [box((0, 0, z0 + h / 2), (w, l, h), material="metal_burnt")]
    out = [box((0, 0, z0), (w, l, 0.02), material="metal_burnt"),
           box((-w / 2, 0, z0 + h / 2), (0.015, l, h), material="metal_burnt"),
           box((w / 2, 0, z0 + h / 2), (0.015, l, h), material="metal_burnt"),
           box((0, l / 2, z0 + h / 2), (w, 0.015, h), material="metal_burnt"),
           box((0, -l / 2, z0 + h / 2 - 0.05), (w, 0.015, h * 0.8), material="metal_burnt"),
           cylinder((-w / 2 - 0.04, -l / 2 - 0.05, z0 + h + 0.12), 0.015, w + 0.08, 6, "metal_burnt", axis="x"),
           box((-w / 2, -l / 2 - 0.02, z0 + h / 2 + 0.06), (0.03, 0.03, h + 0.12), material="metal_burnt"),
           box((w / 2, -l / 2 - 0.02, z0 + h / 2 + 0.06), (0.03, 0.03, h + 0.12), material="metal_burnt")]
    for sx in (-1, 1):
        for sy in (-1, 1):
            out.append(cylinder((sx * (w / 2 - 0.03) - 0.015, sy * (l / 2 - 0.08), 0.07), 0.07, 0.03, 8,
                                "metal_burnt", axis="x"))
    return out


def _pram(rng: np.random.Generator, near: bool) -> list[Mesh]:
    w, l = rng.uniform(0.5, 0.6), rng.uniform(0.85, 1.0)
    body = [box((0, 0.05, 0.5), (w, l * 0.7, 0.22), material="cloth")]
    if not near:
        return body + [box((0, 0, 0.15), (w, l, 0.3), material="metal_burnt")]
    out = body + [box((0, 0.22, 0.68), (w * 0.95, l * 0.3, 0.05), material="cloth", tilt_deg=(-25, 0)),
                  box((0, -l / 2 - 0.05, 0.9), (w, 0.03, 0.03), material="metal_burnt"),
                  box((-w / 2, -l / 2 + 0.05, 0.62), (0.025, 0.2, 0.025), material="metal_burnt", tilt_deg=(-35, 0)),
                  box((w / 2, -l / 2 + 0.05, 0.62), (0.025, 0.2, 0.025), material="metal_burnt", tilt_deg=(-35, 0)),
                  box((0, 0, 0.36), (w * 0.8, l * 0.8, 0.03), material="metal_burnt")]
    for sx in (-1, 1):
        for sy, r in ((-1, 0.14), (1, 0.12)):
            out.append(cylinder((sx * (w / 2) - 0.015, sy * (l / 2 - 0.12), r), r, 0.03, 10, "metal_burnt", axis="x"))
    return out


def _bundle(rng: np.random.Generator, near: bool) -> list[Mesh]:
    n = 2 if not near else int(rng.integers(3, 6))
    out = []
    for i in range(n):
        s = rng.uniform(0.3, 0.55)
        out.append(box((rng.uniform(-0.2, 0.2), rng.uniform(-0.2, 0.2), s * 0.4 + 0.18 * i * (i > 0)),
                       (s * rng.uniform(0.9, 1.4), s * rng.uniform(0.8, 1.2), s * 0.7), yaw_deg=rng.uniform(0, 180),
                       material="cloth", tilt_deg=(rng.uniform(-10, 10), rng.uniform(-10, 10))))
    return out


BUILDERS = {"suitcase": _suitcase, "mattress": _mattress, "cart": _cart, "pram": _pram, "bundle": _bundle}


# ---------------------------------------------------------------------------------------- layouts
def _positions(p: Params, rng: np.random.Generator) -> list[tuple[float, float, float]]:
    """(x, y, heading_deg) per object."""
    pts: list[tuple[float, float, float]] = []
    if p.layout == "queue":
        n = p.count
        step = p.spread_m / max(1, n - 1)
        phase, amp = rng.uniform(0, 2 * math.pi), min(1.2, p.spread_m * 0.06)
        for i in range(n):
            x = -p.spread_m / 2 + i * step if n > 1 else 0.0
            y = amp * math.sin(phase + x * 0.35) + rng.normal(0, 0.12)
            slope = math.degrees(math.atan2(amp * 0.35 * math.cos(phase + x * 0.35), 1.0))
            pts.append((x + rng.normal(0, step * 0.06), y, 90.0 + slope + rng.normal(0, 8)))
        return pts
    for _ in range(p.count):
        for _try in range(60):
            a, r = rng.uniform(0, 2 * math.pi), p.spread_m * math.sqrt(rng.uniform(0, 1))
            x, y = r * math.cos(a), r * math.sin(a) * (0.8 if p.layout == "camp" else 1.0)
            if all((x - q[0]) ** 2 + (y - q[1]) ** 2 >= p.min_dist_m ** 2 for q in pts):
                break
        pts.append((x, y, rng.uniform(0, 360)))
    return pts


def _topple_rot(kind: str, heading: float, rng: np.random.Generator) -> np.ndarray:
    side = rng.choice([-90.0, 90.0])
    if kind == "mattress":
        return g.rotation(rx=side * 0.9, rz=heading)       # stood on its long edge
    if kind == "bundle":
        return g.rotation(rz=heading)
    return g.rotation(ry=side, rz=heading)                  # fallen on its side


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh] | list[Instance]:
    rng = seeded_rng(seed, NAME)
    near = lod == "near"
    pts = _positions(params, rng)
    kinds = [params.kinds[int(rng.integers(len(params.kinds)))] for _ in pts]
    topples = [bool(rng.random() < params.topple_prob) for _ in pts]
    if params.output == "instances":
        keep = len(pts) if near else max(1, math.ceil(len(pts) * 0.6))
        out = []
        for i in range(keep):
            x, y, hd = pts[i]
            out.append(Instance(float(x), float(y), 0.0, float(hd % 360.0), float(rng.uniform(0.92, 1.08)),
                                KINDS.index(kinds[i]) * 16 + 8 * int(topples[i]) + int(rng.integers(8)),
                                MAIN_MATERIAL[kinds[i]]))
        return out
    meshes: list[Mesh] = []
    for (x, y, hd), kind, top in zip(pts, kinds, topples):
        obj = BUILDERS[kind](rng, near)
        rot = _topple_rot(kind, hd, rng) if top else g.rotation(rz=hd)
        meshes += g.settle(obj, rot, x, y)
    return group_by_material(meshes)
