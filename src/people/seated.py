"""Seated people: groups sitting on the ground, curbs or rubble, facing each other, wrapped in blankets."""
from src.people import base

NAME = "seated"


class Params(base.Params):
    DEFAULTS = {"groups": 3, "group_size": (2, 5), "radius_m": 1.4, "spacing_m": 0.8, "facing": "centre",
                "behaviour": "sit", "palette": "rain", "accessories": {"blanket": 0.5, "bag": 0.3, "hat": 0.2, "bundle": 0.2}}


def place(rng, p, region):
    return base.cluster_spots(rng, region, p)


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
