"""Tear gas and the water cannon.

TearGas(seed, origin_xy, target_xy, ...).quads(t, cam_pos, right)
    3-4 canisters launched at scripted times from the police line towards the crowd:
    a flickering spark (kind 38) flies a low arc then sits on the ground, and a cloud of
    low, fast-spreading WHITE-GREY puffs (kind 37) hugs the ground, drifting with the wind
    (-0.5, 0.85) at 1.6 m/s, each cloud living ~4 s.

WaterCannon(pos_xy, yaw, ...).verts()      CRS truck (material 60 body, cab, roof turret, blue strobe bar)
WaterCannon(...).quads(t, cam_pos, right)  jet as a chain of pale billboards (kind 39) along a parabola, 5-9 s
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, MATERIALS, beam, box
from src.core.common import rng
from src.core.ground import ground_height as terrain_height   # the shared rendered ground (src/core/ground.py)
from src.fx.billboards import _quads
from src.press.geom import cat, cylinder, oriented_box, rot_x, rot_z
from src.press.materials import PRESS_MATERIALS as M, KIND_GAS, KIND_SPARK, KIND_JET

EMPTY = np.zeros((0, STRIDE), np.float32)


class TearGas:
    LAUNCHES = (3.2, 7.8, 11.4, 13.0)

    def __init__(self, seed: int, origin_xy, target_xy, launches=LAUNCHES, wind=(-0.5, 0.85), wind_speed: float = 1.6,
                 life: float = 4.0, n_puffs: int = 14, fire_xy=None):
        r = rng(seed, 81)
        w = np.array(wind, np.float64); w /= np.linalg.norm(w) + 1e-9
        self.wind = w * wind_speed
        self.life = life
        self.fire_xy = None if fire_xy is None else np.asarray(fire_xy, np.float64)
        o = np.asarray(origin_xy, np.float64); tg = np.asarray(target_xy, np.float64)
        self.shots = []
        for i, t0 in enumerate(launches):
            # each canister leaves from a slightly different point of the line and lands around the target
            src = o + r.normal(0, 3.0, 2)
            land = tg + r.normal(0, 6.0, 2)
            flight = 1.1 + 0.2 * r.random()
            puffs = np.zeros((n_puffs, 5))
            puffs[:, 0] = r.uniform(0.0, 2.2, n_puffs)                 # birth delay after landing
            puffs[:, 1] = r.uniform(0, 2 * math.pi, n_puffs)            # spread direction
            puffs[:, 2] = r.uniform(3.5, 9.0, n_puffs)                  # initial radial speed (m/s)
            puffs[:, 3] = r.random(n_puffs)                             # seed
            puffs[:, 4] = r.uniform(0.75, 1.25, n_puffs)                # size factor
            self.shots.append(dict(t0=t0, src=src, land=land, flight=flight, puffs=puffs,
                                   zs=float(terrain_height(*src)), zl=float(terrain_height(*land))))

    def _canister_pos(self, sh, u):
        p = sh["src"] * (1 - u) + sh["land"] * u
        z = sh["zs"] * (1 - u) + sh["zl"] * u + 14.0 * 4 * u * (1 - u)   # 14 m apex
        return np.array([p[0], p[1], z])

    def quads(self, t: float, cam_pos, right) -> np.ndarray:
        out = []
        cam_pos = np.asarray(cam_pos, np.float64)
        for sh in self.shots:
            dt = t - sh["t0"]
            if dt < 0 or dt > sh["flight"] + self.life + 2.5:
                continue
            # ---- canister spark: flying, then sputtering on the ground for ~3 s
            if dt < sh["flight"]:
                p = self._canister_pos(sh, dt / sh["flight"])
                I = 1.0
            else:
                p = self._canister_pos(sh, 1.0); p[2] += 0.15
                I = max(0.0, 1.0 - (dt - sh["flight"]) / 3.0) * (0.6 + 0.4 * math.sin(t * 37.0 + sh["t0"]))
            if I > 0.02:
                d = np.linalg.norm(p - cam_pos)
                sz = max(0.6, d * 0.0009)
                out.append(_quads(p[None], np.array([sz]), np.array([sz]), right, [KIND_SPARK], np.array([sh["t0"] % 1.0]),
                                  np.array([I], np.float32), np.zeros(1), anchor_bottom=False))
            # ---- puffs
            age0 = dt - sh["flight"]
            if age0 <= 0:
                continue
            P = sh["puffs"]
            age = age0 - P[:, 0]
            alive = (age > 0) & (age < self.life)
            if not alive.any():
                continue
            age = age[alive]; Pa = P[alive]
            u = age / self.life
            # fast initial spread that decelerates, plus the wind drift
            spread = Pa[:, 2] * 1.8 * (1.0 - np.exp(-age / 1.2))
            px = sh["land"][0] + np.cos(Pa[:, 1]) * spread + self.wind[0] * age
            py = sh["land"][1] + np.sin(Pa[:, 1]) * spread + self.wind[1] * age
            pz = terrain_height(px, py) + 0.1 + 0.25 * age                      # hugging the ground, slow lift
            size = (4.0 + 14.0 * np.sqrt(u)) * Pa[:, 4]                           # 4 -> 18 m
            height = size * (0.45 + 0.2 * u)                                      # flatter than tall
            alpha = np.clip(np.minimum(age / 0.35, 1.0) * (1.0 - u) ** 1.3, 0, 1) * 0.9
            warm = np.zeros(len(px))
            if self.fire_xy is not None:
                dfire = np.hypot(px - self.fire_xy[0], py - self.fire_xy[1])
                warm = np.clip(1.0 - dfire / 60.0, 0, 1)
            C = np.stack([px, py, pz], axis=1)
            out.append(_quads(C, size, height, right, [KIND_GAS] * len(C), Pa[:, 3], alpha.astype(np.float32), warm.astype(np.float32)))
        return np.concatenate(out) if out else EMPTY.copy()

    def lights(self, t: float):
        """Faint cool fill from the dense cloud (optional; keeps the puffs from going pure black at night)."""
        return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)


class WaterCannon:
    """CRS water-cannon truck + jet. `yaw`: heading of the truck (it fires forward)."""

    def __init__(self, pos_xy, yaw: float, seed: float = 0.42, t_on: float = 5.0, t_off: float = 9.0,
                 reach: float = 38.0, ground_z=None):
        self.x, self.y = float(pos_xy[0]), float(pos_xy[1])
        self.z = float(terrain_height(self.x, self.y)) if ground_z is None else float(ground_z)
        self.yaw = yaw
        self.seed = seed
        self.t_on, self.t_off = t_on, t_off
        self.reach = reach

    def verts(self) -> np.ndarray:
        """Dark blue-grey 4-axle body, raised cab, roof turret, blue strobe bar (material 15 reused)."""
        T = M["truck"]
        R = rot_z(self.yaw)
        c = np.array([self.x, self.y, self.z])
        parts = [
            oriented_box(c + (0, 0, 0.55), (8.4, 2.5, 0.3), R, M["scorched"], self.seed),                 # chassis
            oriented_box(c + R @ np.array([-0.9, 0, 1.75]), (6.4, 2.55, 2.1), R, T, self.seed, p1=0.0),  # tank body
            oriented_box(c + R @ np.array([3.05, 0, 1.95]), (2.3, 2.5, 2.5), R, T, self.seed, p1=1.0),   # cab with window band
            oriented_box(c + R @ np.array([3.05, 0, 3.0]), (1.4, 0.5, 0.25), R, MATERIALS["emergency"], self.seed, p0=1.0),  # strobe bar
            oriented_box(c + R @ np.array([4.2, 0, 1.1]), (0.2, 2.6, 1.4), R, M["scorched"], self.seed),   # front grille / dozer plate
            cylinder(*(c + R @ np.array([-0.2, 0, 2.8])), 0.55, 0.5, 0.6, T, self.seed, n=8),             # turret base
        ]
        # turret barrel aimed forward, slightly up
        base = c + R @ np.array([0.0, 0, 3.3])
        tip = c + R @ np.array([1.9, 0, 3.75])
        parts.append(beam(base, tip, 0.26, M["scorched"], self.seed))
        for x in (-2.6, -1.2, 1.6, 3.0):
            for y in (-1.3, 1.3):
                parts.append(cylinder(*(c + R @ np.array([x, y, 0.55])), 0.55, 0.55, 0.35, M["scorched"], self.seed, n=8, R=R @ rot_x(math.pi / 2)))
        return cat(parts)

    def nozzle(self):
        R = rot_z(self.yaw)
        return np.array([self.x, self.y, self.z]) + R @ np.array([1.9, 0, 3.75])

    def active(self, t: float) -> float:
        a = min(max((t - self.t_on) / 0.45, 0.0), 1.0) * min(max((self.t_off - t) / 0.45, 0.0), 1.0)
        return a

    def quads(self, t: float, cam_pos, right, n: int = 64) -> np.ndarray:
        a = self.active(t)
        if a <= 0.0:
            return EMPTY.copy()
        p0 = self.nozzle()
        d = np.array([math.cos(self.yaw), math.sin(self.yaw), 0.0])
        sweep = 0.12 * math.sin(t * 0.9 + self.seed * 7.0)                   # slow lateral sweep of the turret
        d = rot_z(sweep) @ d
        u = np.linspace(0.02, 1.0, n)
        reach = self.reach * (0.6 + 0.4 * a)
        P = p0[None] + d[None] * (u * reach)[:, None]
        P[:, 2] = p0[2] + 3.0 * 4 * u * (1 - u) - 4.2 * u * u                   # low lob, falling to the ground
        gz = terrain_height(P[:, 0], P[:, 1])
        P[:, 2] = np.maximum(P[:, 2], gz + 0.3)
        size = 1.1 + 2.4 * u
        alpha = (1.0 - 0.6 * u) * a
        out = _quads(P, size, size * (1.0 + 0.6 * (1 - u)), right, [KIND_JET] * n, (u * 13.0 + self.seed) % 1.0,
                     alpha.astype(np.float32), u.astype(np.float32), anchor_bottom=False)
        # splash where the jet lands: a couple of wider, flatter quads
        land = P[-1].copy(); land[2] = gz[-1] + 0.2
        splash = _quads(land[None].repeat(2, 0) + np.array([[0, 0, 0], [0, 0, 0.8]]), np.array([5.0, 3.5]), np.array([1.6, 1.4]), right,
                        [KIND_JET, KIND_JET], np.array([0.3, 0.7]), np.array([0.45 * a, 0.3 * a], np.float32), np.array([1.0, 1.0], np.float32))
        return np.concatenate([out, splash])

    def lights(self, t: float):
        """Blue strobe like the convoy vans (kind 1 = blue strobe in the lighting pass)."""
        ph = (t * 1.6 + self.seed * 3.0) % 1.0
        on = 1.0 if (ph < 0.06 or 0.12 < ph < 0.18) else 0.0
        pos = np.array([(self.x, self.y, self.z + 3.4, 16.0)], np.float32)
        col = np.array([(0.25 * 2.5 * on, 0.45 * 2.5 * on, 2.2 * 2.5 * on, 1.0)], np.float32)
        return pos, col
