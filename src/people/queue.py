"""A queue (cola) along the flow path: one file, everybody facing the head, shuffling forward now and then."""
import math
import numpy as np
from src.people import base

NAME = "queue"


class Params(base.Params):
    DEFAULTS = {"count": 14, "spacing_m": 0.75, "width_m": 0.5, "facing": "path", "behaviour_mix": {"shuffle": 3, "wait": 3},
                "amp_m": (0.1, 0.4), "period_s": (5.0, 9.0)}


def place(rng, p, region):
    path = region.flow_path()
    L = region.path_length(path)
    n = min(p.count, int(L / p.spacing_m) + 1)
    s0 = float(rng.uniform(0, max(0.0, L - (n - 1) * p.spacing_m)))
    spots = []
    for i in range(n):
        c, tan = region.path_at(s0 + i * p.spacing_m * float(rng.uniform(1.0, 1.25)), path)
        lat = float(np.clip(rng.normal(0, p.width_m / 4), -p.width_m / 2, p.width_m / 2))
        q = c + np.array([-tan[1], tan[0]]) * lat
        if region.contains(q[0], q[1]):
            spots.append(base.Spot(float(q[0]), float(q[1]), math.degrees(math.atan2(tan[1], tan[0])) + float(rng.normal(0, 5)), 0))
    return spots


def generate(params, seed, region):
    return base.generate_kind(NAME, params, seed, region, place)
