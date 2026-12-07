"""Fallen facade fragments: wall slabs with window openings, cornice pieces and loose chunks lying where they fell.

``layout``: "single" (one slab), "scattered" (several pieces around a point) or "run" (a long collapsed run, slabs
along the x axis). Slabs are built upright (x width, y thickness, z height) from piers, sill and head blocks so the
window openings are real holes, then laid down at ``lean_deg`` (90 = flat on the ground). Materials: stone (wall),
concrete_broken (cornice stumps and chunks), glass (remaining panes).
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from src.procgen.mesh import Mesh
from . import base
from ._solid_parts import centre_xy, check_lod, finish, lump, params_from_dict, rot_matrix, xform

NAME = "facade_fragment"
LAYOUTS = ("single", "scattered", "run")
_SILL, _WIN_H, _HEAD = 0.9, 1.8, 0.5    # per-floor split of the wall: sill block, window opening, head block (m)


@dataclass(frozen=True)
class Params:
    layout: str = "single"
    pieces: int = 1                 # slabs (ignored by "single")
    width_m: tuple = (5.0, 8.0)     # slab width range
    floors: tuple = (2, 3)          # storeys of each slab (integers)
    bay_m: float = 3.2              # window rhythm: one opening per bay
    thickness_m: float = 0.45
    lean_deg: tuple = (55.0, 85.0)  # 0 = still upright, 90 = flat
    cornice: bool = True            # a cornice course on top of each slab
    glass: float = 0.3              # 0..1 share of openings that keep some glass
    spread_m: float = 8.0           # scatter radius ("scattered") or run gap ("run")
    chunks: int = 8                 # loose masonry chunks around the pieces

    @classmethod
    def from_dict(cls, d: Any) -> "Params":
        return params_from_dict(cls, d, num={
            "pieces": (1, 40), "width_m": (1.0, 30.0), "floors": (1, 8), "bay_m": (1.5, 8.0), "thickness_m": (0.1, 1.5),
            "lean_deg": (0.0, 90.0), "glass": (0.0, 1.0), "spread_m": (0.0, 80.0), "chunks": (0, 80),
        }, choices={"layout": LAYOUTS})


def _slab(rng: np.random.Generator, width: float, floors: int, bay: float, thick: float, cornice: bool, glass: float,
          lod: str) -> list[Mesh]:
    """Upright slab: x in [-w/2, w/2], y thickness, z from 0."""
    fh = _SILL + _WIN_H + _HEAD
    height = fh * floors
    if lod == "far":
        return [base.box((0, 0, height / 2), (width, thick, height), 0.0, "stone")]
    bays = max(1, round(width / bay))
    bw = width / bays
    win_w = bw * 0.45
    out: list[Mesh] = []
    for f in range(floors):
        z0 = f * fh
        out.append(base.box((0, 0, z0 + _SILL / 2), (width, thick, _SILL), 0.0, "stone"))
        out.append(base.box((0, 0, z0 + _SILL + _WIN_H + _HEAD / 2), (width, thick, _HEAD), 0.0, "stone"))
        for i in range(bays + 1):          # piers between the openings (edge piers are half width)
            x = -width / 2 + i * bw
            pw = (bw - win_w) / (2 if i in (0, bays) else 1)
            cx = x + (pw / 2 if i == 0 else -pw / 2 if i == bays else 0.0)
            if rng.uniform() < 0.12 and 0 < i < bays:        # a pier punched out
                continue
            out.append(base.box((cx, 0, z0 + _SILL + _WIN_H / 2), (pw, thick, _WIN_H), 0.0, "stone"))
        for i in range(bays):
            if rng.uniform() < glass:
                x = -width / 2 + (i + 0.5) * bw
                gh = _WIN_H * rng.uniform(0.25, 0.8)
                out.append(base.box((x, 0, z0 + _SILL + gh / 2), (win_w * 0.95, 0.02, gh), 0.0, "glass"))
    if cornice:
        cl = width * rng.uniform(0.7, 1.0)
        out.append(base.box((rng.uniform(-0.1, 0.1) * width, 0.1, height + 0.15), (cl, thick + 0.35, 0.3), 0.0, "concrete_broken"))
        out.append(base.box((0, 0.05, height + 0.4), (cl * 0.95, thick + 0.15, 0.2), 0.0, "concrete_broken"))
    return out


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    check_lod(lod)
    p = params
    rng = base.seeded_rng(seed, NAME)
    n = 1 if p.layout == "single" else p.pieces
    meshes: list[Mesh] = []
    cursor = 0.0
    for i in range(n):
        width = float(rng.uniform(*p.width_m))
        floors = int(rng.integers(int(p.floors[0]), int(p.floors[1]) + 1))
        lean = float(rng.uniform(*p.lean_deg))
        slab = _slab(rng, width, floors, p.bay_m, p.thickness_m, p.cornice, p.glass, lod)
        yaw = float(rng.uniform(0, 360))
        if p.layout == "scattered":
            r, a = p.spread_m * math.sqrt(rng.uniform()), rng.uniform(0, 2 * math.pi)
            pos = (r * math.cos(a), r * math.sin(a), 0.0)
        elif p.layout == "run":
            yaw = float(rng.uniform(-12, 12))
            pos = (cursor + width / 2, float(rng.uniform(-1.0, 1.0)), 0.0)
            cursor += width + float(rng.uniform(0.0, p.spread_m * 0.25))
        else:
            pos, yaw = (0.0, 0.0, 0.0), 0.0
        # the slab topples about its foot edge (x axis) away from the street: rotate about X, then yaw
        meshes += xform(xform(slab, rot_matrix(-lean, 0, 0), (0, 0, 0)), rot_matrix(0, 0, yaw), pos)
    lo = np.min([m.positions[:, :2].min(axis=0) for m in meshes], axis=0) - 0.5
    hi = np.max([m.positions[:, :2].max(axis=0) for m in meshes], axis=0) + 0.5
    for _ in range(p.chunks if lod == "near" else p.chunks // 3):
        s = rng.uniform(0.2, 0.8)
        cx, cy = rng.uniform(lo, hi)
        meshes.append(lump(rng, (cx, cy, s * 0.25), (s, s * 0.7, s * 0.5),
                           str(rng.choice(["concrete_broken", "stone"])), rng.uniform(0, 360)))
    return finish(centre_xy(meshes))
