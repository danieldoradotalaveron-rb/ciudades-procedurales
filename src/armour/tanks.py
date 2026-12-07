"""Procedural 1930s-modern armour, built once in the vehicle's local frame
(x forward, y left, z up, ground at z = 0) from boxes and beams.

  heavy tank   T-35 / Neubaufahrzeug-inspired: long riveted box hull 10 x 3.3 x 2.5 m on two
               tracks, main turret with a long gun, two small sub-turrets, exhaust stacks,
               headlights, insignia plates, antenna
  armoured car 6-wheel APC: hull 6.6 x 2.3 m, small MG turret, headlights, antenna

Materials (G-buffer shader): 73 armour plate (olive-grey, rivet rows), 74 track / wheel
(tread segments animated by p0 = distance travelled), 75 headlight (warm emissive), 76 exhaust
puff, 77 turret ring, 78 insignia placeholder (uv 0..1), 79 antenna."""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, box, beam

MAT_ARMOUR, MAT_TRACK, MAT_HEADLIGHT, MAT_EXHAUST, MAT_RING, MAT_INSIGNIA, MAT_ANTENNA = 73, 74, 75, 76, 77, 78, 79


def _plate(cx, cy, cz, w, h, normal_y, seed):
    """Vertical square plate (insignia) facing +y or -y, uv 0..1."""
    n = 1.0 if normal_y > 0 else -1.0
    hw, hh = w / 2, h / 2
    corners = [(-hw, -hh, 0, 0), (hw, -hh, 1, 0), (hw, hh, 1, 1), (-hw, -hh, 0, 0), (hw, hh, 1, 1), (-hw, hh, 0, 1)]
    out = np.zeros((6, STRIDE), np.float32)
    for k, (dx, dz, u, v) in enumerate(corners):
        out[k] = (cx + dx * n, cy, cz + dz, 0.0, n, 0.0, u, v, MAT_INSIGNIA, seed, 0.0, 0.0)
    return out


class Vehicle:
    """Local-frame geometry with masks for the animated parts."""

    def __init__(self, kind, parts, turret_parts, turret_pivot, headlights, stacks, length, seed):
        self.kind = kind
        hull = np.concatenate(parts).astype(np.float64)
        tur = np.concatenate(turret_parts).astype(np.float64) if turret_parts else np.zeros((0, STRIDE))
        self.verts = np.concatenate([hull, tur])
        self.is_turret = np.zeros(len(self.verts), bool); self.is_turret[len(hull):] = True
        self.is_track = np.rint(self.verts[:, 8]) == MAT_TRACK
        self.is_lamp = (np.rint(self.verts[:, 8]) == MAT_HEADLIGHT) & (self.verts[:, 10] > 2.5)   # turret searchlight
        self.turret_pivot = np.asarray(turret_pivot, np.float64)
        self.headlights = np.asarray(headlights, np.float64)      # (k,3) local
        self.stacks = np.asarray(stacks, np.float64)              # (k,3) local tops of the exhaust stacks
        self.length = length
        self.seed = seed

    def world(self, x, y, z, heading, pitch, turret_angle, travelled, lamp=0.0):
        """Transform to world space. Returns (N, STRIDE) float32."""
        V = self.verts.copy()
        V[self.is_lamp, 11] = lamp                        # searchlight on/off (p1)
        P = V[:, :3]; N = V[:, 3:6]
        # turret traverse about its own vertical axis
        if self.is_turret.any():
            c, s = math.cos(turret_angle), math.sin(turret_angle)
            Rt = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])
            piv = np.array([self.turret_pivot[0], self.turret_pivot[1], 0.0])
            P[self.is_turret] = (P[self.is_turret] - piv) @ Rt.T + piv
            N[self.is_turret] = N[self.is_turret] @ Rt.T
        cp, sp = math.cos(pitch), math.sin(pitch)
        Ry = np.array([[cp, 0, sp], [0, 1.0, 0], [-sp, 0, cp]])
        ch, sh = math.cos(heading), math.sin(heading)
        Rz = np.array([[ch, -sh, 0], [sh, ch, 0], [0, 0, 1.0]])
        R = Rz @ Ry
        P[:] = P @ R.T + np.array([x, y, z])
        N[:] = N @ R.T
        V[self.is_track, 10] = travelled                 # track tread phase
        V[:, 9] = self.seed
        return V.astype(np.float32)

    def world_points(self, pts, x, y, z, heading, pitch):
        cp, sp = math.cos(pitch), math.sin(pitch)
        Ry = np.array([[cp, 0, sp], [0, 1.0, 0], [-sp, 0, cp]])
        ch, sh = math.cos(heading), math.sin(heading)
        Rz = np.array([[ch, -sh, 0], [sh, ch, 0], [0, 0, 1.0]])
        return np.asarray(pts, np.float64) @ (Rz @ Ry).T + np.array([x, y, z])


