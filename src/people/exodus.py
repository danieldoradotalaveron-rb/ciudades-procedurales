"""Exodus: a flow of people along the path (or the region's long axis), carrying what they can."""
from src.people import base

NAME = "exodus"


class Params(base.Params):
    DEFAULTS = {"count": 60, "spacing_m": 0.9, "width_m": 5.0, "facing": "path", "behaviour_mix": {"flee": 3, "carry": 3, "walk": 2},
                "speed_mps": (0.8, 1.6), "amp_m": (4.0, 12.0), "ages": {"adult": 6, "child": 2, "elder": 1},
                "accessories": {"backpack": 0.4, "bag": 0.3, "suitcase": 0.15, "blanket": 0.2, "bundle": 0.2}}


def place(rng, p, region):
    return base.path_spots(rng, region, p.count, p.spacing_m, p.width_m)


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
