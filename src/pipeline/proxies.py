"""Blocking proxies: simple shapes standing in for scene elements while the key-fit optimiser (K1) searches the
layout - a crowd mass, a smoke column, a tower, a heap of debris - drawn in the clay with their class.

    {"class": "smoke", "shape": "cone", "x": 120.0, "y": -40.0, "radius_m": 30, "top_radius_m": 70, "height_m": 160}
    {"class": "people", "shape": "box", "x": .., "y": .., "w_m": 60, "d_m": 25, "h_m": 2.0, "yaw_deg": 30}

shape: box | cylinder | cone; class: landmark, people, smoke, detail, building, vehicle (an aircraft or a vehicle
silhouette). z defaults to the rendered ground; "z" sets it absolutely and "lift_m" raises it (a plane in the sky).
"""
from __future__ import annotations

import math

import numpy as np

from src.pipeline.classes import PROXY_MATERIALS

STRIDE = 12


def _tri_soup(P, F, mat):
    V = np.zeros((len(F) * 3, STRIDE), np.float32)
    tri = P[np.asarray(F).reshape(-1)]
    n = np.cross(tri[1::3] - tri[0::3], tri[2::3] - tri[0::3])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
    V[:, 0:3] = tri
    V[:, 3:6] = np.repeat(n, 3, axis=0)
    V[:, 6] = tri[:, 0] + tri[:, 1]
    V[:, 7] = tri[:, 2]
    V[:, 8] = mat
    return V


def _box(w, d, h):
    P = np.array([[sx * w / 2, sy * d / 2, sz * h] for sz in (0, 1) for sy in (-1, 1) for sx in (-1, 1)], np.float64)
    F = [(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4), (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6),
         (1, 3, 5), (3, 7, 5)]
    return P, F


def _cylinder(r0, r1, h, n=16):
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    P = np.concatenate([np.c_[r0 * np.cos(a), r0 * np.sin(a), np.zeros(n)], np.c_[r1 * np.cos(a), r1 * np.sin(a), np.full(n, h)],
                        [[0, 0, 0], [0, 0, h]]])
    F = []
    for i in range(n):
        j = (i + 1) % n
        F += [(i, j, n + j), (i, n + j, n + i), (2 * n, j, i), (2 * n + 1, n + i, n + j)]
    return P, F


def proxy_verts(proxies) -> np.ndarray:
    from src.core.ground import ground_height
    parts = []
    for p in proxies:
        shape = p.get("shape", "box")
        if shape == "box":
            P, F = _box(float(p.get("w_m", 10)), float(p.get("d_m", 10)), float(p.get("h_m", 10)))
        else:
            r0 = float(p.get("radius_m", 10))
            P, F = _cylinder(r0, float(p.get("top_radius_m", r0 if shape == "cylinder" else r0 * 0.3)), float(p.get("height_m", 50)))
        yaw = math.radians(float(p.get("yaw_deg", 0.0)))
        R = np.array([[math.cos(yaw), -math.sin(yaw), 0], [math.sin(yaw), math.cos(yaw), 0], [0, 0, 1]])
        z = float(p["z"]) if "z" in p else float(ground_height(p["x"], p["y"]))
        P = P @ R.T + np.array([p["x"], p["y"], z + float(p.get("lift_m", 0.0))])
        parts.append(_tri_soup(P, F, PROXY_MATERIALS[p.get("class", "detail")]))
    return np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)
