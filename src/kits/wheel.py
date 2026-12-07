"""Wheel: a spoked ring on a hub carried by an A-frame (observation wheel), or a bare ring on a drum (gasometer, stadium ring). The
ring turns (declared ``rotate`` behaviour, whole cycles per loop). Deterioration: cabins, spokes, ring segments, then the frame: when
the frame goes the whole wheel topples about its foot and ends lying on the ground. Sockets: ``hub``, ``rim_top``, ``base``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "wheel"
FORMS = ("observation", "ring", "gasometer")


@dataclass(frozen=True)
class Params(Kit):
    form: str = "observation"
    radius_m: float = 28.0
    segments: int = 24                 # polygon sides of the ring
    spokes: int = 12
    cabins: int = 16
    cabin_m: float = 3.0
    frame_spread_m: float = 14.0
    cycles_per_loop: int = 1

    def __post_init__(self):
        if self.form not in FORMS:
            raise ValueError(f"form must be one of {FORMS}")
        if self.segments < 8 or self.radius_m <= 0 or self.cycles_per_loop < 1:
            raise ValueError("at least 8 ring segments, positive radius, at least one cycle per loop")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    M = "metal_burnt" if p.form != "gasometer" else "concrete_broken"
    r = p.radius_m
    hub_z = r + 3.0
    n = p.segments if lod == "near" else max(12, p.segments // 2)
    frame_ig = integrity(state, 0.6 + 0.1 * R("frame").uniform())
    if p.form == "gasometer":
        return _gasometer(p, seed, state, lod, b, led, R)
    parts_b = geom.Builder()                                       # everything that rides on the frame: topples with it
    # ring
    pts = [np.array([r * math.sin(2 * math.pi * k / n), 0.0, hub_z + r * math.cos(2 * math.pi * k / n)]) for k in range(n)]
    for k in range(n):
        ig = P.supported(integrity(state, 0.34 + 0.2 * R("ring", k).uniform()), frame_ig)
        if P.survives(ig, R("rs", k).uniform(0.0, 0.6)):
            a, c = pts[k], pts[(k + 1) % n]
            parts_b.add(M, geom.tube(a + [0, 0.5, 0], c + [0, 0.5, 0], 0.45, 6), "ring")
            parts_b.add(M, geom.tube(a - [0, 0.5, 0], c - [0, 0.5, 0], 0.45, 6), "ring")
        else:
            led.lose(M, 6.0)
    if p.form != "gasometer":
        for k in range(p.spokes):
            ig = P.supported(integrity(state, 0.22 + 0.1 * R("sp", k).uniform()), frame_ig)
            if P.survives(ig, R("sps", k).uniform(0.0, 0.6)):
                a = pts[(k * n // p.spokes) % n]
                parts_b.add(M, geom.tube(np.array([0, 0, hub_z]), a, 0.14, 4), "spokes")
            else:
                led.lose(M, 0.5)
        for k in range(p.cabins):
            ig = P.supported(integrity(state, 0.06 + 0.08 * R("cab", k).uniform()), frame_ig)
            a = pts[(k * n // p.cabins) % n]
            if P.survives(ig, R("cabs", k).uniform(0.0, 0.7)):
                parts_b.add("glass", geom.box(a[0], 0.0, a[2] - p.cabin_m, p.cabin_m, 2.2, p.cabin_m * 0.9), "cabins")
            else:
                led.lose("glass", p.cabin_m * 2.2 * p.cabin_m * 0.9 * 0.05)
        parts_b.add(M, geom.cylinder(0, -1.0, hub_z - 1.2, 1.8, 2.4, 10), "hub")          # axis along Y: stood up, then laid below
    # hub drum as a Y-axis cylinder: tube between two points
    parts_b.add(M, geom.tube(np.array([0, -1.6, hub_z]), np.array([0, 1.6, hub_z]), 1.6, 10), "hub")
    # the A-frame (or the drum base)
    fs = p.frame_spread_m
    if p.form == "gasometer":
        P.ragged_shaft(b, led, M, "drum", 0, 0, 0, 3.0, 3.0, 4.0, frame_ig, R("drum"), sectors=10, lod=lod)
    else:
        for sy in (-1, 1):
            if P.survives(frame_ig, 0.1 + 0.1 * R("leg", sy).uniform()) or frame_ig >= 0.999:
                for sx in (-1, 1):
                    b.add(M, geom.tube((sx * fs, sy * 2.2, 0.0), (0, sy * 1.6, hub_z), 0.7, 6), "frame")
            else:
                led.lose(M, 30.0)
    # a failing frame lays the whole wheel down about its foot (rotation about the X axis through the origin)
    fall = (1.0 - frame_ig) * 90.0
    for m in parts_b.meshes():
        tri = m.positions[m.faces].astype(np.float64)
        if fall > 0.5:
            tri = geom.tilt(tri, (0.0, 0.0, 0.0), 0.0, -fall)
        b.add(m.material, tri, "wheel")
    sockets = [Socket("hub", "anchor", (0, 0, hub_z if fall < 1 else 3.0), (0, 1, 0), 3.0, ("cable",)),
               Socket("rim_top", "spire", (0, 0, hub_z + r if fall < 1 else 3.0), (0, 0, 1), 1.0, ("cable", "antenna", "drone_perch")),
               Socket("base", "entry", (fs + 2, 0, 1.5), (1, 0, 0), 3.0, ("camera", "walkway"))]
    behs = [Behaviour("collapse", "yield", (0, 0, hub_z), 0, {"parts": ["frame", "ring", "spokes", "cabins"], "to_state": min(1.0, state + 0.4)}, event="collapse")]
    if frame_ig >= 0.999:
        behs.insert(0, Behaviour("turn", "rotate", (0, 0, hub_z), p.cycles_per_loop, {"axis": [0, 1, 0], "part": "wheel"}))
    tags = {"family": "wheel", "style": [p.form, "leisure" if p.form == "observation" else "industrial"], "grounded": True, "interior": False,
            "kind": "structure", "label": f"{p.form} wheel"}
    rr = 1.1 * r
    return finish(NAME, seed, state, b, sockets, behs, tags, led, rr, p, lod, R("debris"), extent=(rr, rr))


def _gasometer(p, seed, state, lod, b, led, R):
    """A gas holder: a tall drum with ring bands and a lid, guide columns around it. No spokes, nothing turns."""
    r, H = p.radius_m, p.radius_m * 1.5
    M = "concrete_broken"
    ig = integrity(state, 0.62 + 0.08 * R("drum").uniform())
    top = P.ragged_shaft(b, led, M, "drum", 0, 0, 0, r, r * 0.97, H, ig, R("shaft"), sectors=16, rough=0.5, lod=lod)
    if ig >= 0.999:
        for k in range(1, 4):
            b.add("metal_burnt", geom.frustum(0, 0, H * k / 4, r + 0.5, r + 0.5, 0.8, 16 if lod == "near" else 8), "bands")
        lid = integrity(state, 0.1)
        P.pyramid_cap(b, led, "metal_burnt", "lid", 0, 0, H, r * 1.02, r * 0.12, lid, R("lid"), u=0.3, sides=16)
        for k in range(8):
            a = 2 * math.pi * k / 8
            if P.survives(integrity(state, 0.3 + 0.1 * R("col", k).uniform()), 0.2):
                b.add("metal_burnt", geom.tube((math.cos(a) * (r + 2.5), math.sin(a) * (r + 2.5), 0), (math.cos(a) * (r + 2.5), math.sin(a) * (r + 2.5), H * 0.95), 0.4, 6), "columns")
    sockets = [Socket("rim_top", "spire", (0, 0, H if ig >= 0.999 else top), (0, 0, 1), 2.0, ("cable", "antenna", "drone_perch")),
               Socket("hub", "anchor", (0, 0, top * 0.5), (0, 1, 0), 3.0, ("cable",)),
               Socket("base", "entry", (r + 3, 0, 1.5), (1, 0, 0), 3.0, ("camera", "walkway"))]
    behs = [Behaviour("collapse", "yield", (0, 0, H), 0, {"parts": ["drum", "bands", "columns"], "to_state": min(1.0, state + 0.4)}, event="collapse")]
    tags = {"family": "wheel", "style": ["gasometer", "industrial"], "grounded": True, "interior": False, "kind": "structure", "label": "gasometer"}
    rr = 1.4 * r
    return finish(NAME, seed, state, b, sockets, behs, tags, led, rr, p, lod, R("debris"), extent=(rr, rr))


generate = make_generate(NAME, Params, build)
