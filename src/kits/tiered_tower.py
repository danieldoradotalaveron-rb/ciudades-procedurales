"""Tiered tower: tiers that shrink with height, each with its own roof. Three rules: ``pagoda`` (flared eaves over square tiers, a
finial), ``minaret`` (a round shaft with balconies and a pointed cap) and ``stepped_temple`` (stacked terraces with a shrine on
top). Tiers stack: a tier stands only while the ones below are whole, and the roof of each tier only while its tier is whole;
broken stacks settle onto the ground. Deterioration order: finial, roofs, upper tiers, lower tiers, plinth.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "tiered_tower"
RULES = ("pagoda", "minaret", "stepped_temple")


@dataclass(frozen=True)
class Params(Kit):
    rule: str = "pagoda"
    tiers: int = 5
    base_size_m: float = 14.0
    shrink: float = 0.84               # size of a tier relative to the one below
    tier_h_m: float = 5.5
    roof_flare_m: float = 2.2          # eave overhang (pagoda) or balcony ring width (minaret)
    roof_rise_m: float = 1.6
    finial_m: float = 6.0

    def __post_init__(self):
        if self.rule not in RULES:
            raise ValueError(f"rule must be one of {RULES}")
        if self.tiers < 1 or min(self.base_size_m, self.tier_h_m) <= 0 or not 0.3 <= self.shrink <= 1.0:
            raise ValueError("tiers >= 1, positive sizes, shrink in [0.3, 1]")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    M = "stone" if p.rule != "pagoda" else "wood"
    S = "stone"
    P.slab(b, led, S, "plinth", 0, 0, -0.5, p.base_size_m * 1.5, p.base_size_m * 1.5, 0.5, 1.0, R("plinth"))
    support, z, size = 1.0, 0.0, p.base_size_m
    tops: list[tuple[float, float]] = []
    for k in range(p.tiers):
        rk = R("tier", k)
        ig = integrity(state, 0.3 + 0.45 * (1 - k / max(1, p.tiers)) + 0.05 * rk.uniform())
        zk = z * support                                           # a tier above a broken one settles down
        if p.rule == "minaret":
            r0, r1 = size / 2, size / 2 * p.shrink
            top = P.ragged_shaft(b, led, S, "shaft", 0, 0, zk, r0, r1, p.tier_h_m, ig, rk, sectors=10, lod=lod)
            if ig >= 0.999 and k < p.tiers - 1:
                b.add(S, geom.frustum(0, 0, zk + p.tier_h_m - 0.6, r1 + p.roof_flare_m, r1 + p.roof_flare_m * 0.7, 0.7, 10 if lod == "near" else 6), "balcony")
            tops.append((zk + top, r1))
        else:
            if p.rule == "stepped_temple":
                P.slab(b, led, S, "terrace", 0, 0, zk, size, size, p.tier_h_m, ig, rk, cell_m=max(2.0, size / 6), lod=lod, rough=0.8)
            else:
                P.slab(b, led, M, "tier", 0, 0, zk, size * 0.78, size * 0.78, p.tier_h_m, ig, rk, cell_m=max(1.5, size / 8), lod=lod, rough=0.8)
                rg = integrity(state, 0.08 + 0.1 * rk.uniform())
                if P.survives(P.supported(rg, ig), rk.uniform(0.0, 0.7)):
                    b.add("wood", geom.box(0, 0, zk + p.tier_h_m, size + 2 * p.roof_flare_m, size + 2 * p.roof_flare_m, p.roof_rise_m, 0.0, taper=0.55), "roof")
                else:
                    led.lose("wood", (size + 2 * p.roof_flare_m) ** 2 * p.roof_rise_m * 0.5)
            tops.append((zk + p.tier_h_m * ig + (p.roof_rise_m if ig >= 0.999 else 0), size * 0.4))
        support = min(support, ig)
        z += p.tier_h_m + (p.roof_rise_m if p.rule == "pagoda" else 0.0)
        size *= p.shrink
    top_z, top_r = tops[-1]
    fg = P.supported(integrity(state, 0.04), support)
    if p.rule == "stepped_temple":
        if P.survives(fg, R("shrine").uniform(0.0, 0.7)):
            b.add(S, geom.box(0, 0, top_z, size * 1.6, size * 1.6, p.finial_m * 0.6), "shrine")
            b.add(S, geom.cone(0, 0, top_z + p.finial_m * 0.6, size * 1.0, p.finial_m * 0.5, 4), "shrine")
        else:
            led.lose(S, size * size * p.finial_m)
    else:
        P.pyramid_cap(b, led, "metal_burnt" if p.rule == "pagoda" else S, "finial", 0, 0, top_z, max(0.5, top_r * (0.3 if p.rule == "pagoda" else 1.1)),
                      p.finial_m, fg, R("finial"), u=0.2, sides=8)
    reach = p.base_size_m * 0.4
    sockets = [Socket("top", "spire", (0, 0, top_z + (p.finial_m if fg > 0.5 else 0)), (0, 0, 1), 1.5, ("cable", "antenna", "drone_perch")),
               Socket("walkway_n", "walkway", (0, reach, 0.5 * top_z), (0, 1, 0), 2.0, ("walkway", "cable")),
               Socket("walkway_s", "walkway", (0, -reach, 0.5 * top_z), (0, -1, 0), 2.0, ("walkway", "cable")),
               Socket("base", "entry", (reach * 1.1, 0, 1.5), (1, 0, 0), 2.0, ("camera",))]
    behs = [Behaviour("collapse", "yield", (0, 0, top_z), 0, {"parts": ["tier", "roof", "finial", "shaft", "terrace"], "to_state": min(1.0, state + 0.4)}, event="collapse")]
    if p.rule == "pagoda":
        behs.append(Behaviour("bells", "sway", (0, 0, top_z), 5, {"amp_deg": 0.1}))
    style = {"pagoda": ["pagoda", "wood", "tiered"], "minaret": ["minaret", "stone", "tiered"], "stepped_temple": ["stepped", "stone", "temple"]}[p.rule]
    tags = {"family": "tiered_tower", "style": style, "grounded": True, "interior": False, "kind": "architecture", "label": f"{p.rule} tower"}
    r_ = 0.5 * top_z + p.base_size_m
    return finish(NAME, seed, state, b, sockets, behs, tags, led, r_, p, lod, R("debris"), extent=(r_, r_))


generate = make_generate(NAME, Params, build)
