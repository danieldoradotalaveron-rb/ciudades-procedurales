"""Per-frame effect billboards: flames and wisps for small/medium fires,
wind-carried embers near large fires, sparse falling ash in the foreground."""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE
from src.core.common import rng

KIND_FLAME, KIND_WISP, KIND_EMBER, KIND_ASH, KIND_FLARE, KIND_TRAIL = 30, 31, 32, 33, 34, 35


def _quads(centers, widths, heights, right, kinds, seeds, p0, p1, anchor_bottom=True):
    """Camera-facing quads. centers (n,3); right (3,) camera right vector."""
    n = len(centers)
    V = np.zeros((n, 6, STRIDE), np.float32)
    corners = [(-0.5, 0.0, 0.0, 0.0), (0.5, 0.0, 1.0, 0.0), (0.5, 1.0, 1.0, 1.0), (-0.5, 0.0, 0.0, 0.0), (0.5, 1.0, 1.0, 1.0), (-0.5, 1.0, 0.0, 1.0)]
    zoff = 0.0 if anchor_bottom else -0.5
    for k, (cx, cz, u, v) in enumerate(corners):
        V[:, k, 0] = centers[:, 0] + right[0] * cx * widths
        V[:, k, 1] = centers[:, 1] + right[1] * cx * widths
        V[:, k, 2] = centers[:, 2] + (cz + zoff) * heights
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 8] = np.asarray(kinds, np.float32)[:, None]
    V[:, :, 9] = np.asarray(seeds, np.float32)[:, None]
    V[:, :, 10] = np.asarray(p0, np.float32)[:, None]
    V[:, :, 11] = np.asarray(p1, np.float32)[:, None]
    return V.reshape(-1, STRIDE)


