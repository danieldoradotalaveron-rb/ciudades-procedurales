"""Tower: three construction rules on one generator. ``medieval`` is a round stone shaft with a plinth, battlements and a
conical roof; ``industrial`` is a water tower on braced legs; ``brutalist`` is a stack of offset concrete volumes.

Sockets on every tower: ``top``, two mid-height ``walkway`` sockets facing +/-Y (so a footbridge can join two towers) and
``base``. Deterioration order: roof, battlements / tank, upper shaft, legs, plinth.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "tower"
RULES = ("medieval", "industrial", "brutalist")


@dataclass(frozen=True)
class Params(Kit):
    rule: str = "medieval"
    height_m: float = 32.0
    base_size_m: float = 8.0
    top_size_m: float = 6.0
    roof_height_m: float = 9.0          # medieval cone / industrial tank lid
    battlements: int = 10
    legs: int = 4                       # industrial
    tank_height_m: float = 7.0          # industrial
    volumes: int = 5                    # brutalist stack
    offset_m: float = 1.6               # brutalist lateral offset between volumes

    def __post_init__(self):
        if self.rule not in RULES:
            raise ValueError(f"rule must be one of {RULES}")
        if min(self.height_m, self.base_size_m) <= 0:
            raise ValueError("height and base size must be positive")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    sockets, behs = [], []
    top_z, mid_z = p.height_m, 0.55 * p.height_m
    mat = "stone"
    if p.rule == "medieval":
        r0, r1 = p.base_size_m / 2, p.top_size_m / 2
        P.ragged_shaft(b, led, "stone", "plinth", 0, 0, -0.5, r0 * 1.25, r0 * 1.2, 1.5, 1.0, R("pl"), sectors=12, lod=lod)
        ig = integrity(state, 0.55 + 0.1 * R("sh").uniform())
        top = P.ragged_shaft(b, led, "stone", "shaft", 0, 0, 1.0, r0, r1, p.height_m, ig, R("shaft"), sectors=14, rough=0.7, lod=lod)
        top_z = 1.0 + top
        P.battlements(b, led, "stone", "battlements", 0, 0, p.height_m + 1.0, r1 + 0.3, P.supported(integrity(state, 0.2), ig), R("bat"),
                      p.battlements)
        P.pyramid_cap(b, led, "stone", "roof", 0, 0, p.height_m + 1.0, r1 + 0.9, p.roof_height_m, P.supported(integrity(state, 0.05), ig), R("roof"),
                      sides=10)
        mid_z = 0.55 * top_z
        reach = r0
    elif p.rule == "industrial":
        S = p.base_size_m
        leg_ig = integrity(state, 0.6)
        n = max(3, p.legs)
        for i in range(n):
            a = 2 * math.pi * (i + 0.5) / n
            lx, ly = S / 2 * math.cos(a), S / 2 * math.sin(a)
            rk = R("leg", i)
            if P.survives(integrity(state, 0.5 + 0.2 * rk.uniform()), 0.15):
                b.add("metal_burnt", geom.tube((lx, ly, 0), (lx * 0.75, ly * 0.75, p.height_m), 0.35, 6), "legs")
            else:
                led.lose("metal_burnt", math.pi * 0.35 ** 2 * p.height_m)
        for k in range(1, 4):
            zz = p.height_m * k / 4
            for i in range(n):
                a0, a1 = 2 * math.pi * (i + 0.5) / n, 2 * math.pi * (i + 1.5) / n
                f = 1.0 - 0.25 * k / 4
                if P.survives(leg_ig, R("br", k, i).uniform(0.0, 0.7)):
                    b.add("metal_burnt", geom.tube((S / 2 * f * math.cos(a0), S / 2 * f * math.sin(a0), zz),
                                                   (S / 2 * f * math.cos(a1), S / 2 * f * math.sin(a1), zz), 0.12, 4), "braces")
        tank_ig = integrity(state, 0.3)
        tank = geom.cylinder(0, 0, p.height_m, S * 0.55, p.tank_height_m, 14 if lod == "near" else 8)
        if tank_ig < 0.999:
            tank = geom.translate(geom.tilt(tank, (0, 0, p.height_m), 30, (1 - leg_ig) * 35.0), 0, 0,
                                  -(1 - leg_ig) * p.height_m * 0.5)
        if tank_ig > 0.05:
            b.add("metal_burnt", tank, "tank")
        else:
            led.lose("metal_burnt", math.pi * (S * 0.55) ** 2 * p.tank_height_m)
        P.pyramid_cap(b, led, "metal_burnt", "lid", 0, 0, p.height_m + p.tank_height_m, S * 0.58, p.roof_height_m * 0.4,
                      integrity(state, 0.1), R("lid"), sides=14)
        top_z = p.height_m + p.tank_height_m * (1.0 if tank_ig > 0.05 else 0.0)
        reach = S / 2
    else:  # brutalist stack
        mat = "concrete_broken"
        vh = p.height_m / p.volumes
        support = 1.0
        for k in range(p.volumes):
            rk = R("vol", k)
            w = p.base_size_m - (p.base_size_m - p.top_size_m) * k / max(1, p.volumes - 1)
            off = ((k % 2) * 2 - 1) * p.offset_m * min(k, 1)
            ig = integrity(state, 0.25 + 0.5 * (1 - k / p.volumes) + 0.05 * rk.uniform())
            P.slab(b, led, mat, "volume", off, off * 0.4, k * vh * support, w, w * (0.9 + 0.1 * (k % 2)), vh, ig,
                   rk, cell_m=1.6, lod=lod, rough=0.8)
            support = min(support, ig)           # volumes above a broken one settle down onto it
        top_z = p.height_m
        reach = p.base_size_m / 2
    sockets += [
        Socket("top", "spire", (0, 0, top_z), (0, 0, 1), 2.0, ("cable", "antenna", "drone_perch")),
        Socket("walkway_n", "walkway", (0, reach, mid_z), (0, 1, 0), 2.0, ("walkway", "cable")),
        Socket("walkway_s", "walkway", (0, -reach, mid_z), (0, -1, 0), 2.0, ("walkway", "cable")),
        Socket("base", "entry", (reach, 0, 1.5), (1, 0, 0), 2.0, ("camera",)),
    ]
    if p.rule == "industrial":
        behs.append(Behaviour("sway", "sway", (0, 0, p.height_m + p.tank_height_m), 3, {"amp_deg": 0.15}))
    behs.append(Behaviour("collapse", "yield", (0, 0, p.height_m), 0, {"parts": ["shaft", "roof", "tank", "volume"],
                                                                       "to_state": min(1.0, state + 0.4)}, event="collapse"))
    style = {"medieval": ["medieval", "stone"], "industrial": ["industrial"], "brutalist": ["brutalist"]}[p.rule]
    tags = {"family": "tower", "style": style, "grounded": True, "interior": False, "kind": "architecture", "label": f"{p.rule} tower"}
    r_ = 0.4 * p.height_m + p.base_size_m
    return finish(NAME, seed, state, b, sockets, behs, tags, led, r_, p, lod, R("debris"), extent=(r_, r_))


generate = make_generate(NAME, Params, build)
