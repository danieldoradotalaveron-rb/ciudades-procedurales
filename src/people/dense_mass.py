"""A dense mass: hundreds of people packed with a minimum spacing, drifting a little, mostly facing a focus point."""
from src.people import base

NAME = "dense_mass"


class Params(base.Params):
    DEFAULTS = {"count": 300, "spacing_m": 0.5, "facing": "centre", "behaviour_mix": {"wait": 4, "wander": 2},
                "amp_m": (0.15, 0.6), "ages": {"adult": 8, "elder": 1, "child": 1}}


def place(rng, p, region):
    pts = base.scatter(rng, region, p.count, p.spacing_m)
    c = (pts.mean(axis=0) if len(pts) else None)
    return [base.Spot(float(q[0]), float(q[1]), base.facing_heading(rng, p.facing, q[0], q[1], c, None) + float(rng.normal(0, 25)), 0)
            for q in pts]


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
