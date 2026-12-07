"""Shared bits of the weather layer: ids, loop constants, quad builders, the cheap CPU light probe."""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE
from src.core.common import terrain_height

LOOP_S = 15.0
FPS = 30
FRAMES = 450

# reserved ids
KIND_RAIN, KIND_SPLASH, KIND_SHEET, KIND_LEAFLET, KIND_LANDED = 43, 44, 45, 46, 47
MAT_BOLT = 86
SEED_BASE_SALT = 86          # rng(cfg["seed"], 86, k) for the whole layer


def wind_vec(cfg):
    w = np.array(list(cfg["smoke"]["wind"]) + [0.0], np.float64)
    w /= np.linalg.norm(w) + 1e-9
    return w, float(cfg["smoke"].get("wind_speed", 1.6))


def frame_of(t):
    """Nearest frame index of film time t, wrapped into the loop."""
    return int(math.floor(t * FPS + 0.5)) % FRAMES


# ------------------------------------------------------------------------------ quads
def facing_quads(centers, widths, heights, right, up, kinds, seeds, p0, p1):
    """Centred camera-facing quads spanned by `right`/`up` (3,) each; (n*6, 12)."""
    n = len(centers)
    V = np.zeros((n, 6, STRIDE), np.float32)
    corners = [(-0.5, -0.5, 0.0, 0.0), (0.5, -0.5, 1.0, 0.0), (0.5, 0.5, 1.0, 1.0),
               (-0.5, -0.5, 0.0, 0.0), (0.5, 0.5, 1.0, 1.0), (-0.5, 0.5, 0.0, 1.0)]
    for k, (cx, cy, u, v) in enumerate(corners):
        V[:, k, 0:3] = centers + right[None] * (cx * widths)[:, None] + up[None] * (cy * heights)[:, None]
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 5] = 1.0
    V[:, :, 8] = np.asarray(kinds, np.float32).reshape(-1, 1) if np.ndim(kinds) else float(kinds)
    V[:, :, 9] = np.asarray(seeds, np.float32)[:, None]
    V[:, :, 10] = np.asarray(p0, np.float32)[:, None]
    V[:, :, 11] = np.asarray(p1, np.float32)[:, None]
    return V.reshape(-1, STRIDE)


def oriented_quads(centers, axis_a, axis_b, kinds, seeds, p0, p1):
    """Quads with per-particle span vectors axis_a / axis_b (n,3) (full extents); uv.x along a, uv.y along b."""
    n = len(centers)
    V = np.zeros((n, 6, STRIDE), np.float32)
    corners = [(-0.5, -0.5, 0.0, 0.0), (0.5, -0.5, 1.0, 0.0), (0.5, 0.5, 1.0, 1.0),
               (-0.5, -0.5, 0.0, 0.0), (0.5, 0.5, 1.0, 1.0), (-0.5, 0.5, 0.0, 1.0)]
    for k, (ca, cb, u, v) in enumerate(corners):
        V[:, k, 0:3] = centers + axis_a * ca + axis_b * cb
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 5] = 1.0
    V[:, :, 8] = np.asarray(kinds, np.float32).reshape(-1, 1) if np.ndim(kinds) else float(kinds)
    V[:, :, 9] = np.asarray(seeds, np.float32)[:, None]
    V[:, :, 10] = np.asarray(p0, np.float32)[:, None]
    V[:, :, 11] = np.asarray(p1, np.float32)[:, None]
    return V.reshape(-1, STRIDE)


# ------------------------------------------------------------------------- light probe
class LightProbe:
    """Cheap per-particle brightness: the 5 large fires of scene.json (+ the barricade / explosion growth
    envelopes), the parachute flare while alive, and the 8.6 s blast.  Same shape as lighting.frag's
    attenuation (r^2 / (d^2 + r^2)), normalised so a particle 60 m from the barricade fire reads ~1."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.fires = []
        for f in cfg["fires"]["large"]:
            z = float(terrain_height(f["x"], f["y"])) + f["height"] * 0.5
            self.fires.append(dict(f, z=z))

    def _envelope(self, f, t):
        g = 1.0
        if "grow_start_s" in f:
            u = np.clip((t - f["grow_start_s"]) / max(f["grow_end_s"] - f["grow_start_s"], 1e-3), 0, 1)
            g = 0.15 + 0.85 * u * u * (3 - 2 * u)
        if "decay_start_s" in f:
            u = np.clip((t - f["decay_start_s"]) / max(f["decay_end_s"] - f["decay_start_s"], 1e-3), 0, 1)
            g *= 1.0 - 0.92 * u * u * (3 - 2 * u)
        return g

    def lights(self, t):
        """(pos (L,3), radius (L,), intensity (L,)) at time t."""
        pos, rad, I = [], [], []
        for f in self.fires:
            pos.append((f["x"], f["y"], f["z"])); rad.append(f["radius"] * 2.6)
            I.append(f["intensity"] * self._envelope(f, t) * 1.0)
        from src.events import flare_state
        st = flare_state(t, self.cfg["smoke"]["wind"])
        if st is not None:
            p, fi, _ = st
            pos.append(tuple(p)); rad.append(70.0); I.append(0.9 * fi)
        from src.fire.fires import explosion_flash
        e = explosion_flash(t, cfg=self.cfg)
        if e > 1e-3:
            for f in self.fires:
                if f.get("event") == "explosion":
                    pos.append((f["x"], f["y"], f["z"] + 40.0)); rad.append(f["radius"] * 6.0); I.append(6.0 * e)
        # (0, 3) when the scene has no light at all (no fires, flare or explosion): rain still renders
        return np.asarray(pos, np.float64).reshape(-1, 3), np.asarray(rad, np.float64), np.asarray(I, np.float64)

    def factor(self, P, t, floor=0.0):
        """Brightness factor (N,) for world points P (N,3)."""
        pos, rad, I = self.lights(t)
        d2 = ((P[:, None, :] - pos[None]) ** 2).sum(-1)
        r2 = rad[None] ** 2
        b = (I[None] * r2 / (d2 + r2)).sum(1)
        # normalisation: 60 m from the barricade fire (r = 42, I = 1) -> 42^2/(60^2+42^2) = 0.33 -> ~1
        return floor + b * 2.0
