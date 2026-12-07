"""Rave crowd: dancers bouncing at 128 BPM around the sound system, and dogs.

128 BPM = 32 beats in 15 s exactly, so every beat-locked motion closes with the loop:
    beat phase  = (t * 128/60 + offset) mod 1
Every other motion (drift, walkers, dog circuits, tail wag) uses frequencies that are
integer multiples of 1/15 Hz.

Billboards (camera-facing quads, uv in metres like the person material 9):
    mat 80 dancer  quad 1.0 x 2.4 m  p0 = beat phase (+1 while airborne)  p1 = variant
                   variant 0 bob / arms down, 1 arms up (held), 2 arms pumping, 3 jumper
    mat 81 dog     quad 0.9 x 0.6 m  p0 = run phase (legs + tail wag)      p1 = facing (+1 / -1)

`vertices(t, cam_right, cam_fwd)` -> (N, 12) float32 in the shared STRIDE-12 layout.
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE
from src.core.common import rng
from .placement import ground_height

MAT_DANCER, MAT_DOG = 80, 81
BPM = 128.0
BEAT_HZ = BPM / 60.0                   # 2.1333... = 32/15 Hz
FILM_S = 15.0
TWO_PI = 2.0 * math.pi


def beat_phase(t, offset=0.0):
    return (t * BEAT_HZ + offset) % 1.0


def beat_index(t):
    return math.floor(t * BEAT_HZ)


def _quads(cx, cy, cz, w, h, right, fwd, mat, seed, p0, p1):
    """Bottom-anchored camera-facing quads. uv = metres (0..w, 0..h)."""
    n = len(cx)
    V = np.zeros((n, 6, STRIDE), np.float32)
    corners = [(-0.5, 0.0, 0.0, 0.0), (0.5, 0.0, 1.0, 0.0), (0.5, 1.0, 1.0, 1.0), (-0.5, 0.0, 0.0, 0.0), (0.5, 1.0, 1.0, 1.0), (-0.5, 1.0, 0.0, 1.0)]
    for k, (ex, ez, u, v) in enumerate(corners):
        V[:, k, 0] = cx + right[0] * ex * w
        V[:, k, 1] = cy + right[1] * ex * w
        V[:, k, 2] = cz + ez * h
        V[:, k, 6] = u * w; V[:, k, 7] = v * h
    V[:, :, 3] = -fwd[0]; V[:, :, 4] = -fwd[1]; V[:, :, 5] = 0.0
    V[:, :, 8] = mat
    V[:, :, 9] = np.asarray(seed, np.float32)[:, None]
    V[:, :, 10] = np.asarray(p0, np.float32)[:, None]
    V[:, :, 11] = np.asarray(p1, np.float32)[:, None]
    return V.reshape(-1, STRIDE)


class RaveCrowd:
    DANCER_W, DANCER_H = 1.0, 2.4
    DOG_W, DOG_H = 0.9, 0.6

    def __init__(self, cfg, centre, seed=None, n_dancers=None, n_dogs=None, r_in=5.0, r_out=22.0):
        rc = cfg.get("rave", {})
        seed = cfg["seed"] if seed is None else seed
        n = int(rc.get("dancers", 420) if n_dancers is None else n_dancers)
        nd = int(rc.get("dogs", 22) if n_dogs is None else n_dogs)
        r_out = float(rc.get("floor_m", r_out))                 # dance-floor radius (config rave.floor_m)
        r_in = min(r_in, r_out * 0.3)
        self.centre = np.array([centre[0], centre[1]], np.float64)
        r = rng(seed, 83, 1)
        # ---------------------------------------------------------------- dancers: dense ring
        # radial density peaks near the inner edge (the front of the sound system) and thins outwards
        u = r.beta(1.6, 2.4, n)
        rad = r_in + (r_out - r_in) * u
        ang = r.uniform(0, TWO_PI, n)
        # a few clumps (friend groups) on the outer edge
        clump = r.random(n) < 0.18
        ang[clump] = (r.choice([0.3, 1.9, 3.3, 4.6, 5.6], clump.sum()) + r.normal(0, 0.18, clump.sum()))
        rad[clump] = r.uniform(r_out - 3.0, r_out + 3.0, clump.sum())
        self.x0 = self.centre[0] + np.cos(ang) * rad
        self.y0 = self.centre[1] + np.sin(ang) * rad
        self.beat_off = r.random(n)
        self.amp = r.uniform(0.15, 0.35, n)
        self.variant = r.choice([0, 1, 2, 3], n, p=[0.34, 0.18, 0.30, 0.18]).astype(np.float32)
        self.jump_h = r.uniform(0.40, 0.60, n)
        self.seed = r.random(n)
        # slow drift (closed, k/15 Hz) and the walkers (closed ellipses, period 15 s)
        self.drift_k = r.choice([1, 2], n)
        self.drift_ph = r.uniform(0, TWO_PI, (n, 2))
        self.drift_amp = r.uniform(0.15, 0.35, n)
        self.walker = r.random(n) < 0.045
        nw = self.walker.sum()
        self.walk_a = r.uniform(3.0, 5.5, nw); self.walk_b = r.uniform(1.5, 3.0, nw)
        self.walk_rot = r.uniform(0, TWO_PI, nw); self.walk_ph = r.uniform(0, TWO_PI, nw)
        self.walk_dir = r.choice([-1.0, 1.0], nw)
        self.z0 = ground_height(self.x0, self.y0)             # the rendered park cap, not the terrain model
        # ---------------------------------------------------------------- dogs: fast closed circuits
        self.nd = nd
        kind = r.random(nd) < 0.6                       # True: loops between the legs; False: along the edge
        self.dog_kind = kind
        a_d = r.uniform(0, TWO_PI, nd); r_d = r.uniform(7, 14, nd)
        self.dog_cx = np.where(kind, self.centre[0] + np.cos(a_d) * r_d, self.centre[0])
        self.dog_cy = np.where(kind, self.centre[1] + np.sin(a_d) * r_d, self.centre[1])
        # inner loops: radius 3..7 m, k turns per 15 s -> speed 2*pi*r*k/15 (2..4 m/s)
        self.dog_r = np.where(kind, r.uniform(3.0, 7.0, nd), r_out - r.uniform(0.5, 3.0, nd))
        k_turns = np.where(self.dog_r < 5.0, 2, 1)
        self.dog_k = np.where(kind, k_turns, 1).astype(np.float64)
        self.dog_dir = r.choice([-1.0, 1.0], nd)
        self.dog_ph = r.uniform(0, TWO_PI, nd)
        # edge dogs: sinusoidal arc back-and-forth (angular amplitude A -> peak speed A*2*pi/15*r)
        self.dog_arcA = r.uniform(0.38, 0.50, nd)
        self.dog_seed = r.random(nd)                     # the shader derives size / coat from it

    # ------------------------------------------------------------------ positions
    def dancer_positions(self, t):
        """x, y (ground) and z (ground + bounce) for every dancer, plus p0 phase, p1 variant."""
        n = len(self.x0)
        w = TWO_PI * t / FILM_S
        x = self.x0 + self.drift_amp * np.sin(w * self.drift_k + self.drift_ph[:, 0])
        y = self.y0 + self.drift_amp * np.cos(w * self.drift_k + self.drift_ph[:, 1])
        if self.walker.any():
            i = np.where(self.walker)[0]
            th = self.walk_dir * w + self.walk_ph
            ex = self.walk_a * np.cos(th); ey = self.walk_b * np.sin(th)
            c, s = np.cos(self.walk_rot), np.sin(self.walk_rot)
            x[i] = self.x0[i] + ex * c - ey * s
            y[i] = self.y0[i] + ex * s + ey * c
        ph = (t * BEAT_HZ + self.beat_off) % 1.0
        # bounce: down on the beat, up between beats
        bob = self.amp * 0.5 * (1.0 - np.cos(TWO_PI * ph))
        # jumpers leave the ground on the drop section (beats 16..24 -> 7.5..11.25 s) and on beat 30..32
        b = (t * BEAT_HZ) % 32.0
        drop = (16.0 <= b < 24.0) or (b >= 30.0)
        air = np.zeros(n, bool)
        z = bob.copy()
        if drop:
            j = self.variant == 3
            pj = np.clip(ph / 0.62, 0.0, 1.0)
            jump = 4.0 * self.jump_h * pj * (1.0 - pj)
            air = j & (ph < 0.62)
            z = np.where(j, jump, bob)
        p0 = ph + air.astype(np.float32)
        return x, y, self.z0 + z, p0.astype(np.float32), self.variant

    def dog_positions(self, t):
        w = TWO_PI * t / FILM_S
        th_loop = self.dog_dir * w * self.dog_k + self.dog_ph
        th_edge = self.dog_ph + self.dog_arcA * np.sin(w + self.dog_seed * TWO_PI)
        th = np.where(self.dog_kind, th_loop, th_edge)
        x = self.dog_cx + np.cos(th) * self.dog_r
        y = self.dog_cy + np.sin(th) * self.dog_r
        # velocity (for facing + run phase) by analytic derivative
        dth = np.where(self.dog_kind, self.dog_dir * self.dog_k * TWO_PI / FILM_S,
                       self.dog_arcA * np.cos(w + self.dog_seed * TWO_PI) * TWO_PI / FILM_S)
        vx = -np.sin(th) * self.dog_r * dth; vy = np.cos(th) * self.dog_r * dth
        return x, y, vx, vy

    # ------------------------------------------------------------------ per frame
    def vertices(self, t, cam_right, cam_fwd):
        x, y, z, p0, p1 = self.dancer_positions(t)
        out = [_quads(x, y, z, self.DANCER_W, self.DANCER_H, cam_right, cam_fwd, MAT_DANCER, self.seed, p0, p1)]
        if self.nd:
            dx, dy, vx, vy = self.dog_positions(t)
            dz = ground_height(dx, dy)
            facing = np.where(vx * cam_right[0] + vy * cam_right[1] >= 0.0, 1.0, -1.0)
            # run cycle 3 strides/s (= 45 cycles per loop, closes); tail wag is derived in the shader
            run = (t * 3.0 + self.dog_seed * 7.0) % 1.0
            out.append(_quads(dx, dy, dz, self.DOG_W, self.DOG_H, cam_right, cam_fwd, MAT_DOG, self.dog_seed, run, facing))
        return np.concatenate(out).astype(np.float32)

    def describe(self):
        n = len(self.x0)
        print(f"[rave] {n} dancers ({int(self.walker.sum())} walking, {(self.variant==3).sum()} jumpers), {self.nd} dogs; "
              f"ring r={np.hypot(self.x0-self.centre[0], self.y0-self.centre[1]).min():.1f}..{np.hypot(self.x0-self.centre[0], self.y0-self.centre[1]).max():.1f} m")
        dx, dy, vx, vy = self.dog_positions(0.0)
        sp = np.hypot(vx, vy)
        print(f"[rave] dog speeds at t=0: {sp.min():.1f}..{sp.max():.1f} m/s (edge dogs peak at {(self.dog_arcA*TWO_PI/FILM_S*self.dog_r)[~self.dog_kind].max():.1f} m/s)")