class FXSystem:
    def __init__(self, cfg, fires, cam0_pos, fwd, right, up, aspect):
        self.cfg = cfg
        self.fires = fires
        seed = cfg["seed"]
        r = rng(seed, 41)
        wind = np.array(cfg["smoke"]["wind"] + [0.0]); wind /= np.linalg.norm(wind) + 1e-9
        self.wind = wind * cfg["smoke"]["wind_speed"]
        # ---- embers per fire
        E = []
        for f in fires.large + fires.medium:
            n = 90 if f in fires.large else 18
            n = int(n * cfg["atmosphere"]["ember_density"])
            for i in range(n):
                E.append((f["x"], f["y"], f["z"] + f["height"] * 0.8, f["radius"], r.uniform(4.0, 9.0), r.random(),
                          r.random(), r.uniform(2.5, 6.0), r.uniform(0, 6.28)))
        self.E = np.array(E, np.float32) if E else np.zeros((0, 9), np.float32)
        # ---- ash in the near frustum (150..650 m)
        n = int(520 * cfg["atmosphere"]["ash_density"] / 0.35)
        ty = math.tan(cam0_pos_vfov(cfg) / 2); tx = ty * aspect
        A = []
        for i in range(n):
            d = r.uniform(150, 650)
            sx = r.uniform(-1, 1) * tx; sy = r.uniform(-1, 1) * ty
            dirv = fwd + right * sx + up * sy
            p = cam0_pos + dirv / np.linalg.norm(dirv) * d
            A.append((p[0], p[1], p[2] + r.uniform(0, 80), d, r.random(), r.uniform(0.5, 1.1), r.uniform(0, 6.28)))
        self.A = np.array(A, np.float32)

    def vertices(self, t, cam_pos, right, up=None):
        out = []
        # ---- the signal flare and its smoke trail
        from src import events
        st = events.flare_state(t, self.cfg["smoke"]["wind"])          # None when the timeline has no flare
        if st is not None:
            flare_state, FLARE_T0, FLARE_RISE = events.flare_state, events.FLARE_T0, events.FLARE_RISE
            p, I, phase = st
            d = np.linalg.norm(p - cam_pos)
            size = max(2.0, d * 0.0030)
            out.append(_quads(p[None], np.array([size]), np.array([size]), right, [KIND_FLARE], np.array([0.37]),
                              np.array([I], np.float32), np.array([0.0]), anchor_bottom=False))
            # trail: puffs left along the path over the last 3 s, drifting with the wind and fading
            ages = np.linspace(0.08, 3.0, 22)
            ts = t - ages
            pts, al = [], []
            for a, tt in zip(ages, ts):
                s2 = flare_state(tt, self.cfg["smoke"]["wind"])
                if s2 is None:
                    continue
                q = s2[0] + np.array([self.wind[0], self.wind[1], 0.6]) * a * 2.5
                pts.append(q); al.append(max(0.0, 1.0 - a / 3.0) * (1.0 if phase == "rise" or tt < FLARE_T0 + FLARE_RISE else 0.35))
            if pts:
                P = np.array(pts); al = np.array(al, np.float32)
                sz = np.maximum(1.5, np.linalg.norm(P - cam_pos, axis=1) * 0.0045) * (1.0 + ages[:len(P)] * 0.9)
                out.append(_quads(P, sz, sz, right, [KIND_TRAIL] * len(P), ages[:len(P)] * 7.0, al, np.zeros(len(P)), anchor_bottom=False))
        # ---- flames + wisps for small and medium fires
        F = self.fires.medium + self.fires.small + [f for f in self.fires.large if f.get("billboard_flames")]
        if F:
            c = np.array([(f["x"], f["y"], f["z"]) for f in F], np.float32)
            rad = np.array([f["radius"] for f in F], np.float32)
            hgt = np.array([f["height"] for f in F], np.float32)
            I = np.array([self.fires.intensity(f, t) for f in F], np.float32)
            sd = np.array([f["seed"] for f in F], np.float32)
            c = c.copy(); c[:, 2] -= 0.15 * rad
            out.append(_quads(c, rad * 2.3, hgt * (0.9 + 0.1 * np.sin(t * 2.0 + sd * 20)), right, [KIND_FLAME] * len(F), sd, I, rad))
            cw = c.copy(); cw[:, 2] += hgt * 0.55
            out.append(_quads(cw, rad * 3.2, hgt * 2.6, right, [KIND_WISP] * len(F), sd, I, rad))
        # ---- embers
        if len(self.E):
            E = self.E
            life_len = E[:, 4]; ph = E[:, 5]
            age = (t * 1.0 + ph * life_len) % life_len
            life = age / life_len
            s = E[:, 6]
            rise = E[:, 7]
            ang = E[:, 8]
            px = E[:, 0] + np.cos(ang) * E[:, 3] * 0.7 * s + self.wind[0] * age * 1.8 + np.sin(age * 1.7 + ang) * 3.0
            py = E[:, 1] + np.sin(ang) * E[:, 3] * 0.7 * s + self.wind[1] * age * 1.8 + np.cos(age * 1.3 + ang) * 3.0
            pz = E[:, 2] + rise * age + np.sin(age * 2.1 + s * 9) * 2.0
            P = np.stack([px, py, pz], axis=1)
            d = np.linalg.norm(P - cam_pos, axis=1)
            size = np.maximum(0.45, d * 0.00036)
            bright = np.clip(1.2 - life, 0.0, 1.0) * np.clip(600.0 / d, 0.25, 1.0)
            out.append(_quads(P, size, size, right, [KIND_EMBER] * len(E), s, bright, life, anchor_bottom=False))
        # ---- ash
        if len(self.A):
            A = self.A
            d = A[:, 3]
            fall = A[:, 5]
            z = A[:, 2] - (t * fall * 1.6) % 90.0
            px = A[:, 0] + np.sin(t * 0.6 + A[:, 6]) * 1.2 + self.wind[0] * 0.2 * t
            py = A[:, 1] + np.cos(t * 0.5 + A[:, 6]) * 1.2 + self.wind[1] * 0.2 * t
            P = np.stack([px, py, z], axis=1)
            size = np.maximum(0.14, d * 0.00030)
            out.append(_quads(P, size, size, right, [KIND_ASH] * len(A), A[:, 4], np.full(len(A), 0.8, np.float32), np.zeros(len(A)), anchor_bottom=False))
        return np.concatenate(out) if out else np.zeros((0, STRIDE), np.float32)


def cam0_pos_vfov(cfg):
    return math.radians(cfg["camera"]["vfov_deg"])
