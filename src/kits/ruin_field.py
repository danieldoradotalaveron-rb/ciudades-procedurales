"""Ruin field: an open field of debris mounds, wall stumps, column remnants, broken arches and toppled monuments.

Coherent with the kit it comes from: with ``source`` = {"kit", "preset", "state", "seed"} the field redistributes exactly
the volume that source lost at that state, in its materials (``KitResult.debris``), over ``area_m``. Without a source, ``volume_m3`` and ``materials`` stand in. ``state`` is
the erosion of the remnants (0 fresh, 1 worn to the ground). Sockets: ``field_centre`` and ``path_in`` (camera). Behaviour:
a slow dust ``emit`` over the biggest mound.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for, spill_debris

NAME = "ruin_field"


@dataclass(frozen=True)
class Params(Kit):
    area_m: tuple = (90.0, 90.0)
    source: dict | None = None
    volume_m3: float = 6000.0
    materials: dict | None = None            # {name: fraction}; default stone / concrete_broken
    mounds: int = 7
    wall_runs: int = 4
    columns: int = 6
    arches: int = 2
    monuments: int = 2
    remnant_height_m: float = 6.0

    def __post_init__(self):
        if min(self.area_m) <= 0 or self.volume_m3 < 0:
            raise ValueError("area and volume must be positive")
        if self.source is not None and "kit" not in self.source:
            raise ValueError("source needs a 'kit'")


def _source(p: Params, seed: int):
    from .base import build as build_kit
    s = p.source
    return build_kit(s["kit"], s.get("preset"), int(s.get("seed", seed)), float(s.get("state", 0.7)), "far")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led, rem = geom.Builder(), DebrisLedger(), DebrisLedger()   # `led` = the volume the field redistributes; `rem` = remnants' own
    R = lambda *s: rng_for(seed, NAME, *s)
    AX, AY = p.area_m
    src = _source(p, seed) if p.source else None
    if src:
        volume = src.debris["volume_m3"]
        mats = src.debris["materials"] or {"stone": 1.0}
        style = src.tags.get("style", [])
    else:
        volume = p.volume_m3
        mats = p.materials or {"stone": 0.6, "concrete_broken": 0.4}
        style = []
    mats = dict(mats)
    main = max(mats, key=mats.get)
    ig = integrity(state, 0.55)
    # remnants, eroded by state
    h0 = p.remnant_height_m
    for i in range(p.wall_runs):
        rk = R("wall", i)
        x, y = rk.uniform(-AX / 2 + 8, AX / 2 - 8), rk.uniform(-AY / 2 + 8, AY / 2 - 8)
        a = rk.uniform(0, math.pi)
        L = rk.uniform(6, 18)
        P.wall(b, rem, main, "wall_stump", x - L / 2 * math.cos(a), y - L / 2 * math.sin(a), x + L / 2 * math.cos(a),
               y + L / 2 * math.sin(a), 0, h0 * rk.uniform(0.5, 1.0), 0.9, 0.15 + 0.55 * ig, rk, cell_m=1.4, lod=lod, rough=0.9)
    for i in range(p.columns):
        rk = R("col", i)
        x, y = rk.uniform(-AX / 2 + 6, AX / 2 - 6), rk.uniform(-AY / 2 + 6, AY / 2 - 6)
        h = h0 * rk.uniform(0.7, 1.3)
        P.ragged_shaft(b, rem, main, "column", x, y, 0, 0.7, 0.55, h, max(0.15, ig * rk.uniform(0.4, 1.0)), rk, sectors=8, lod=lod)
        if rk.uniform() < 0.7:        # a fallen drum beside it
            a = rk.uniform(0, 2 * math.pi)
            b.add(main, geom.tube((x + 2 * math.cos(a), y + 2 * math.sin(a), 0.6), (x + 5 * math.cos(a), y + 5 * math.sin(a), 0.6), 0.6, 8),
                  "fallen_drum")
    for i in range(p.arches):
        rk = R("arch", i)
        x, y = rk.uniform(-AX / 3, AX / 3), rk.uniform(-AY / 3, AY / 3)
        yaw = rk.uniform(0, 360)
        span, rise = rk.uniform(4.5, 7.0), rk.uniform(3.0, 4.5)
        n = 9
        blocks = geom.Builder()
        for k in range(n + 1):
            if P.survives(ig, rk.uniform(0.0, 0.7)) or k in (0, n):
                t = math.pi * k / n
                px, pz = -span / 2 * math.cos(t) * (1.0), rise * math.sin(t) + 0.8
                blocks.add(main, geom.box(px, 0, pz - 0.5, 1.1, 1.2, 1.0, 0.0), "arch")
            else:
                rem.lose(main, 1.3)
        for side in (-1, 1):
            blocks.add(main, geom.box(side * span / 2, 0, 0, 1.2, 1.4, 1.0 + 0.0, 0.0), "arch")
        for m in blocks.meshes():
            tri = geom.translate(geom.yaw_about(m.positions[m.faces].astype(np.float64), yaw), x, y, 0)
            b.add(m.material, tri, "arch")
    for i in range(p.monuments):
        rk = R("mon", i)
        x, y = rk.uniform(-AX / 3, AX / 3), rk.uniform(-AY / 3, AY / 3)
        b.add(main, geom.box(x, y, 0, 2.2, 2.2, 1.6, rk.uniform(0, 90)), "plinth")
        a = rk.uniform(0, 2 * math.pi)
        b.add(main, geom.tube((x + 2.5 * math.cos(a), y + 2.5 * math.sin(a), 0.5), (x + 6 * math.cos(a), y + 6 * math.sin(a), 0.5), 0.45, 8), "fallen_figure")
        b.add(main, geom.cone(x + 6.4 * math.cos(a), y + 6.4 * math.sin(a), 0, 0.5, 0.7, 6), "fallen_head")
    # the volume of the source, spread over the field in mounds with unequal shares
    shares = R("shares").dirichlet(np.ones(p.mounds) * 1.3) if p.mounds else np.array([])
    big = (0.0, 0.0, 0.0)
    for i, sh in enumerate(shares):
        rk = R("mound", i)
        v = float(volume * sh)
        c = (rk.uniform(-AX / 2 + 8, AX / 2 - 8), rk.uniform(-AY / 2 + 8, AY / 2 - 8))
        rad = max(3.0, (v / 4.0) ** 0.5 * 0.9)
        spec = {"volume_m3": v, "radius_m": rad, "centre": list(c), "materials": mats}
        spill_debris(b, rk, spec, fill=0.55, lod=lod, part="mound", max_lumps=70 if lod == "near" else 25)
        for m_, f_ in mats.items():
            led.lose(m_, v * f_)
        if v > big[2]:
            big = (c[0], c[1], v)
    sockets = [Socket("field_centre", "anchor", (0, 0, 0.5), (0, 0, 1), 10.0, ("walkway", "cable")),
               Socket("path_in", "camera_entry", (-AX / 2 + 4, 0, 1.8), (1, 0, 0), 8.0, ("camera",))]
    behs = [Behaviour("dust", "emit", (big[0], big[1], 2.0), 2, {"what": "dust", "rate": 0.25})]
    tags = {"family": "ruin_field", "style": ["ruined"] + list(style), "grounded": True, "interior": False, "kind": "ruins",
            "label": "ruin field", "source": (p.source or {}).get("kit")}
    res = finish(NAME, seed, state, b, sockets, behs, tags, led, 0.5 * max(AX, AY), p, lod, R("debris"), spill=False)
    return res


generate = make_generate(NAME, Params, build)
