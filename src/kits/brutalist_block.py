"""Brutalist block: a slab of bays on pilotis, with fins, cantilevered upper floors, stair cores and window bands.

The long front runs along X (front faces -Y). The ground floor is open between the pilotis when ``pilotis`` is on, so a
camera can enter (``pilotis_entry``). Deterioration order: glass, cantilever, roof furniture, upper bays, fins, stair
cores, pilotis, plinth. Concrete is the engine's only intact-looking concrete material ("concrete_broken").
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "brutalist_block"


@dataclass(frozen=True)
class Params(Kit):
    floors: int = 8
    bays: int = 10
    bay_w_m: float = 6.0
    depth_m: float = 16.0
    floor_h_m: float = 3.6
    pilotis: bool = True
    pilotis_h_m: float = 5.0
    cantilever_m: float = 4.0           # upper floors overhang the front
    cantilever_floors: int = 2
    fin_every: int = 2                  # a vertical fin every n bays (0 = none)
    cores: int = 2                      # stair cores at the ends
    core_extra_floors: int = 3
    stepped_floors: int = 0             # >0: the top floors recede by one bay on each side
    window_bands: bool = True

    def __post_init__(self):
        if min(self.floors, self.bays) < 1 or min(self.bay_w_m, self.depth_m, self.floor_h_m) <= 0:
            raise ValueError("floors, bays and dimensions must be positive")
        if self.cores not in (0, 1, 2):
            raise ValueError("cores must be 0, 1 or 2")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    M = "concrete_broken"
    Lx, D = p.bays * p.bay_w_m, p.depth_m
    z_base0 = p.pilotis_h_m if p.pilotis else 0.0
    pil_ig = min([integrity(state, 0.78 + 0.1 * rr) for rr in (0.0, 1.0)]) if p.pilotis else 1.0   # weakest column
    z_base = z_base0 * pil_ig                    # the body settles to the ground when the pilotis give way
    Hm = p.floors * p.floor_h_m
    sockets, behs = [], []
    P.slab(b, led, M, "plinth", 0, 0, -0.5, Lx + 8, D + 10, 0.5, 1.0, R("plinth"))
    if p.pilotis:
        for k in range(p.bays + 1):
            for yy in (-D / 2 + 1.0, D / 2 - 1.0):
                rk = R("col", k, yy > 0)
                P.slab(b, led, M, "pilotis", -Lx / 2 + k * p.bay_w_m, yy, 0, 1.2, 1.2, p.pilotis_h_m,
                       integrity(state, 0.78 + 0.1 * rk.uniform()), rk, cell_m=0.6, lod=lod)
    top_floors = max(0, min(p.stepped_floors, p.floors - 1))
    for k in range(p.bays):
        rk = R("bay", k)
        xk = -Lx / 2 + (k + 0.5) * p.bay_w_m
        ig = integrity(state, 0.38 + 0.2 * rk.uniform())
        body_floors = p.floors - top_floors
        if top_floors and (k == 0 or k == p.bays - 1):
            P.slab(b, led, M, "bay", xk, 0, z_base, p.bay_w_m, D, body_floors * p.floor_h_m, ig, rk, cell_m=p.bay_w_m / 2, lod=lod)
        elif top_floors:
            P.slab(b, led, M, "bay", xk, 0, z_base, p.bay_w_m, D, p.floors * p.floor_h_m, ig, rk, cell_m=p.bay_w_m / 2, lod=lod)
        else:
            P.slab(b, led, M, "bay", xk, 0, z_base, p.bay_w_m, D, Hm, ig, rk, cell_m=p.bay_w_m / 2, lod=lod)
        # cantilevered upper floors, hanging at the front
        if p.cantilever_m > 0 and p.cantilever_floors > 0:
            ch = p.cantilever_floors * p.floor_h_m
            rc = R("cant", k)
            P.slab(b, led, M, "cantilever", xk, -D / 2 - p.cantilever_m / 2, z_base + Hm - ch, p.bay_w_m, p.cantilever_m, ch,
                   P.supported(integrity(state, 0.12 + 0.1 * rc.uniform()), ig), rc, cell_m=p.bay_w_m / 2, lod=lod, stub=0.0)
        if p.window_bands:
            for f in range(1, p.floors):
                if f % 2 or lod != "near":          # the far LOD has no window bands (they are below a pixel)
                    continue
                if P.survives(integrity(state, 0.02), R("win", k, f).uniform(0.0, 0.9)):
                    zf = z_base + f * p.floor_h_m
                    b.add("glass", geom.box(xk, -D / 2 - 0.12 - (p.cantilever_m if f >= p.floors - p.cantilever_floors else 0),
                                            zf, p.bay_w_m * 0.82, 0.12, p.floor_h_m * 0.5), "windows")
                else:
                    led.lose("glass", 0.1)
    if p.fin_every > 0:
        for k in range(0, p.bays + 1, p.fin_every):
            rk = R("fin", k)
            P.slab(b, led, M, "fin", -Lx / 2 + k * p.bay_w_m, -D / 2 - (p.cantilever_m if p.cantilever_m else 0) - 0.5, z_base,
                   0.7, 1.6, Hm * 1.04, integrity(state, 0.56 + 0.1 * rk.uniform()), rk, cell_m=0.7, lod=lod)
    core_x = []
    for i in range(p.cores):
        cx = (-Lx / 2 - 2.5) if (i == 0) else (Lx / 2 + 2.5)
        rk = R("core", i)
        ch = (p.floors + p.core_extra_floors) * p.floor_h_m
        P.slab(b, led, M, "core", cx, D * 0.1, z_base - 0.0, 5.0, 7.0, ch, integrity(state, 0.62 + 0.1 * rk.uniform()), rk,
               cell_m=1.4, lod=lod, rough=0.8)
        core_x.append((cx, ch))
    roof = z_base + Hm
    if P.survives(P.supported(integrity(state, 0.1), min(integrity(state, 0.38), integrity(state, 0.58))), R("roofbox").uniform(0.0, 0.8)):
        b.add(M, geom.box(Lx * 0.15, 0, roof, 6, 5, 2.4), "roof_box")
    else:
        led.lose(M, 72)
    # sockets
    sockets += [
        Socket("roof_deck", "roof", (0, 0, roof * max(0.2, integrity(state, 0.4))), (0, 0, 1), 4.0,
               ("antenna", "drone_perch", "cable")),
        Socket("base_front", "entry", (0, -D / 2 - (p.cantilever_m or 0), 1.8), (0, -1, 0), 6.0, ("camera", "walkway")),
        Socket("walkway_west", "walkway", (-Lx / 2 - (5.0 if p.cores else 0), 0, z_base + 3 * p.floor_h_m), (-1, 0, 0), 2.0,
               ("walkway", "cable")),
        Socket("walkway_east", "walkway", (Lx / 2 + (5.0 if p.cores else 0), 0, z_base + 3 * p.floor_h_m), (1, 0, 0), 2.0,
               ("walkway", "cable")),
    ]
    if p.pilotis:
        sockets.append(Socket("pilotis_entry", "camera_entry", (-Lx / 2 + 3, -D / 2 - 2, 1.7), (0, 1, 0), p.bay_w_m, ("camera",)))
    behs.append(Behaviour("collapse", "yield", (0, 0, roof), 0, {"parts": ["cantilever", "bay"], "to_state": min(1.0, state + 0.35)},
                          event="collapse"))
    tags = {"family": "brutalist_block", "style": ["brutalist"], "grounded": True, "interior": bool(p.pilotis),
            "kind": "architecture", "label": "brutalist block"}
    return finish(NAME, seed, state, b, sockets, behs, tags, led, 0.35 * (Lx + D) + 0.2 * Hm, p, lod, R("debris"),
                  extent=(Lx / 2 + 10 + 0.25 * Hm, D / 2 + 10 + 0.4 * Hm + p.cantilever_m))


GR = 0.08
generate = make_generate(NAME, Params, build)
