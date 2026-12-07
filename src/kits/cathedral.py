"""Cathedral: nave, aisles, transept, west towers, rose window, apse and buttresses, in three structural styles.

``gothic`` has steep gable roofs, spires and tall buttresses; ``romanesque`` is low, thick and round-capped;
``brutalist`` is bare concrete with flat slab roofs, fins instead of buttresses and stub towers. The nave runs along X
(west door at -X, apse at +X). The nave is hollow and open to the sky once the roof goes, so the interior is readable
and a camera can enter by the ``interior_entry`` socket. Deterioration order: glass, roofs, spires, towers, aisles,
transept, nave walls, buttresses, floor.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "cathedral"
STYLES = ("gothic", "romanesque", "brutalist")


@dataclass(frozen=True)
class Params(Kit):
    style: str = "gothic"
    nave_length_m: float = 60.0
    nave_width_m: float = 14.0
    wall_height_m: float = 22.0
    wall_thick_m: float = 1.6
    roof_rise_m: float = 9.0
    aisle_width_m: float = 6.0          # 0 = no aisles
    aisle_height_m: float = 11.0
    transept_span_m: float = 36.0       # 0 = no transept
    transept_depth_m: float = 9.0
    towers: int = 2                     # 0, 1 or 2 at the west front
    tower_size_m: float = 9.0
    tower_height_m: float = 46.0
    spire_height_m: float = 24.0        # 0 = flat or stub top
    buttresses: int = 6                 # per side
    buttress_depth_m: float = 5.0
    rose_window: bool = True
    apse: bool = True

    def __post_init__(self):
        if self.style not in STYLES:
            raise ValueError(f"style must be one of {STYLES}")
        if not 0 <= self.towers <= 2:
            raise ValueError("towers must be 0, 1 or 2")
        if min(self.nave_length_m, self.nave_width_m, self.wall_height_m) <= 0:
            raise ValueError("nave dimensions must be positive")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    mat = "concrete_broken" if p.style == "brutalist" else "stone"
    L, W, H, T = p.nave_length_m, p.nave_width_m, p.wall_height_m, p.wall_thick_m
    sockets, behs = [], []
    bays = max(2, p.buttresses)
    bay = L / bays
    # floor (last to go)
    P.slab(b, led, "stone", "floor", 0, 0, -0.4, L + 2 * p.buttress_depth_m * 0.3, W + 2 * (p.aisle_width_m or 0) + 2, 0.4,
           1.0, R("floor"))
    # nave long walls, one segment per bay so each fails on its own
    for side in (-1, 1):
        y = side * (W / 2 + T / 2)
        for k in range(bays):
            x0, x1 = -L / 2 + k * bay, -L / 2 + (k + 1) * bay
            rk = R("wall", side, k)
            ig = integrity(state, 0.72 + 0.12 * rk.uniform())
            P.wall(b, led, mat, "nave_wall", x0, y, x1, y, 0, H, T, ig, rk, lod=lod)
    # buttresses / fins
    for side in (-1, 1):
        for k in range(bays + 1):
            x = -L / 2 + k * bay
            rk = R("butt", side, k)
            ig = integrity(state, 0.58 + 0.1 * rk.uniform())
            if p.style == "brutalist":
                P.slab(b, led, mat, "fin", x, side * (W / 2 + T + 0.6), 0, 1.0, 1.2, H * 1.05, ig, rk, cell_m=1.0, lod=lod)
            else:
                P.buttress(b, led, mat, "buttress", x, side * (W / 2 + T), 0, 90.0 * side, p.buttress_depth_m, 1.4,
                           H * (0.95 if p.style == "gothic" else 0.6), ig, rk)
    # aisles (low roofed boxes on both sides, inside the buttress line)
    if p.aisle_width_m > 0:
        for side in (-1, 1):
            ya = side * (W / 2 + T + p.aisle_width_m / 2)
            rk = R("aisle", side)
            ig = integrity(state, 0.5)
            P.wall(b, led, mat, "aisle_wall", -L / 2 + 4, side * (W / 2 + T + p.aisle_width_m), L / 2 - 6,
                   side * (W / 2 + T + p.aisle_width_m), 0, p.aisle_height_m, T * 0.8, ig, rk, lod=lod)
            for k in range(bays):
                if P.survives(integrity(state, 0.12), R("aroof", side, k).uniform(0.0, 0.8)):
                    xk = -L / 2 + 4 + (k + 0.5) * (L - 10) / bays
                    b.add(mat, geom.box(xk, ya, p.aisle_height_m, (L - 10) / bays, p.aisle_width_m + 0.4, 0.6), "aisle_roof")
                else:
                    led.lose(mat, (L - 10) / bays * p.aisle_width_m * 0.6)
    # nave roof, bay by bay
    for k in range(bays):
        rk = R("roof", k)
        u = rk.uniform(0.0, 0.85)
        xk = -L / 2 + (k + 0.5) * bay
        vol = bay * (W + T * 2) * (p.roof_rise_m * 0.5 if p.style != "brutalist" else 1.2)
        if P.survives(integrity(state, 0.08), u):
            if p.style == "brutalist":
                b.add(mat, geom.box(xk, 0, H, bay, W + 2 * T, 1.2), "roof")
            else:
                rise = p.roof_rise_m * (1.0 if p.style == "gothic" else 0.55)
                b.add(mat, geom.gable(xk, 0, H, W + 2 * T, bay, rise, 90.0), "roof")
        else:
            led.lose(mat, vol * 0.35)
    # west front: wall closing the nave, rose window, apse
    xw, xe = -L / 2 - T / 2, L / 2 + T / 2
    P.wall(b, led, mat, "front_wall", xw, -W / 2, xw, W / 2, 0, H * 1.05, T, integrity(state, 0.7), R("front"), lod=lod)
    if p.rose_window:
        gi = integrity(state, 0.02)
        if P.survives(gi, 0.5):
            rr = min(W * 0.28, 4.5)
            b.add("glass", geom.frustum(xw - T / 2 - 0.05, 0, H * 0.62, rr, rr, 0.12, 14 if lod == "near" else 8), "rose_window")
            b.add(mat, geom.frustum(xw - T / 2 - 0.08, 0, H * 0.62 - 0.05, rr + 0.5, rr + 0.5, 0.1, 14), "rose_frame")
        else:
            led.lose("glass", 0.2)
    if p.apse:
        n = 5
        for k in range(n):
            a0, a1 = -math.pi / 2 + k * math.pi / n, -math.pi / 2 + (k + 1) * math.pi / n
            ra = W / 2 + T / 2
            P.wall(b, led, mat, "apse_wall", L / 2 + ra * math.cos(a0) * 0.6, ra * math.sin(a0),
                   L / 2 + ra * math.cos(a1) * 0.6, ra * math.sin(a1), 0, H * 0.8, T, integrity(state, 0.66 + 0.04 * k % 0.1),
                   R("apse", k), lod=lod)
        xe += ra * 0.6
    # transept
    if p.transept_span_m > 0:
        xt = L * 0.08
        for side in (-1, 1):
            yc = side * (W / 2 + T + p.transept_depth_m / 2)
            ig = integrity(state, 0.55)
            P.wall(b, led, mat, "transept_wall", xt - W * 0.45, side * (W / 2 + p.transept_depth_m + T),
                   xt + W * 0.45, side * (W / 2 + p.transept_depth_m + T), 0, H * 0.95, T, ig, R("transept", side), lod=lod)
            if P.survives(integrity(state, 0.1), R("troof", side).uniform(0.0, 0.8)):
                if p.style == "brutalist":
                    b.add(mat, geom.box(xt, yc, H * 0.95, W * 0.9, p.transept_depth_m + T, 1.0), "roof")
                else:
                    b.add(mat, geom.gable(xt, yc, H * 0.95, W * 0.9, p.transept_depth_m + T, p.roof_rise_m * 0.7, 0.0), "roof")
            else:
                led.lose(mat, W * p.transept_depth_m * 2.0)
    # towers
    tz = []
    for i in range(p.towers):
        ty = (-1 if i == 0 else 1) * (W / 2 - p.tower_size_m / 2 + (p.tower_size_m / 2 if p.towers == 2 else 0)) \
            if p.towers == 2 else 0.0
        tx = xw - p.tower_size_m / 2
        rk = R("tower", i)
        ig = integrity(state, 0.45 + 0.08 * rk.uniform())
        P.slab(b, led, mat, "tower", tx, ty, 0, p.tower_size_m, p.tower_size_m, p.tower_height_m, ig, rk, cell_m=1.5, lod=lod,
               rough=0.8)
        if p.spire_height_m > 0 and p.style != "brutalist":
            sh = p.spire_height_m * (1.0 if p.style == "gothic" else 0.35)
            P.pyramid_cap(b, led, mat, "spire", tx, ty, p.tower_height_m, p.tower_size_m * 0.68, sh, P.supported(integrity(state, 0.04), ig),
                          R("spire", i), sides=4)
        elif p.style == "brutalist" and p.spire_height_m > 0:
            if P.survives(P.supported(integrity(state, 0.05), ig), R("stub", i).uniform(0.0, 0.8)):
                b.add(mat, geom.box(tx, ty, p.tower_height_m, p.tower_size_m * 0.5, p.tower_size_m * 0.5, p.spire_height_m * 0.5),
                      "stub")
        tz.append((tx, ty))
        cap_h = (p.spire_height_m * (1.0 if p.style == "gothic" else 0.35) if p.style != "brutalist" else p.spire_height_m * 0.5)
        top = p.tower_height_m * ig
        sockets.append(Socket(f"tower_top_{i}", "spire", (tx, ty, max(top, 4.0) + (cap_h if ig > 0.95 else 0)),
                              (0, 0, 1), 2.0, ("cable", "antenna", "drone_perch")))
        sockets.append(Socket(f"walkway_{i}", "walkway", (tx, ty + (1 if ty <= 0 else -1) * p.tower_size_m / 2,
                                                          max(0.6 * p.tower_height_m * ig, 3.0)),
                              (0, 1 if ty <= 0 else -1, 0), 2.0, ("walkway", "cable")))
    sockets += [
        Socket("west_door", "entry", (xw - (p.tower_size_m if p.towers else 0) * 0.0 - T, 0, 2.2), (-1, 0, 0), 4.0, ("camera", "walkway")),
        Socket("interior_entry", "camera_entry", (-L / 2 + 6, 0, 1.8), (1, 0, 0), W, ("camera",)),
        Socket("apse", "anchor", (xe, 0, 3.0), (1, 0, 0), 6.0, ("walkway", "cable")),
        Socket("roof_ridge", "roof", (0, 0, H + p.roof_rise_m * 0.8 * integrity(state, 0.08)), (0, 0, 1), 3.0, ("antenna", "drone_perch")),
    ]
    behs.append(Behaviour("collapse", "yield", (0, 0, H), 0,
                          {"parts": ["roof", "spire", "tower"], "to_state": min(1.0, state + 0.35)}, event="collapse"))
    tags = {"family": "cathedral", "style": [p.style], "grounded": True, "interior": True, "kind": "architecture",
            "label": f"{p.style} cathedral"}
    rad = 0.5 * math.sqrt(L * (W + 2 * (p.aisle_width_m + 6))) + 0.25 * p.tower_height_m
    ext = (L / 2 + 12 + 0.2 * p.tower_height_m, W / 2 + p.aisle_width_m + T + 10 + 0.3 * p.tower_height_m)
    return finish(NAME, seed, state, b, sockets, behs, tags, led, rad, p, lod, R("debris"), extent=ext)


generate = make_generate(NAME, Params, build)
