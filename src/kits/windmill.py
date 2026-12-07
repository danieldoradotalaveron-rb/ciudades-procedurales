"""Windmill: a tower (or a post) carrying a cap and N blades on a hub. Rules: ``tower_mill`` (tapered round tower, conical cap, four
lattice blades), ``turbine`` (slim tube tower, nacelle, three blades) and ``post_mill`` (a boxy body on a trestle). The blades are a
declared ``rotate`` behaviour (whole cycles per loop); broken blades are shorter and hang. Deterioration order: blades, cap or
nacelle, tower, base.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "windmill"
RULES = ("tower_mill", "turbine", "post_mill")


@dataclass(frozen=True)
class Params(Kit):
    rule: str = "tower_mill"
    height_m: float = 18.0
    base_r_m: float = 4.0
    top_r_m: float = 2.6
    blades: int = 4
    blade_len_m: float = 10.0
    blade_w_m: float = 1.6
    cycles_per_loop: int = 1

    def __post_init__(self):
        if self.rule not in RULES:
            raise ValueError(f"rule must be one of {RULES}")
        if self.blades < 2 or min(self.height_m, self.base_r_m, self.blade_len_m) <= 0 or self.cycles_per_loop < 1:
            raise ValueError("at least 2 blades, positive sizes and at least one cycle per loop")


def _blade(length: float, width: float, lattice: bool) -> np.ndarray:
    """A blade along +X from the hub: a spar and, for mills, cross bars."""
    tris = [geom.box(length / 2, 0, -0.1, length, 0.25, 0.25)]
    if lattice:
        tris.append(geom.box(length * 0.62, 0, -width / 2, length * 0.7, 0.12, width))
        for k in range(1, 6):
            tris.append(geom.box(length * k / 6.5, 0, -width / 2, 0.12, 0.12, width))
    else:
        tris.append(geom.box(length * 0.55, 0, -0.1, length * 0.9, 0.18, width * 0.5, 0.0, taper=0.4))
    return np.concatenate(tris)


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    S = "stone" if p.rule == "tower_mill" else "metal_burnt"
    H = p.height_m
    tig = integrity(state, 0.55 + 0.1 * R("tower").uniform())
    if p.rule == "post_mill":
        P.slab(b, led, "wood", "trestle", 0, 0, 0, 1.2, 1.2, H * 0.55, tig, R("post"), cell_m=0.6, lod=lod, stub=0.0)
        body = integrity(state, 0.3)
        sup = P.supported(body, tig)
        if P.survives(sup, R("body").uniform(0.0, 0.7)):
            b.add("wood", geom.box(0, 0, H * 0.55, 4.5, 5.5, H * 0.45), "body")
            b.add("wood", geom.gable(0, 0, H, 4.8, 6.0, 2.0, 0.0), "body_roof")
        else:
            led.lose("wood", 4.5 * 5.5 * H * 0.45)
        top = H if sup > 0 else 0.0
    else:
        top = P.ragged_shaft(b, led, S, "tower", 0, 0, 0, p.base_r_m if p.rule == "tower_mill" else 0.9,
                             p.top_r_m if p.rule == "tower_mill" else 0.5, H, tig, R("shaft"), sectors=10 if p.rule == "tower_mill" else 8, lod=lod)
        capig = P.supported(integrity(state, 0.25), tig)
        if p.rule == "tower_mill":
            P.pyramid_cap(b, led, "wood", "cap", 0, 0, H, p.top_r_m * 1.15, 3.2, capig, R("cap"), u=0.3, sides=10)
        elif P.survives(capig, R("nacelle").uniform(0.0, 0.7)):
            b.add("metal_painted", geom.box(0.8, 0, H, 3.2, 1.3, 1.3), "nacelle")
        else:
            led.lose("metal_painted", 5.0)
    hub_ok = (tig >= 0.999) and top >= H - 0.01
    hub = np.array([p.top_r_m * 0.0 + (1.6 if p.rule != "post_mill" else 2.6), 0.0, H * (1.0 if p.rule != "post_mill" else 0.78)])
    n_ok = 0
    for i in range(p.blades):
        ri = R("blade", i)
        bi = integrity(state, 0.02 + 0.2 * ri.uniform())
        if not hub_ok or bi <= 0.02:
            led.lose("wood", p.blade_len_m * p.blade_w_m * 0.1)
            continue
        ln = p.blade_len_m * (1.0 if bi >= 0.999 else 0.35 + 0.65 * bi)
        tr = _blade(ln, p.blade_w_m, p.rule != "turbine")
        if bi < 0.999:
            tr = geom.tilt(tr, (0, 0, 0), 90.0, -(1 - bi) * 50.0)         # a broken blade droops
        ang = 360.0 * i / p.blades
        tr = tr[..., [1, 2, 0]]            # (x, y, z) -> (y, z, x): the blade now points along +Z, radial to a hub whose axis is +X
        a = math.radians(ang)
        Rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
        tr = (tr.reshape(-1, 3) @ Rx.T).reshape(-1, 3, 3) + hub
        b.add("wood" if p.rule != "turbine" else "metal_painted", tr, "blades")
        n_ok += 1
    sockets = [Socket("hub", "anchor", tuple(hub + [0.6, 0, 0]), (1, 0, 0), 1.5, ("cable",)),
               Socket("top", "spire", (0, 0, top + 3.0), (0, 0, 1), 1.0, ("cable", "antenna", "drone_perch")),
               Socket("base", "entry", (p.base_r_m + 0.5, 0, 1.5), (1, 0, 0), 1.0, ("camera",))]
    behs = [Behaviour("collapse", "yield", (0, 0, H), 0, {"parts": ["blades", "tower", "cap"], "to_state": min(1.0, state + 0.4)}, event="collapse")]
    if n_ok:
        behs.insert(0, Behaviour("rotor", "rotate", tuple(hub), p.cycles_per_loop, {"axis": [1, 0, 0], "part": "blades"}))
    tags = {"family": "windmill", "style": [p.rule.replace("_", " "), "rural"] if p.rule != "turbine" else ["turbine", "modern"], "grounded": True,
            "interior": False, "kind": "rural", "label": p.rule.replace("_", " ")}
    r_ = 0.6 * (H + p.blade_len_m)
    return finish(NAME, seed, state, b, sockets, behs, tags, led, r_, p, lod, R("debris"), extent=(r_, r_))


generate = make_generate(NAME, Params, build)
