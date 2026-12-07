"""Rubble heap: broken chunks on a mound, a dust-fines slab and protruding rebar. Footprint centred, lowest point z = 0.

``kind`` picks the debris mix: "concrete" (slab chunks + rebar), "masonry" (stone and brick lumps, timber beams),
"street" (flat scatter of mixed small debris). Materials: concrete_broken, stone, wood, metal_burnt, ash.
"""

from __future__ import annotations

from .base import accepting_dicts as _accepting_dicts

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from src.procgen.mesh import Mesh
from . import base
from ._solid_parts import centre_xy, check_lod, disc_polygon, finish, lump, params_from_dict, rod

NAME = "rubble_heap"
KINDS = ("concrete", "masonry", "street")
_MIX = {  # material weights per kind
    "concrete": (("concrete_broken", 0.85), ("stone", 0.15)),
    "masonry": (("stone", 0.75), ("concrete_broken", 0.25)),
    "street": (("concrete_broken", 0.4), ("stone", 0.3), ("wood", 0.15), ("metal_burnt", 0.15)),
}


@dataclass(frozen=True)
class Params:
    kind: str = "concrete"
    radius_m: float = 3.0           # radius of the mound itself
    height_m: float = 1.5           # height of the mound crest (chunks may poke a little above)
    chunks: int = 60
    chunk_m: tuple = (0.15, 0.9)    # chunk edge length range
    rebar: int = 8                  # protruding steel bars
    rebar_len_m: tuple = (0.6, 1.8)
    beams: int = 0                  # timber/steel beams sticking out
    dust: float = 0.7               # 0..1: thickness of the fines slab and of the fines mound
    spread: float = 0.2             # 0..1: how far chunks scatter beyond the mound radius

    @classmethod
    def from_dict(cls, d: Any) -> "Params":
        return params_from_dict(cls, d, num={
            "radius_m": (0.3, 40.0), "height_m": (0.05, 20.0), "chunks": (1, 500), "chunk_m": (0.03, 4.0),
            "rebar": (0, 80), "rebar_len_m": (0.1, 6.0), "beams": (0, 40), "dust": (0.0, 1.0), "spread": (0.0, 2.0),
        }, choices={"kind": KINDS})


@_accepting_dicts(Params)
def generate(params: Params, seed: int, lod: str = "near") -> list[Mesh]:
    check_lod(lod)
    p = params
    rng = base.seeded_rng(seed, NAME)          # layout: identical for both LODs, "far" keeps a subset
    R, H = p.radius_m, p.height_m
    mats, w = zip(*_MIX[p.kind])
    w = np.asarray(w) / sum(w)
    scatter_r = R * (1.0 + p.spread)
    meshes: list[Mesh] = []

    def profile(r: float) -> float:
        return H * max(0.0, 1.0 - (r / R) ** 2) ** 0.8 if p.kind != "street" else H * max(0.0, 1.0 - (r / scatter_r) ** 2)

    chunks = []
    for _ in range(p.chunks):
        r = scatter_r * math.sqrt(rng.uniform()) if p.kind == "street" else R * rng.uniform() ** 0.6 * (1 + p.spread * rng.uniform(0, 0.5))
        a = rng.uniform(0, 2 * math.pi)
        s = math.exp(rng.uniform(math.log(p.chunk_m[0]), math.log(p.chunk_m[1])))
        dims = (s, s * rng.uniform(0.5, 1.0), s * rng.uniform(0.35, 0.9))
        z = profile(r) * 0.85 + dims[2] * 0.4
        mat = str(rng.choice(mats, p=w))
        chunks.append((s, (r * math.cos(a), r * math.sin(a), z), dims, mat, rng.uniform(0, 360),
                       (rng.uniform(-35, 35), rng.uniform(-35, 35))))
    if lod == "far":  # only the big ones read from afar
        chunks = sorted(chunks, key=lambda c: -c[0])[: max(1, math.ceil(len(chunks) * 0.35))]
    for s, c, dims, mat, yaw, tilt in chunks:
        meshes.append(lump(rng, c, dims, mat, yaw, tilt))

    for _ in range(p.beams):
        r, a, length = R * rng.uniform(0.1, 0.8), rng.uniform(0, 2 * math.pi), rng.uniform(1.0, 3.0) * max(1.0, R / 3)
        pitch = math.radians(rng.uniform(10, 40))
        yaw = rng.uniform(0, 2 * math.pi)
        p0 = np.array([r * math.cos(a), r * math.sin(a), profile(r) * 0.7])
        p1 = p0 + length * np.array([math.cos(yaw) * math.cos(pitch), math.sin(yaw) * math.cos(pitch), math.sin(pitch)])
        meshes.append(rod(p0, p1, 0.07 + 0.04 * rng.uniform(), "wood", 4))

    for _ in range(p.rebar if lod == "near" else 0):
        r, a = R * rng.uniform(0.05, 0.7), rng.uniform(0, 2 * math.pi)
        start = np.array([r * math.cos(a), r * math.sin(a), profile(r) * 0.8])
        length = rng.uniform(*p.rebar_len_m)
        out_dir = rng.uniform(0, 2 * math.pi)
        pitch = math.radians(rng.uniform(25, 75))
        d1 = np.array([math.cos(out_dir) * math.cos(pitch), math.sin(out_dir) * math.cos(pitch), math.sin(pitch)])
        mid = start + d1 * length * 0.6
        bend = math.radians(rng.uniform(20, 55))
        d2 = np.array([math.cos(out_dir) * math.cos(pitch - bend), math.sin(out_dir) * math.cos(pitch - bend), math.sin(pitch - bend)])
        meshes.append(rod(start, mid, 0.011, "metal_burnt", 5))
        meshes.append(rod(mid, mid + d2 * length * 0.4, 0.011, "metal_burnt", 5))

    if p.dust > 0:
        poly = disc_polygon(rng, scatter_r * 1.05 + 0.3, 12 if lod == "near" else 7)
        meshes.append(base.prism(poly, 0.0, 0.03 + 0.07 * p.dust, "ash"))
        cone = base.cylinder((0, 0, 0), R * 0.95, max(0.03, H * 0.55 * p.dust), 12 if lod == "near" else 7, "ash", radius_top=R * 0.3)
        meshes.append(cone)
    return finish(centre_xy(meshes))
