"""Ship: a lofted hull in segments with a superstructure, funnels, masts and optional deck cranes. Aground (z = 0 is the bed or
the quay). ``hull`` rule picks the plan: ``liner`` (long, high bow), ``barge`` (box-like, low), ``ferry`` (blunt, two decks).
Deterioration: cranes, masts, funnels, superstructure, the hull breaks into segments from the middle and the whole list
(heel) grows; the broken hull settles to the bed. Sockets: ``bow``, ``stern``, ``funnel_top_i`` (smoke), ``crane_base``, ``mast_top``.
Behaviours: funnel smoke (``emit``), crane jib (``rotate``), a beacon (``blink``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "ship"
HULLS = ("liner", "barge", "ferry")


@dataclass(frozen=True)
class Params(Kit):
    hull: str = "liner"
    length_m: float = 120.0
    beam_m: float = 16.0
    depth_m: float = 9.0
    freeboard_m: float = 3.0           # how far the hull stands above the bed when whole
    segments: int = 8
    decks: int = 3
    funnels: int = 2
    masts: int = 2
    cranes: int = 0
    heel_deg: float = 0.0

    def __post_init__(self):
        if self.hull not in HULLS:
            raise ValueError(f"hull must be one of {HULLS}")
        if self.segments < 3 or min(self.length_m, self.beam_m, self.depth_m) <= 0:
            raise ValueError("at least 3 segments and positive dimensions")


def _plan(hull: str, u: float) -> tuple[float, float]:
    """Half-beam fraction and keel rise at station u in 0..1 (0 stern, 1 bow)."""
    if hull == "barge":
        return (1.0 if 0.06 < u < 0.94 else 0.8), 0.0
    if hull == "ferry":
        return float(0.85 + 0.15 * math.sin(math.pi * u)) if u < 0.9 else 0.5, 0.05 * (1 - u)
    bow = 1.0 - max(0.0, (u - 0.62) / 0.38) ** 1.6
    stern = 1.0 - max(0.0, (0.12 - u) / 0.12) ** 2 * 0.5
    return max(0.05, bow * stern), 0.18 * max(0.0, (u - 0.7) / 0.3) ** 1.5


def _section(hw: float, d: float, keel: float, rise_bow: float) -> np.ndarray:
    """(y, z) ring of a cross-section, counter-clockwise (the orientation ``geom.loft`` expects): keel narrow, sides flared, deck at z = d."""
    k = d * 0.28
    return np.array([[-hw * 0.55, k], [hw * 0.55, k], [hw, d * 0.55], [hw, d + rise_bow], [-hw, d + rise_bow], [-hw, d * 0.55]], float)


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    M, Mm = "metal_burnt", "metal_burnt"
    L, W, D = p.length_m, p.beam_m, p.depth_m
    n = p.segments
    lift = p.freeboard_m
    heel = p.heel_deg + 25.0 * integrity(state, 0.6) ** 0 * min(1.0, max(0.0, (state - 0.25) / 0.6))
    # hull segments, each its own solid; the middle fails first (hogging)
    seg_ig = []
    for i in range(n):
        u0, u1 = i / n, (i + 1) / n
        mid = 1.0 - abs((u0 + u1) - 1.0)                      # 1 at the middle, 0 at the ends
        ri = R("seg", i)
        ig = integrity(state, 0.55 + 0.25 * (1.0 - mid) + 0.05 * ri.uniform())
        seg_ig.append(ig)
        xs = [L * (u0 - 0.5), L * (u1 - 0.5)]
        secs = []
        for u in (u0, u1):
            hw, rise = _plan(p.hull, u)
            secs.append(_section(hw * W / 2, D, 0.0, D * rise))
        tris = geom.loft(secs, xs)
        if ig >= 0.999:
            b.add(M, geom.translate(tris, 0, 0, lift), "hull")
        elif ig > 0.04:
            # a broken segment: the hull plates fold down onto the bed; keep a sagging, tilted stump
            t = geom.tilt(tris, (np.mean(xs), 0, lift), 0.0, (1 - ig) * 28.0 * (1 if i % 2 else -1))
            t[..., 2] = np.maximum(t[..., 2] * (0.25 + 0.75 * ig) , 0.0)
            b.add(M, t, "hull")
            led.lose(M, (1 - ig) * L / n * W * D * 0.08)
        else:
            led.lose(M, L / n * W * D * 0.08)
    whole = min(seg_ig) >= 0.999
    mid_ok = min(seg_ig[n // 4: n - n // 4]) if n >= 4 else min(seg_ig)
    # superstructure: decks stepping back from the bow, only on a whole hull middle
    zdeck = lift + D
    for k in range(p.decks):
        rk = R("deck", k)
        w = W * (0.7 - 0.12 * k)
        ln = L * (0.46 - 0.09 * k)
        ig = P.supported(integrity(state, 0.3 - 0.05 * k + 0.1 * rk.uniform()), mid_ok)
        P.slab(b, led, M, "superstructure", -L * 0.06, 0, zdeck, ln, w, 3.0, ig, rk, cell_m=3.0, lod=lod, stub=0.0)
        zdeck += 3.0
    sockets, behs = [], []
    for i in range(p.funnels):
        rk = R("funnel", i)
        x = -L * 0.12 + (i - (p.funnels - 1) / 2) * L * 0.12
        fh = 9.0
        ig = P.supported(integrity(state, 0.18 + 0.05 * rk.uniform()), mid_ok)
        if P.survives(ig, rk.uniform(0.0, 0.7)):
            b.add(M, geom.frustum(x, 0, zdeck, W * 0.12, W * 0.09, fh, 12 if lod == "near" else 6), "funnel")
            sockets.append(Socket(f"funnel_top_{i}", "smoke", (x, 0, zdeck + fh), (0, 0, 1), W * 0.18, ("emit", "cable")))
            behs.append(Behaviour(f"smoke_{i}", "emit", (x, 0, zdeck + fh), 3, {"what": "smoke", "rate": 0.5}))
        else:
            led.lose(M, math.pi * (W * 0.1) ** 2 * fh)
    mast_top = zdeck
    for i in range(p.masts):
        rk = R("mast", i)
        x = (L * 0.30 if i == 0 else -L * 0.32)
        mh = 22.0 - 4 * i
        ig = P.supported(integrity(state, 0.1 + 0.05 * rk.uniform()), mid_ok if i == 0 else min(seg_ig[: max(1, n // 4)]))
        zb = lift + D if i else zdeck
        if P.survives(ig, rk.uniform(0.0, 0.7)):
            b.add(M, geom.tube((x, 0, zb), (x, 0, zb + mh), 0.35, 6), "mast")
            b.add(M, geom.tube((x, -W * 0.28, zb + mh * 0.7), (x, W * 0.28, zb + mh * 0.7), 0.2, 4), "mast")
            mast_top = max(mast_top, zb + mh)
        else:
            led.lose(M, 8.0)
    for i in range(p.cranes):
        rk = R("crane", i)
        x = L * (0.08 + 0.1 * i) - L * 0.0
        ig = P.supported(integrity(state, 0.12 + 0.05 * rk.uniform()), mid_ok)
        if ig <= 0.0:                                   # a crane on a broken hull is gone, not hanging in the air
            led.lose(M, 40.0)
            continue
        info = P.crane(b, led, M, f"crane{i}", x, W * 0.3, lift + D, 14.0, 16.0, 6.0, ig, rk, lod=lod)
        sockets.append(Socket(f"crane_base_{i}", "crane_base", (x, W * 0.3, lift + D + 0.3), (0, 0, 1), 2.0, ("cable", "walkway")))
        if info["ok"] and ig > 0.5:
            behs.append(Behaviour(f"crane_{i}", "rotate", info["pivot"], 1, {"axis": [0, 0, 1], "part": f"crane{i}_jib"}))
    if mast_top > zdeck and p.masts and whole:
        behs.append(Behaviour("beacon", "blink", (L * 0.30, 0, mast_top + 0.5), 15, {"colour": [1.0, 0.2, 0.1]}))
    sockets += [Socket("bow", "anchor", (L / 2, 0, lift + D), (1, 0, 0), 4.0, ("cable", "walkway")),
                Socket("stern", "anchor", (-L / 2, 0, lift + D), (-1, 0, 0), 4.0, ("cable", "walkway")),
                Socket("mast_top", "spire", (L * 0.30, 0, mast_top), (0, 0, 1), 1.0, ("cable", "antenna", "drone_perch")),
                Socket("gangway", "walkway", (0, W / 2, lift + D), (0, 1, 0), 2.0, ("walkway", "cable"))]
    behs.append(Behaviour("collapse", "yield", (0, 0, lift + D), 0, {"parts": ["hull", "superstructure", "funnel", "mast"], "to_state": min(1.0, state + 0.35)}, event="collapse"))
    tags = {"family": "ship", "style": ["maritime", p.hull, "rusted"], "grounded": True, "interior": False, "kind": "vessel", "label": f"{p.hull} hull"}
    return finish(NAME, seed, state, b, sockets, behs, tags, led, 0.45 * L, p, lod, R("debris"), extent=(0.62 * L, 0.5 * L))


generate = make_generate(NAME, Params, build)
