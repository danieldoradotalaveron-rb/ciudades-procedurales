"""Small groups (2-6 people) standing or milling in a loose circle, facing each other."""
from src.people import base

NAME = "small_group"


class Params(base.Params):
    DEFAULTS = {"groups": 3, "group_size": (2, 5), "radius_m": 1.6, "spacing_m": 0.7, "facing": "centre",
                "behaviour_mix": {"wait": 3, "wander": 1}, "amp_m": (0.2, 0.8)}


def place(rng, p, region):
    return base.cluster_spots(rng, region, p)


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