def heavy_tank(seed=0.37):
    A, Tk = MAT_ARMOUR, MAT_TRACK
    parts = [
        box(0.0, 1.35, 0.0, 10.2, 0.78, 1.15, Tk, seed, p1=1.0),       # tracks (p1 = 1: left)
        box(0.0, -1.35, 0.0, 10.2, 0.78, 1.15, Tk, seed, p1=0.0),
        box(0.0, 0.0, 0.5, 9.6, 2.0, 0.8, A, seed, p0=1.0),           # lower hull between the tracks
        box(0.0, 0.0, 1.15, 10.0, 3.3, 1.35, A, seed, p0=2.0),        # main hull, overhangs the tracks
        box(5.25, 0.0, 1.25, 0.9, 3.0, 0.95, A, seed, p0=2.0),         # glacis block
        box(-0.4, 0.0, 2.5, 5.8, 2.5, 0.5, A, seed, p0=3.0),           # superstructure
        box(3.45, -0.95, 2.5, 1.5, 1.4, 0.82, A, seed, p0=4.0),        # front-right sub-turret
        beam((4.15, -0.95, 2.95), (6.0, -0.95, 3.0), 0.14, A, seed),
        box(-3.45, 0.95, 2.5, 1.5, 1.4, 0.82, A, seed, p0=4.0),        # rear-left sub-turret
        beam((-4.15, 0.95, 2.95), (-6.0, 0.95, 3.0), 0.14, A, seed),
        beam((-4.3, 1.05, 2.5), (-4.3, 1.05, 3.75), 0.3, A, seed),     # exhaust stacks
        beam((-4.3, -1.05, 2.5), (-4.3, -1.05, 3.75), 0.3, A, seed),
        box(5.1, 1.15, 2.0, 0.4, 0.5, 0.5, MAT_HEADLIGHT, seed),       # headlights
        box(5.1, -1.15, 2.0, 0.4, 0.5, 0.5, MAT_HEADLIGHT, seed),
        box(-4.3, 1.05, 3.75, 0.34, 0.34, 0.2, MAT_HEADLIGHT, seed, p0=2.0),   # glowing stack tops
        box(-4.3, -1.05, 3.75, 0.34, 0.34, 0.2, MAT_HEADLIGHT, seed, p0=2.0),
        box(-5.15, 1.0, 2.0, 0.25, 0.3, 0.3, MAT_HEADLIGHT, seed, p0=1.0),  # tail lights (p0 = 1: red, dim)
        box(-5.15, -1.0, 2.0, 0.25, 0.3, 0.3, MAT_HEADLIGHT, seed, p0=1.0),
        _plate(-1.6, 1.66, 2.0, 1.1, 1.1, +1, seed),                   # hull insignia (both sides)
        _plate(-1.6, -1.66, 2.0, 1.1, 1.1, -1, seed),
        box(0.6, 0.0, 3.0, 3.0, 3.0, 0.13, MAT_RING, seed),            # turret ring
    ]
    turret = [
        box(0.6, 0.0, 3.13, 3.0, 2.5, 1.05, A, seed, p0=5.0),          # main turret
        box(2.05, 0.0, 3.35, 0.55, 0.95, 0.7, A, seed, p0=5.0),        # mantlet
        beam((2.1, 0.0, 3.72), (6.9, 0.0, 3.82), 0.30, MAT_ANTENNA, seed, p0=1.0),   # long gun (thin class so it survives the pixel pass)
        box(0.0, 0.62, 4.18, 0.72, 0.72, 0.36, A, seed, p0=6.0),       # commander cupola
        box(0.2, -0.7, 4.18, 0.55, 0.55, 0.5, MAT_HEADLIGHT, seed, p0=3.0),   # turret searchlight (p1 = on)
        _plate(0.6, 1.26, 3.65, 0.7, 0.7, +1, seed),                   # turret insignia
        _plate(0.6, -1.26, 3.65, 0.7, 0.7, -1, seed),
        beam((-0.6, -0.95, 4.18), (-0.95, -1.05, 6.6), 0.07, MAT_ANTENNA, seed),
    ]
    v = Vehicle("tank", parts, turret, (0.6, 0.0), [(5.1, 1.15, 2.25), (5.1, -1.15, 2.25)],
                [(-4.3, 1.05, 3.9), (-4.3, -1.05, 3.9)], 10.2, seed)
    v.lamp_local = np.array([0.2, -0.7, 4.45])         # searchlight position (turret frame)
    return v


