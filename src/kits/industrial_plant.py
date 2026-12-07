"""Industrial plant: chimneys, storage tanks, pipe racks linking tanks to sheds, sawtooth sheds and tower cranes.

Layout is a seeded jittered grid inside ``area_m`` (X by Y): chimneys along the back (+Y), tanks in two rows, sheds on one
side, racks run between tank rows and sheds at pipe height, cranes at the edge. All metal is the engine's only metal
("metal_burnt"), i.e. rusted. Sockets: ``chimney_top_i`` (smoke), ``tank_top_i``, ``pipe_end_i`` (where a pipe or
catwalk continues), ``crane_base_i``. Declared behaviours: chimney smoke (``emit``), crane jib (``rotate``), a beacon
(``blink``). Deterioration order: cranes, pipes, tank roofs, chimneys, sheds, tanks, foundations.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "industrial_plant"


@dataclass(frozen=True)
class Params(Kit):
    area_m: tuple = (90.0, 60.0)
    chimneys: int = 3
    chimney_h_m: float = 55.0
    chimney_r_m: float = 3.0
    tanks: int = 6
    tank_r_m: float = 6.0
    tank_h_m: float = 11.0
    racks: int = 3
    rack_h_m: float = 7.0
    sheds: int = 2
    shed_size_m: tuple = (28.0, 14.0, 8.0)
    cranes: int = 1
    crane_h_m: float = 34.0
    crane_jib_m: float = 28.0
    beacons: bool = True

    def __post_init__(self):
        if min(self.area_m) <= 0 or min(self.chimneys, self.tanks, self.racks, self.sheds, self.cranes) < 0:
            raise ValueError("area must be positive and counts non-negative")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    M, C = "metal_burnt", "concrete_broken"
    AX, AY = p.area_m
    sockets, behs = [], []
    P.slab(b, led, C, "foundation", 0, 0, -0.5, AX, AY, 0.5, 1.0, R("fnd"))
    # chimneys along the back
    for i in range(p.chimneys):
        rk = R("chim", i)
        cx = -AX / 2 + AX * (i + 0.5) / p.chimneys + rk.uniform(-2, 2)
        cy = AY / 2 - 6
        h = p.chimney_h_m * rk.uniform(0.85, 1.1)
        ig = integrity(state, 0.4 + 0.15 * rk.uniform())
        tz, tr = P.chimney(b, led, C, "chimney", cx, cy, 0, p.chimney_r_m, p.chimney_r_m * 0.62, h, ig, rk, lod=lod)
        sockets.append(Socket(f"chimney_top_{i}", "smoke", (cx, cy, tz), (0, 0, 1), tr * 2, ("emit", "cable", "antenna")))
        if ig > 0.5:
            behs.append(Behaviour(f"smoke_{i}", "emit", (cx, cy, tz), 3, {"what": "smoke", "rate": 0.6}))
            if p.beacons and i == 0 and ig >= 0.999:
                behs.append(Behaviour("beacon", "blink", (cx, cy, tz + 0.6), 15, {"colour": [1.0, 0.1, 0.05]}))
    # tanks in two rows
    rows = 2
    per = int(math.ceil(p.tanks / rows)) if p.tanks else 0
    tank_pos = []
    for i in range(p.tanks):
        rk = R("tank", i)
        row, col = i // per, i % per
        tx = -AX / 2 + 10 + (AX - 20) * (col + 0.5) / max(1, per) + rk.uniform(-1.5, 1.5)
        ty = -AY * 0.05 - row * (2 * p.tank_r_m + 5) + rk.uniform(-1, 1)
        ig = integrity(state, 0.62 + 0.1 * rk.uniform())
        top = P.tank(b, led, M, "tank", tx, ty, 0, p.tank_r_m * rk.uniform(0.8, 1.1), p.tank_h_m * rk.uniform(0.8, 1.2), ig, rk, lod=lod)
        tank_pos.append((tx, ty, p.tank_r_m, top))
        sockets.append(Socket(f"tank_top_{i}", "roof", (tx, ty, top + 0.3), (0, 0, 1), p.tank_r_m, ("walkway", "cable", "pipe")))
    # sheds (long boxes with a sawtooth roof)
    sx, sy, sz = p.shed_size_m
    shed_pos = []
    for i in range(p.sheds):
        rk = R("shed", i)
        cx = AX / 2 - sx / 2 - 3 - i * 0.0
        cy = -AY / 2 + sy / 2 + 4 + i * (sy + 4)
        ig = integrity(state, 0.5 + 0.1 * rk.uniform())
        for wx0, wy0, wx1, wy1 in [(cx - sx / 2, cy - sy / 2, cx + sx / 2, cy - sy / 2), (cx - sx / 2, cy + sy / 2, cx + sx / 2, cy + sy / 2),
                                   (cx - sx / 2, cy - sy / 2, cx - sx / 2, cy + sy / 2), (cx + sx / 2, cy - sy / 2, cx + sx / 2, cy + sy / 2)]:
            P.wall(b, led, C, "shed_wall", wx0, wy0, wx1, wy1, 0, sz, 0.5, ig, rk, lod=lod)
        teeth = max(2, int(sx // 7))
        for t in range(teeth):
            if P.survives(integrity(state, 0.18), R("saw", i, t).uniform(0.0, 0.85)):
                b.add(M, geom.gable(cx - sx / 2 + (t + 0.5) * sx / teeth, cy, sz, sx / teeth, sy, 2.2, 90.0), "shed_roof")
            else:
                led.lose(M, sx / teeth * sy * 0.5)
        shed_pos.append((cx, cy))
    # pipe racks: tank -> shed (or between tanks), as polylines at rack height
    for i in range(p.racks):
        rk = R("rack", i)
        if not tank_pos:
            break
        t0 = tank_pos[i % len(tank_pos)]
        end = shed_pos[i % len(shed_pos)] if shed_pos else (t0[0] + 25, t0[1] - 20)
        h = p.rack_h_m + rk.uniform(-1, 1)
        mid = (end[0] - 8, t0[1])
        pts = [(t0[0], t0[1], t0[3]), (t0[0], t0[1], h), (mid[0], mid[1], h), (mid[0], end[1], h), (end[0] - (sx / 2 if shed_pos else 0), end[1], h)]
        ig = integrity(state, 0.18 + 0.1 * rk.uniform())
        for r_pipe in (0.35, 0.22):
            off = 0.0 if r_pipe > 0.3 else 1.0
            P.pipe_run(b, led, M, "pipes", [(x, y + off, z) for x, y, z in pts], r_pipe, ig, R("pipe", i, r_pipe), lod=lod)
        sockets.append(Socket(f"pipe_end_{i}", "pipe", (pts[-1][0], pts[-1][1], h), (1, 0, 0), 0.7, ("pipe", "cable", "walkway")))
    # cranes at the edge
    for i in range(p.cranes):
        rk = R("crane", i)
        cx, cy = -AX / 2 + 8 + i * 30, -AY / 2 + 6
        ig = integrity(state, 0.1 + 0.1 * rk.uniform())
        info = P.crane(b, led, M, f"crane{i}", cx, cy, 0, p.crane_h_m, p.crane_jib_m, p.crane_jib_m * 0.3, ig, rk, lod=lod)
        sockets.append(Socket(f"crane_base_{i}", "crane_base", (cx, cy, 0.5), (0, 0, 1), 3.0, ("cable", "walkway")))
        if info["ok"] and ig > 0.5:
            behs.append(Behaviour(f"crane_{i}", "rotate", info["pivot"], 1, {"axis": [0, 0, 1], "part": f"crane{i}_jib"}))
    behs.append(Behaviour("collapse", "yield", (0, 0, p.chimney_h_m * 0.5), 0, {"parts": ["chimney", "crane", "pipes"],
                                                                                   "to_state": min(1.0, state + 0.35)}, event="collapse"))
    tags = {"family": "industrial_plant", "style": ["industrial", "rusted"], "grounded": True, "interior": False, "kind": "industrial",
            "label": "industrial plant"}
    return finish(NAME, seed, state, b, sockets, behs, tags, led, 0.5 * max(AX, AY) + 6, p, lod, R("debris"),
                  extent=(AX / 2 + 4, AY / 2 + 4))


generate = make_generate(NAME, Params, build)
