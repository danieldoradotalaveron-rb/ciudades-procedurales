"""People with lanterns: a slow procession along a path, or scattered watchers, each holding a light."""
from src.people import base

NAME = "lantern_bearers"


class Params(base.Params):
    DEFAULTS = {"count": 10, "spacing_m": 2.5, "width_m": 3.0, "facing": "path", "palette": "lantern_warm",
                "behaviour_mix": {"walk": 3, "wait": 2}, "speed_mps": (0.4, 0.8), "amp_m": (2.0, 6.0),
                "accessories": {"scarf": 0.3, "hat": 0.2}}


def place(rng, p, region):
    spots = base.path_spots(rng, region, p.count, p.spacing_m, p.width_m)
    for s in spots:
        s.accessories = ("lantern",)
    return spots


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
