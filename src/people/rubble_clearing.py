"""People clearing rubble: crews around a heap, digging, hauling and resting, bent over the work."""
import math
from src.people import base

NAME = "rubble_clearing"


class Params(base.Params):
    DEFAULTS = {"groups": 2, "group_size": (4, 8), "radius_m": 3.0, "spacing_m": 0.9, "facing": "centre",
                "behaviour_mix": {"dig": 5, "carry": 2, "wait": 1}, "amp_m": (0.8, 3.0), "speed_mps": (0.4, 0.8),
                "palette": "dust", "accessories": {"shovel": 0.4, "bag": 0.2, "scarf": 0.4, "helmet": 0.15, "bundle": 0.15}}


def place(rng, p, region):
    centres = base.scatter(rng, region, p.groups, 2 * p.radius_m + 2.0)
    spots = []
    for g, c in enumerate(centres):
        n = int(rng.integers(p.group_size[0], p.group_size[1] + 1))
        for q in base.scatter(rng, region, n, p.spacing_m, around=c, radius=p.radius_m):
            if math.hypot(q[0] - c[0], q[1] - c[1]) < 0.8:
                continue  # leave the heap itself free
            spots.append(base.Spot(float(q[0]), float(q[1]), base.heading_to(q[0], q[1], c[0], c[1]) + float(rng.normal(0, 15)), g))
    return spots


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
