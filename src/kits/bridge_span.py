"""Bridge span: piers and deck spans over a gap (a river bed or a gorge at z = 0). ``arch`` rule: stone piers and arch rings;
``girder`` rule: steel piers with a truss deck; ``suspension``: two towers, a deck and hanger cables. A span stands only on whole
piers; when a pier fails the span hangs from the pier still standing and, once it lets go, lies in the gap. This is the damage
state the bridge landmark generator does not have (K->G). Sockets: ``end_west``, ``end_east`` (walkways), ``pier_top_i``, ``deck_mid``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import geom, parts as P
from .base import Behaviour, DebrisLedger, Kit, Socket, finish, integrity, make_generate, rng_for

NAME = "bridge_span"
RULES = ("arch", "girder", "suspension")


@dataclass(frozen=True)
class Params(Kit):
    rule: str = "arch"
    spans: int = 4
    span_m: float = 22.0
    deck_w_m: float = 9.0
    height_m: float = 12.0             # deck height above the bed
    pier_w_m: float = 4.0
    tower_h_m: float = 30.0            # suspension only

    def __post_init__(self):
        if self.rule not in RULES:
            raise ValueError(f"rule must be one of {RULES}")
        if self.spans < 1 or min(self.span_m, self.deck_w_m, self.height_m) <= 0:
            raise ValueError("at least one span and positive dimensions")


def build(p: Params, seed: int, state: float = 0.0, lod: str = "near"):
    b, led = geom.Builder(), DebrisLedger()
    R = lambda *s: rng_for(seed, NAME, *s)
    S = "stone" if p.rule != "girder" else "metal_burnt"
    L = p.spans * p.span_m
    x0 = -L / 2
    n_piers = p.spans + 1
    pier_ig = [integrity(state, 0.6 + 0.15 * R("pier", k).uniform()) if 0 < k < p.spans else integrity(state, 0.95) for k in range(n_piers)]   # abutments last
    H = p.height_m + (p.tower_h_m if p.rule == "suspension" else 0.0)
    for k in range(n_piers):
        x = x0 + k * p.span_m
        hk = H if p.rule == "suspension" and 0 < k < p.spans else p.height_m
        if p.rule == "suspension" and not (0 < k < p.spans) and k not in (0, p.spans):
            continue
        P.slab(b, led, S, "pier", x, 0, 0, p.pier_w_m, p.deck_w_m * 0.8, hk, pier_ig[k], R("pr", k), cell_m=max(1.2, p.pier_w_m / 3), lod=lod, rough=0.7)
    sockets, behs = [], []
    for s in range(p.spans):
        xa, xb = x0 + s * p.span_m, x0 + (s + 1) * p.span_m
        cx = (xa + xb) / 2
        support = min(pier_ig[s], pier_ig[s + 1])
        ig = integrity(state, 0.25 + 0.2 * R("deck", s).uniform())
        whole = ig >= 0.999 and support >= 0.999
        if whole:
            if p.rule == "arch":
                b.add(S, geom.box(cx, 0, p.height_m - 1.2, p.span_m, p.deck_w_m, 1.2), "deck")
                for sd in (-1, 1):
                    b.add(S, geom.box(cx, sd * p.deck_w_m / 2, p.height_m, p.span_m, 0.5, 0.9), "parapet")
                if lod == "near":
                    for j in range(7):
                        t = j / 6
                        b.add(S, geom.box(xa + t * p.span_m, 0, p.height_m * (0.55 + 0.45 * (1 - (2 * t - 1) ** 2)) - 1.4 - 0.0, p.span_m / 6, p.deck_w_m * 0.85,
                                          0.9 * (0.4 + (2 * t - 1) ** 2)), "arch")
            else:
                b.add(S, geom.box(cx, 0, p.height_m - 0.8, p.span_m, p.deck_w_m, 0.8), "deck")
                if p.rule == "girder":
                    for sd in (-1, 1):
                        for j in range(0, 8):
                            t = j / 7
                            b.add(S, geom.tube((xa + t * p.span_m, sd * p.deck_w_m / 2, p.height_m), (xa + (t + (0.07 if j % 2 == 0 else 0)) * p.span_m, sd * p.deck_w_m / 2, p.height_m + 3.2), 0.15, 4), "truss")
                        b.add(S, geom.tube((xa, sd * p.deck_w_m / 2, p.height_m + 3.2), (xb, sd * p.deck_w_m / 2, p.height_m + 3.2), 0.2, 4), "truss")
                else:                                                  # hangers from the tower tops
                    for sd in (-1, 1):
                        for j in range(1, 7):
                            xt = xa + j * p.span_m / 7
                            b.add(S, geom.tube((xt, sd * p.deck_w_m / 2, p.height_m), (xt, sd * p.deck_w_m / 2, p.height_m + 6.0 + 4 * (1 - (2 * j / 7 - 1) ** 2)), 0.06, 3), "hangers")
        elif ig > 0.03:
            # a span that lost a pier hangs from the one still standing, then slumps into the gap
            hang_left = pier_ig[s] >= pier_ig[s + 1]
            pivot = (xa if hang_left else xb, 0.0, p.height_m)
            ang = (1.0 - min(ig, support)) * 70.0 * (1 if hang_left else -1)
            tris = geom.box(cx, 0, p.height_m - 1.0, p.span_m, p.deck_w_m, 1.0)
            tris = geom.tilt(tris, pivot, 90.0, ang)
            tris[..., 2] = np.maximum(tris[..., 2], 0.0)
            b.add(S, tris, "deck")
            led.lose(S, (1 - ig) * p.span_m * p.deck_w_m * 1.0 * 0.5)
        else:
            led.lose(S, p.span_m * p.deck_w_m * 1.0)
    if p.rule == "suspension":
        for k in range(1, p.spans):
            x = x0 + k * p.span_m
            sockets.append(Socket(f"pier_top_{k}", "spire", (x, 0, H), (0, 0, 1), 1.5, ("cable", "antenna", "drone_perch")))
    else:
        for k in range(1, p.spans):
            sockets.append(Socket(f"pier_top_{k}", "roof", (x0 + k * p.span_m, 0, p.height_m), (0, 0, 1), p.pier_w_m, ("walkway", "cable", "drone_perch")))
    sockets += [Socket("end_west", "walkway", (x0, 0, p.height_m), (-1, 0, 0), p.deck_w_m, ("walkway", "cable", "camera")),
                Socket("end_east", "walkway", (-x0, 0, p.height_m), (1, 0, 0), p.deck_w_m, ("walkway", "cable", "camera")),
                Socket("deck_mid", "anchor", (0, 0, p.height_m), (0, 1, 0), 3.0, ("cable", "camera"))]
    behs.append(Behaviour("collapse", "yield", (0, 0, p.height_m), 0, {"parts": ["pier", "deck", "arch", "truss"], "to_state": min(1.0, state + 0.4)}, event="collapse"))
    tags = {"family": "bridge_span", "style": {"arch": ["stone", "arch"], "girder": ["industrial", "steel"], "suspension": ["modern", "steel"]}[p.rule],
            "grounded": True, "interior": False, "kind": "infrastructure", "label": f"{p.rule} bridge"}
    rr = 0.35 * L + 14
    return finish(NAME, seed, state, b, sockets, behs, tags, led, rr, p, lod, R("debris"), extent=(0.6 * L, p.deck_w_m * 2 + 14))


generate = make_generate(NAME, Params, build)