def armoured_car(seed=0.61):
    A, Tk = MAT_ARMOUR, MAT_TRACK
    parts = [box(0.0, 0.0, 0.62, 6.6, 2.3, 1.2, A, seed, p0=2.0), box(-0.3, 0.0, 1.82, 5.0, 2.1, 0.7, A, seed, p0=3.0),
             box(3.35, 0.0, 0.75, 0.5, 2.1, 0.9, A, seed, p0=2.0)]
    for wx in (-2.3, 0.0, 2.3):
        parts.append(box(wx, 1.2, 0.0, 1.0, 0.42, 1.0, Tk, seed, p1=1.0))
        parts.append(box(wx, -1.2, 0.0, 1.0, 0.42, 1.0, Tk, seed, p1=0.0))
    parts += [
        box(3.45, 0.85, 1.35, 0.25, 0.3, 0.3, MAT_HEADLIGHT, seed), box(3.45, -0.85, 1.35, 0.25, 0.3, 0.3, MAT_HEADLIGHT, seed),
        box(-3.35, 0.8, 1.3, 0.2, 0.25, 0.25, MAT_HEADLIGHT, seed, p0=1.0), box(-3.35, -0.8, 1.3, 0.2, 0.25, 0.25, MAT_HEADLIGHT, seed, p0=1.0),
        _plate(-1.2, 1.16, 1.35, 0.8, 0.8, +1, seed), _plate(-1.2, -1.16, 1.35, 0.8, 0.8, -1, seed),
        beam((-3.0, 1.0, 1.8), (-3.0, 1.0, 2.45), 0.2, A, seed),
        box(0.4, 0.0, 2.52, 1.4, 1.4, 0.1, MAT_RING, seed),
    ]
    turret = [box(0.4, 0.0, 2.62, 1.3, 1.3, 0.55, A, seed, p0=5.0), beam((1.0, 0.0, 2.9), (2.7, 0.0, 2.95), 0.1, A, seed),
              beam((-1.8, 0.75, 2.5), (-2.0, 0.85, 4.7), 0.06, MAT_ANTENNA, seed)]
    return Vehicle("apc", parts, turret, (0.4, 0.0), [(3.45, 0.85, 1.5), (3.45, -0.85, 1.5)], [(-3.0, 1.0, 2.45)], 6.6, seed)
