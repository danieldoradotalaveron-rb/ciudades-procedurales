"""A mourning group: a ring (open on one side) around a focal point, still, dark clothes, some kneeling."""
import math
from src.people import base

NAME = "mourning_group"


class Params(base.Params):
    DEFAULTS = {"groups": 1, "group_size": (6, 12), "radius_m": 2.5, "spacing_m": 0.7, "palette": "mourning",
                "behaviour_mix": {"stand": 3, "wait": 3}, "amp_m": (0.05, 0.15),
                "accessories": {"flower": 0.3, "scarf": 0.3, "hat": 0.2}}


def place(rng, p, region):
    centres = base.scatter(rng, region, p.groups, 2 * p.radius_m + 2.0)
    spots = []
    for g, c in enumerate(centres):
        n = int(rng.integers(p.group_size[0], p.group_size[1] + 1))
        a0 = float(rng.uniform(0, 2 * math.pi))
        span = float(rng.uniform(1.4, 1.9)) * math.pi
        for i in range(n):
            a = a0 + span * (i + float(rng.uniform(-0.2, 0.2))) / max(n - 1, 1)
            r = p.radius_m * float(rng.uniform(0.85, 1.15))
            x, y = c[0] + r * math.cos(a), c[1] + r * math.sin(a)
            if region.contains(x, y):
                spots.append(base.Spot(x, y, base.heading_to(x, y, c[0], c[1]), g,
                                       pose="kneel" if rng.random() < 0.15 else None,
                                       behaviour="stand" if rng.random() < 0.15 else None))
    return spots


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
