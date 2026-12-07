"""Guards / patrol: spaced pairs along a path, walking slowly or holding a post, high-visibility or helmeted."""
from src.people import base

NAME = "patrol"


class Params(base.Params):
    DEFAULTS = {"count": 6, "spacing_m": 6.0, "width_m": 3.0, "facing": "path", "palette": "olive_worn",
                "behaviour_mix": {"walk": 3, "wait": 2, "stand": 1}, "speed_mps": (0.7, 1.2), "amp_m": (3.0, 9.0),
                "accessories": {"vest": 0.5, "helmet": 0.5, "torch": 0.4, "backpack": 0.3}}


def place(rng, p, region):
    return base.path_spots(rng, region, p.count, p.spacing_m, p.width_m)


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
