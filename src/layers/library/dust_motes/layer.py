"""dust_motes: dust / ash motes hanging in the air close to the camera, drifting with the wind and catching the light.

    "dust_motes": {"count": 900, "near_m": 4, "far_m": 60, "size_m": [0.02, 0.06], "drift_mps": 0.6,
                   "colour": [0.95, 0.86, 0.72], "intensity": 0.6}

A library (plugin) layer and the template for new ones: FX kind 100 (fx.glsl), loop-periodic motion (every term is a
harmonic of the loop), deterministic from the scene seed.
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng
from src.layers import LibraryLayer, register

KIND = 100
LOOP_S = 15.0


@register
class DustMotes(LibraryLayer):
    name = "dust_motes"
    fx_kinds = {KIND}
    FX = {"dust_motes": 75}                      # after the leaflets, before the rain

    def __init__(self, fc):
        super().__init__(fc)
        c = self.cfg[self.name]
        n = int(c.get("count", 900))
        r = rng(self.cfg["seed"], 1001)
        near, far = float(c.get("near_m", 4.0)), float(c.get("far_m", 60.0))
        # positions in the camera's t = 0 frame (forward distance, lateral, height), spread so the near ones are few
        self.d = near + (far - near) * r.random(n) ** 1.6
        self.lat = (r.random(n) - 0.5) * 2.0 * self.d * 0.45
        self.h = (r.random(n) - 0.35) * self.d * 0.5
        self.ph = r.random((n, 3)) * 2 * math.pi
        lo, hi = c.get("size_m", [0.02, 0.06])
        self.size = lo + (hi - lo) * r.random(n)
        self.seed = r.random(n)
        self.drift = float(c.get("drift_mps", 0.6))
        self.I = float(c.get("intensity", 0.6))
        self.colour = c.get("colour", [0.95, 0.86, 0.72])

    def fx(self, t, v):
        from src.fx.billboards import _quads
        w = 2 * math.pi * t / LOOP_S
        amp = self.drift * LOOP_S / (2 * math.pi)       # loop-periodic wander with a peak speed of drift_mps
        fwd = self.fc.fwd0 / (np.linalg.norm(self.fc.fwd0) + 1e-9)
        right = self.fc.right0
        P = (self.fc.cam0["pos"][None, :] + fwd[None, :] * self.d[:, None] + right[None, :] * self.lat[:, None]
             + np.array([0.0, 0.0, 1.0])[None, :] * self.h[:, None])
        P = P + amp * np.stack([np.sin(w + self.ph[:, 0]), np.sin(w + self.ph[:, 1]), 0.4 * np.sin(2 * w + self.ph[:, 2])], 1)
        twinkle = 0.6 + 0.4 * np.sin(3 * w + self.ph[:, 0] * 3.0)
        return {"dust_motes": _quads(P, self.size * 2.0, self.size * 2.0, v.right, [KIND] * len(P), self.seed,
                                     (self.I * twinkle).astype(np.float32), np.zeros(len(P)), anchor_bottom=False)}
