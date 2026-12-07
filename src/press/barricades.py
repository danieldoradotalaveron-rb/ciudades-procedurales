"""Burning street barricades of the Paris riots: overturned green wheelie bins, bistro
chairs and tables, red/white construction barriers, a heap of e-scooters and bikes, a
burnt-out car shell, scattered cobblestones, with flame + wisp billboards on top.

    barricade_verts(pos_xy, yaw, size, seed)         -> static vertex array
    barricade_fx(pos_xy, t, right, size, seed)       -> flame/wisp quads (kinds 30/31, billboards.py format)
    barricade_light(pos_xy, t, size, seed)           -> (pos[1,4], col[1,4]) fire point light

`yaw` is the direction of the street (the heap is long across it), `size` ~ 1 is an 8 m heap.
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import MATERIALS, beam, box
from src.core.common import rng
from src.core.ground import ground_height as terrain_height   # the shared rendered ground (src/core/ground.py)
from src.fx.billboards import _quads, KIND_FLAME, KIND_WISP
from src.press.geom import cat, cylinder, oriented_box, rot_x, rot_y, rot_z
from src.press.materials import PRESS_MATERIALS as M


def _bin(cx, cy, z, r, scorch, lying=True):
    """Paris wheelie bin 1.2 x 0.8 x 1.2 m (dark green plastic), overturned or tilted."""
    yaw = r.uniform(0, 2 * math.pi)
    if lying:
        roll = math.pi / 2 * r.choice([-1, 1])
        R = rot_z(yaw) @ rot_x(roll)
        c = (cx, cy, z + 0.40)
    else:
        R = rot_z(yaw) @ rot_x(r.normal(0, 0.18)) @ rot_y(r.normal(0, 0.18))
        c = (cx, cy, z + 0.60)
    body = oriented_box(c, (0.8, 0.78, 1.2), R, M["bin"], r.random(), p1=scorch)
    lid = oriented_box(np.asarray(c) + R @ np.array([0, 0, 0.64]), (0.86, 0.84, 0.08), R, M["bin"], r.random(), p1=scorch)
    wheels = cat([cylinder(*(np.asarray(c) + R @ np.array([-0.46, sy * 0.36, -0.58])), 0.09, 0.09, 0.05, M["scorched"], 0.1, n=6, R=R @ rot_x(math.pi / 2))
                  for sy in (-1, 1)])
    return cat([body, lid, wheels])


def _chair(cx, cy, z, r, fallen):
    yaw = r.uniform(0, 2 * math.pi)
    R = rot_z(yaw) @ (rot_x(math.pi / 2 * r.choice([-1, 1])) if fallen else np.eye(3))
    c0 = np.array([cx, cy, z + (0.22 if fallen else 0.0)])
    parts = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            a = c0 + R @ np.array([sx * 0.18, sy * 0.18, 0.0]); b = c0 + R @ np.array([sx * 0.18, sy * 0.18, 0.45])
            parts.append(beam(a, b, 0.035, M["scorched"], 0.2))
    parts.append(oriented_box(c0 + R @ np.array([0, 0, 0.46]), (0.42, 0.42, 0.04), R, M["scorched"], 0.2))
    back_a = c0 + R @ np.array([-0.18, 0, 0.48]); back_b = c0 + R @ np.array([-0.2, 0, 0.9])
    parts.append(beam(back_a, back_b, 0.04, M["scorched"], 0.2))
    parts.append(oriented_box(c0 + R @ np.array([-0.2, 0, 0.82]), (0.04, 0.40, 0.16), R, M["scorched"], 0.2))
    return cat(parts)


def _table(cx, cy, z, r):
    yaw = r.uniform(0, 2 * math.pi)
    fallen = r.random() < 0.6
    R = rot_z(yaw) @ (rot_y(math.pi / 2) if fallen else np.eye(3))
    c0 = np.array([cx, cy, z + (0.3 if fallen else 0.0)])
    leg = beam(c0, c0 + R @ np.array([0, 0, 0.7]), 0.06, M["scorched"], 0.3)
    foot = cylinder(*c0, 0.25, 0.25, 0.03, M["scorched"], 0.3, n=8, R=R)
    top = cylinder(*(c0 + R @ np.array([0, 0, 0.7])), 0.32, 0.32, 0.03, M["scorched"], 0.3, n=10, R=R)
    return cat([leg, foot, top])


def _barrier(cx, cy, z, r, yaw):
    """Red/white striped construction barrier (2.0 x 1.0 m panel on two feet)."""
    tilt = r.normal(0, 0.12)
    R = rot_z(yaw) @ rot_x(tilt)
    fallen = r.random() < 0.3
    if fallen:
        R = rot_z(yaw) @ rot_x(math.pi / 2 * 0.92)
        c = np.array([cx, cy, z + 0.12])
    else:
        c = np.array([cx, cy, z + 0.55])
    panel = oriented_box(c, (2.0, 0.05, 0.75), R, M["barrier"], r.random())
    feet = cat([oriented_box(c + R @ np.array([sx * 0.9, 0, -0.45]), (0.08, 0.6, 0.2), R, M["scorched"], 0.4) for sx in (-1, 1)])
    return cat([panel, feet])


def _scooter(cx, cy, z, r):
    """E-scooter / bike thrown on the heap: thin beams."""
    yaw = r.uniform(0, 2 * math.pi)
    R = rot_z(yaw) @ rot_x(r.uniform(1.2, 1.8)) @ rot_y(r.normal(0, 0.4))
    c = np.array([cx, cy, z + r.uniform(0.15, 0.8)])
    deck_a = c + R @ np.array([-0.5, 0, 0]); deck_b = c + R @ np.array([0.5, 0, 0])
    stem_b = c + R @ np.array([0.55, 0, 1.0])
    parts = [beam(deck_a, deck_b, 0.09, M["scorched"], 0.5), beam(deck_b, stem_b, 0.045, M["scorched"], 0.5),
             beam(stem_b + R @ np.array([0, -0.25, 0]), stem_b + R @ np.array([0, 0.25, 0]), 0.035, M["scorched"], 0.5)]
    for sx in (-1, 1):
        parts.append(cylinder(*(c + R @ np.array([sx * 0.5, 0, 0])), 0.12, 0.12, 0.05, M["scorched"], 0.5, n=8, R=R @ rot_x(math.pi / 2)))
    return cat(parts)


def _car_shell(cx, cy, z, r, yaw):
    """Burnt-out car: collapsed body, cabin frame, no glass, flat tyres."""
    R = rot_z(yaw)
    c = np.array([cx, cy, z])
    body = oriented_box(c + (0, 0, 0.45), (4.1, 1.75, 0.55), R, M["scorched"], r.random(), p1=1.0)
    cabin = cat([
        oriented_box(c + R @ np.array([-0.3, 0, 1.33]), (2.0, 1.55, 0.08), R, M["scorched"], 0.6, p1=1.0),     # sagging roof
        *[beam(c + R @ np.array([x, y, 0.72]), c + R @ np.array([x * 0.85, y * 0.95, 1.30]), 0.08, M["scorched"], 0.6, p1=1.0)
          for x in (-1.25, 0.7) for y in (-0.72, 0.72)],
    ])
    wheels = cat([cylinder(*(c + R @ np.array([x, y, 0.22])), 0.28, 0.28, 0.2, M["scorched"], 0.6, n=8, R=R @ rot_x(math.pi / 2), p1=1.0)
                  for x in (-1.35, 1.35) for y in (-0.95, 0.75)])
    return cat([body, cabin, wheels])


def _cobbles(cx, cy, z, r, n, spread):
    parts = []
    for _ in range(n):
        ang = r.uniform(0, 2 * math.pi); d = spread * math.sqrt(r.random())
        parts.append(box(cx + math.cos(ang) * d, cy + math.sin(ang) * d, z, 0.13, 0.11, 0.10, MATERIALS["barricade"], r.random(), rot=r.uniform(0, 3.14)))
    return cat(parts)


# --------------------------------------------------------------------------- public API
def barricade_verts(pos_xy, yaw: float, size: float = 1.0, seed: int = 0, ground_z=None, with_car: bool | None = None) -> np.ndarray:
    """Heap across a street. `yaw` = street direction; the heap is `8*size` m long and ~3 m deep."""
    r = rng(seed, 71)
    cx, cy = pos_xy
    z = float(terrain_height(cx, cy)) if ground_z is None else float(ground_z)
    L = 8.0 * size
    ux, uy = math.cos(yaw), math.sin(yaw)              # along the street
    nx, ny = -uy, ux                                   # across the street: the heap runs along n
    def at(a, b):                                     # a: across (-L/2..L/2), b: along (depth)
        return cx + nx * a + ux * b, cy + ny * a + uy * b
    parts = []
    with_car = (r.random() < 0.6) if with_car is None else with_car
    if with_car:
        x, y = at(r.uniform(-0.3, 0.3) * L, r.uniform(-1.0, 1.0))
        parts.append(_car_shell(x, y, z, r, yaw + math.pi / 2 + r.normal(0, 0.25)))
    n_bins = int(round(r.integers(4, 7) * size))
    for i in range(n_bins):
        x, y = at(r.uniform(-0.5, 0.5) * L, r.normal(0, 0.8))
        parts.append(_bin(x, y, z, r, scorch=float(r.random() < 0.5) * r.uniform(0.4, 1.0), lying=r.random() < 0.7))
    for i in range(int(r.integers(2, 4))):
        x, y = at(r.uniform(-0.5, 0.5) * L, r.normal(0, 1.2))
        parts.append(_barrier(x, y, z, r, yaw + math.pi / 2 + r.normal(0, 0.3)))
    for i in range(int(r.integers(4, 8))):
        x, y = at(r.uniform(-0.55, 0.55) * L, r.normal(0, 1.4))
        parts.append(_chair(x, y, z, r, fallen=r.random() < 0.6))
    for i in range(int(r.integers(1, 3))):
        x, y = at(r.uniform(-0.5, 0.5) * L, r.normal(0, 1.2))
        parts.append(_table(x, y, z, r))
    for i in range(int(r.integers(3, 6))):
        x, y = at(r.uniform(-0.4, 0.4) * L, r.normal(0, 0.7))
        parts.append(_scooter(x, y, z, r))
    # a core of dark rubble so the heap reads as one mass (material 13 'barricade')
    for i in range(int(r.integers(5, 9))):
        x, y = at(r.uniform(-0.45, 0.45) * L, r.normal(0, 0.6))
        parts.append(box(x, y, z, r.uniform(0.8, 1.6), r.uniform(0.6, 1.1), r.uniform(0.5, 1.1), MATERIALS["barricade"], r.random(), rot=r.uniform(0, 3.14)))
    parts.append(_cobbles(cx, cy, z, r, int(28 * size), 6.0 * size))
    return cat(parts)


def barricade_fx(pos_xy, t: float, right, size: float = 1.0, seed: int = 0, ground_z=None, intensity: float = 1.0) -> np.ndarray:
    """Flame + wisp billboards over the heap, in the `src.fx.billboards` quad format."""
    r = rng(seed, 72)
    cx, cy = pos_xy
    z = float(terrain_height(cx, cy)) if ground_z is None else float(ground_z)
    sd = float(r.random())
    rad = 2.4 * size
    hgt = 5.0 * size
    I = intensity * (0.85 + 0.15 * math.sin(t * 2.3 + sd * 20.0))
    c = np.array([[cx, cy, z + 0.6]], np.float32)
    flame = _quads(c, np.array([rad * 2.3]), np.array([hgt * (0.9 + 0.1 * math.sin(t * 2.0 + sd * 20))]), right,
                   [KIND_FLAME], np.array([sd]), np.array([I]), np.array([rad]))
    cw = c.copy(); cw[:, 2] += hgt * 0.55
    wisp = _quads(cw, np.array([rad * 3.2]), np.array([hgt * 2.6]), right, [KIND_WISP], np.array([sd]), np.array([I]), np.array([rad]))
    return np.concatenate([flame, wisp])


def barricade_light(pos_xy, t: float, size: float = 1.0, seed: int = 0, ground_z=None, intensity: float = 1.0):
    """Warm point light (fire kind 0) in the lighting-pass format: pos (x,y,z,range), col (rgb*I, kind)."""
    r = rng(seed, 72)
    cx, cy = pos_xy
    z = float(terrain_height(cx, cy)) if ground_z is None else float(ground_z)
    sd = float(r.random())
    fl = 0.8 + 0.2 * math.sin(t * 7.0 + sd * 30.0) * math.sin(t * 3.1 + sd * 9.0)
    I = intensity * fl * 1.3
    pos = np.array([(cx, cy, z + 2.0 * size, 5.5 * size)], np.float32)
    col = np.array([(1.0 * I, 0.52 * I, 0.18 * I, 0.0)], np.float32)
    return pos, col
