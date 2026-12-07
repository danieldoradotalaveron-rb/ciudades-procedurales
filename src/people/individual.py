"""Individuals: single people scattered over the region, each waiting, wandering or walking on."""
import math
from src.people import base

NAME = "individual"


class Params(base.Params):
    DEFAULTS = {"count": 6, "spacing_m": 3.0, "facing": "random",
                "behaviour_mix": {"wait": 2, "wander": 2, "walk": 1}, "amp_m": (0.4, 2.5)}


def place(rng, p, region):
    pts = base.scatter(rng, region, p.count, p.spacing_m)
    return [base.Spot(float(q[0]), float(q[1]), float(rng.uniform(0, 360)), i) for i, q in enumerate(pts)]


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
