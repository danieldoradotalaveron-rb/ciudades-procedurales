"""Children: small groups playing, huddling or wandering, with child stature (0.95-1.35 m)."""
from src.people import base

NAME = "children"


class Params(base.Params):
    DEFAULTS = {"groups": 3, "group_size": (2, 4), "radius_m": 2.0, "spacing_m": 0.6, "facing": "centre",
                "ages": {"child": 1.0}, "behaviour_mix": {"wander": 3, "wait": 2, "dig": 1}, "amp_m": (0.5, 2.0),
                "accessories": {"toy": 0.3, "blanket": 0.2, "scarf": 0.3, "backpack": 0.2}}


def place(rng, p, region):
    return base.cluster_spots(rng, region, p)


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
