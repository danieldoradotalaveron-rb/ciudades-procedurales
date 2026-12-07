"""Dead and burnt trees: a tapering trunk with a broken-branch skeleton (upright), a fallen tree with its root
plate, or a stump with splinters. Metres, Z up, origin at the foot of the trunk, lowest point at z = 0.

Materials: 'wood' (bare wood, broken ends) and 'ash' (the charred part of trunk and branches).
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

NAME = "dead_tree"
FORMS = ("upright", "fallen", "stump")


@dataclass(frozen=True, slots=True)
class Params:
    form: str = "upright"
    height_m: float = 8.0           # trunk length (stump: height of the stump)
    trunk_radius_m: float = 0.3     # radius at the foot, above the root flare
    branch_levels: int = 2          # 0 = bare pole
    branches: int = 6               # primary branches
    charred: float = 0.0            # 0 bare wood ... 1 completely charred (fraction of the height, from the foot)
    broken_top: bool = False        # the crown snapped off at 55-80% of the height
    lean_deg: float = 4.0
    roots: bool = True

    def __post_init__(self) -> None:
        g.one_of("form", self.form, FORMS)
        g.in_range("height_m", self.height_m, 0.2, 30.0)
        g.in_range("trunk_radius_m", self.trunk_radius_m, 0.05, 1.5)
        g.in_int("branch_levels", self.branch_levels, 0, 3)
        g.in_int("branches", self.branches, 0, 16)
        g.in_range("charred", self.charred, 0.0, 1.0)
        g.in_range("lean_deg", self.lean_deg, 0.0, 30.0)
        g.need(isinstance(self.broken_top, bool) and isinstance(self.roots, bool), "broken_top and roots must be booleans")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Params":
        return g.parse(cls, d)


def _mat(z: float, height: float, charred: float) -> str:
    return "ash" if charred > 0 and z <= charred * height + 1e-9 else "wood"


def _branch(parts: list, rng, start: np.ndarray, direction: np.ndarray, length: float, r0: float, level: int,
            levels: int, height: float, charred: float, sides: int, npts: int, near: bool) -> None:
    droop = rng.uniform(0.05, 0.3)
    t = np.linspace(0.0, 1.0, npts)
    pts = start + direction * (length * t)[:, None]
    pts[:, 2] -= droop * length * t ** 2
    pts += np.c_[rng.normal(0, 0.02 * length, npts), rng.normal(0, 0.02 * length, npts), np.zeros(npts)] * (t[:, None] > 0)
    radii = np.linspace(r0, max(r0 * 0.25, 0.008), npts)
    parts.append(g.tube(pts, radii, sides, _mat(start[2], height, charred)))
    if level >= levels or not near:
        return
    for _ in range(int(rng.integers(2, 4))):
        j = int(rng.integers(1, npts - 1))
        az, el = rng.uniform(0, 2 * math.pi), math.radians(rng.uniform(25, 70))
        d = np.array([math.sin(el) * math.cos(az), math.sin(el) * math.sin(az), math.cos(el)])
        d = d * 0.7 + direction * 0.5
        d /= np.linalg.norm(d)
        _branch(parts, rng, pts[j], d, length * rng.uniform(0.3, 0.55), radii[j] * 0.55, level + 1, levels, height,
                charred, sides, max(3, npts - 1), near)


def _upright(p: Params, rng: np.random.Generator, near: bool) -> list[Mesh]:
    parts: list[Mesh] = []
    h = p.height_m
    if p.form == "stump":
        n = 3
    else:
        n = 9 if near else 4
    top = h * rng.uniform(0.55, 0.8) if (p.broken_top and p.form == "upright") else h
    sides = 9 if near else 4
    psi, lean = rng.uniform(0, 2 * math.pi), math.radians(p.lean_deg) * rng.uniform(0.3, 1.0)
    z = np.linspace(0.0, top, n)
    off = np.tan(lean) * z[:, None] * np.array([math.cos(psi), math.sin(psi)])
    wob = np.cumsum(rng.normal(0, 0.012 * h, (n, 2)), axis=0) * (z[:, None] > 0) * (p.form != "stump")
    axis = np.c_[off + wob, z]
    taper = np.linspace(1.0, 0.45 if top == h else 0.7, n)
    radii = p.trunk_radius_m * taper
    if p.roots:
        radii[0] *= 1.45
        if n > 2:
            radii[1] *= 1.12
    # trunk, split in a charred and a bare tube at the charring height
    cut = int(np.searchsorted(z, p.charred * h))
    if p.charred > 0 and 0 < cut < n - 1:
        parts.append(g.tube(axis[:cut + 1], radii[:cut + 1], sides, "ash", caps=True))
        parts.append(g.tube(axis[cut:], radii[cut:], sides, "wood", caps=True))
    else:
        parts.append(g.tube(axis, radii, sides, _mat(0.0, h, p.charred) if p.charred >= 1 else "wood"))
    if p.broken_top or p.form == "stump":   # splintered break
        k = 5 if near else 0
        for _ in range(k):
            a = rng.uniform(0, 2 * math.pi)
            rr = radii[-1] * rng.uniform(0.2, 0.8)
            ln = rng.uniform(0.15, 0.6) * (1.5 if p.form == "upright" else 1.0) * max(radii[-1], 0.1) * 3
            parts.append(box(axis[-1] + [rr * math.cos(a), rr * math.sin(a), ln / 2 - 0.03],
                             (radii[-1] * 0.35, radii[-1] * 0.2, ln), yaw_deg=math.degrees(a), material="wood",
                             tilt_deg=(rng.uniform(-14, 14), rng.uniform(-14, 14))))
    if p.roots and near:
        for _ in range(int(rng.integers(3, 6))):
            a = rng.uniform(0, 2 * math.pi)
            ln = p.trunk_radius_m * rng.uniform(2.0, 3.5)
            pts = np.array([[0, 0, p.trunk_radius_m * 0.6], [ln * 0.5 * math.cos(a), ln * 0.5 * math.sin(a), p.trunk_radius_m * 0.25],
                            [ln * math.cos(a), ln * math.sin(a), p.trunk_radius_m * 0.04]])
            parts.append(g.tube(pts, [p.trunk_radius_m * 0.45, p.trunk_radius_m * 0.28, p.trunk_radius_m * 0.12], 6, "wood"))
    if p.form == "upright" and p.branch_levels > 0 and p.branches > 0:
        nb = p.branches if near else max(2, p.branches // 2)
        levels = p.branch_levels if near else 1
        for i in range(nb):
            f = rng.uniform(0.3, 0.95)
            zi = f * top
            j = min(n - 1, int(np.searchsorted(z, zi)))
            start = axis[j] + np.array([0, 0, 0.0])
            az = 2 * math.pi * (i + rng.uniform(0, 0.6)) / nb
            el = math.radians(rng.uniform(30, 75))
            d = np.array([math.sin(el) * math.cos(az), math.sin(el) * math.sin(az), math.cos(el)])
            length = h * rng.uniform(0.18, 0.4) * (1.1 - 0.6 * f)
            if rng.random() < 0.35:
                length *= 0.45      # snapped short
            _branch(parts, rng, start, d, length, radii[j] * 0.34, 1, levels, h, p.charred, 6 if near else 3,
                    6 if near else 3, near)
    return parts


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    rng = seeded_rng(seed, NAME)
    near = lod == "near"
    parts = _upright(params, rng, near)
    if params.form == "fallen":
        if params.roots:
            parts.append(cylinder((0, 0, -0.1), params.trunk_radius_m * 2.1, 0.3, 10 if near else 5, "wood"))
        rot = g.rotation(ry=rng.choice([-1.0, 1.0]) * rng.uniform(84, 90), rz=rng.uniform(0, 360))
        parts = g.xform(parts, rot)
    return group_by_material(ground_at_zero(parts))
