"""Wrecked vehicles: car, bus or van in one of three states. Real sizes (L x W x H): car 4.5 x 1.8 x 1.5 m,
bus 12 x 2.5 x 3 m, van 5.5 x 2 x 2.2 m (upright). Origin at the centre of the footprint, lowest point z = 0.

``state``: "overturned" (rolled by ``roll_deg``, 180 = on its roof), "burnt_out" (no glass, collapsed tyres, an ash
patch around it) or "crushed" (cabin flattened, pitched, a fallen concrete slab on top). Materials: metal_burnt (body),
glass, ash (tyres/soot), concrete_broken (the slab).
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

from dataclasses import dataclass
from typing import Any

import numpy as np

from src.procgen.mesh import Mesh
from . import base
from ._solid_parts import centre_xy, check_lod, finish, params_from_dict, rot_matrix, side_prism, xform

NAME = "wrecked_vehicle"
KINDS = ("car", "bus", "van")
STATES = ("overturned", "burnt_out", "crushed")

# per kind: length, width, ground clearance, wheel radius, wheel x positions, lower-body profile, cabin profile (x, z)
_SPEC = {
    "car": dict(L=4.5, W=1.8, wr=0.32, wheels=(-1.4, 1.4), clear=0.3,
                body=[(-2.25, .3), (2.25, .3), (2.2, .85), (1.3, .92), (-1.9, .95), (-2.25, .85)],
                cabin=[(-1.5, .92), (1.0, .92), (.45, 1.5), (-1.05, 1.5)], pane=(-1.0, .42, 1.0, .92, 1.46)),
    "bus": dict(L=12.0, W=2.5, wr=0.5, wheels=(-3.6, 3.6), clear=0.5,
                body=[(-6, .5), (6, .5), (6, 2.3), (5.6, 3.0), (-5.9, 3.0), (-6, 2.5)], cabin=None, pane=(-5.2, 5.2, 1.6, 2.6)),
    "van": dict(L=5.5, W=2.0, wr=0.36, wheels=(-1.7, 1.7), clear=0.35,
                body=[(-2.75, .35), (2.75, .35), (2.75, 1.1), (1.6, 1.45), (1.0, 2.2), (-2.7, 2.2), (-2.75, 1.9)], cabin=None,
                pane=(1.0, 1.8, 1.3, 1.9)),
}


@dataclass(frozen=True)
class Params:
    kind: str = "car"
    state: str = "overturned"
    roll_deg: float = 180.0         # overturned only: 90 = on its side, 180 = on its roof
    crush: float = 0.5              # crushed only: 0..1 how much of the roof height is lost
    slab: bool = True               # crushed only: a concrete slab lies on the wreck
    yaw_deg: float = 0.0

    @classmethod
    def from_dict(cls, d: Any) -> "Params":
        return params_from_dict(cls, d, num={"roll_deg": (0.0, 180.0), "crush": (0.0, 0.9), "yaw_deg": (-360.0, 360.0)},
                                choices={"kind": KINDS, "state": STATES})


def _upright(kind: str, state: str, lod: str, rng: np.random.Generator) -> list[Mesh]:
    """Body and glass parts of the upright vehicle centred on x = y = 0."""
    s = _SPEC[kind]
    W = s["W"]
    hw = W / 2 - 0.02
    body = [side_prism(s["body"], -hw + 0.08, hw - 0.08, "metal_burnt")]
    cabin_parts: list[Mesh] = []
    if s["cabin"]:
        cabin_parts.append(side_prism(s["cabin"], -hw + 0.12, hw - 0.12, "metal_burnt"))
    glass: list[Mesh] = []
    pane = s["pane"]
    if lod == "near" and state != "burnt_out":
        if kind == "car":
            x0, z0, x1, z1, ztop = pane
            for side in (-1, 1):
                glass.append(base.box(((x0 + x1) / 2 - 0.1, side * (hw - 0.14), (z1 + ztop) / 2 - 0.02), (x1 - x0 - .3, 0.02, ztop - z1 - .05), 0.0, "glass"))
        else:
            x0, x1, z0, z1 = pane
            n = 8 if kind == "bus" else 2
            step = (x1 - x0) / n
            for side in (-1, 1):
                for i in range(n):
                    if rng.uniform() < 0.25:
                        continue          # missing pane
                    glass.append(base.box((x0 + (i + 0.5) * step, side * (hw - 0.09), (z0 + z1) / 2), (step * 0.85, 0.02, z1 - z0), 0.0, "glass"))
    return body + cabin_parts + glass


def _wheel_set(kind: str, state: str) -> list[Mesh]:
    s = _SPEC[kind]
    hw = s["W"] / 2
    r = s["wr"] * (0.8 if state == "burnt_out" else 1.0)
    out = []
    for x in s["wheels"]:
        for side in (-1, 1):
            cyl = base.cylinder((0, 0, 0), r, 0.22, 10, "ash")             # axis z
            m = xform([cyl], rot_matrix(90, 0, 0))[0]                         # axis -> y
            y = side * (hw - 0.12)
            out += xform([m], np.eye(3), (x, y, s["wr"]))
    return out


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    check_lod(lod)
    p = params
    rng = base.seeded_rng(seed, NAME)
    parts = _upright(p.kind, p.state, lod, rng)
    if lod == "near":
        parts = parts + _wheel_set(p.kind, p.state)
    s = _SPEC[p.kind]
    if p.state == "crushed":
        top = max(z for _, z in s["body"] + (s["cabin"] or []))
        belt = s["clear"] + 0.5 * (top - s["clear"])
        parts = _squash(parts, belt, 1.0 - p.crush)
        parts = xform(parts, rot_matrix(rng.uniform(-6, 6), rng.uniform(-5, 5), 0), (0, 0, 0))
    elif p.state == "overturned":
        j = min(1.0, p.roll_deg / 10.0)     # no jitter for a vehicle that stays on its wheels
        parts = xform(parts, rot_matrix(p.roll_deg + rng.uniform(-4, 4) * j, rng.uniform(-3, 3) * j, 0))
    parts = finish_rot(parts, p.yaw_deg)
    ground = parts
    if p.state == "burnt_out":
        L, W = s["L"], s["W"]
        n = 12 if lod == "near" else 6
        ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
        jit = 1.0 + rng.uniform(-0.1, 0.1, n)
        poly = [(float((L / 2 + 0.5) * j * np.cos(t)), float((W / 2 + 0.6) * j * np.sin(t))) for t, j in zip(ang, jit)]
        ground = ground + [base.prism(poly, 0.0, 0.03, "ash")]
    if p.state == "crushed" and p.slab:
        lo = np.min([m.positions.min(axis=0) for m in ground], axis=0)
        hi = np.max([m.positions.max(axis=0) for m in ground], axis=0)
        size = (s["L"] * 0.55, s["W"] * 1.1, 0.35)
        slab = base.box(((lo[0] + hi[0]) / 2 + rng.uniform(-0.4, 0.4), (lo[1] + hi[1]) / 2, hi[2] + size[2] / 2 - 0.1), size,
                        float(rng.uniform(-15, 15)), "concrete_broken", tilt_deg=(float(rng.uniform(-8, 8)), float(rng.uniform(-8, 8))))
        ground = ground + [slab]
    return finish(centre_xy(ground))


def _squash(parts: list[Mesh], belt: float, factor: float) -> list[Mesh]:
    """Flatten everything above ``belt`` toward it (the cabin collapses, the chassis and wheels stay)."""
    from src.procgen.mesh import make_mesh
    out = []
    for m in parts:
        v = m.positions.astype(np.float64)
        up = v[:, 2] > belt
        v[up, 2] = belt + (v[up, 2] - belt) * factor
        out.append(make_mesh(v, m.faces, m.material))
    return out


def finish_rot(parts: list[Mesh], yaw: float) -> list[Mesh]:
    return xform(parts, rot_matrix(0, 0, yaw))
