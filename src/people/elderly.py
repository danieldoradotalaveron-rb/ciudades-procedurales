"""Elderly people: alone or in pairs, stooped, leaning on a cane, moving slowly."""
from src.people import base

NAME = "elderly"


class Params(base.Params):
    DEFAULTS = {"groups": 3, "group_size": (1, 2), "radius_m": 1.5, "spacing_m": 0.8, "facing": "random",
                "ages": {"elder": 1.0}, "behaviour_mix": {"wait": 3, "shuffle": 2, "wander": 2}, "amp_m": (0.3, 1.2),
                "speed_mps": (0.3, 0.6), "accessories": {"cane": 0.5, "blanket": 0.3, "hat": 0.3, "scarf": 0.3, "bag": 0.2}}


def place(rng, p, region):
    return base.cluster_spots(rng, region, p)


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
