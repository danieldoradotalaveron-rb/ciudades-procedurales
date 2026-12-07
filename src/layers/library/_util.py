"""Shared helpers of the library layers C7 (paper_drift, bird_flock, cable_sparks). Pure numpy, no GL, no place names.

A layer block describes positions in one of two ways, both resolved here to world coordinates:
    "xy": [x, y]                       a world point (the scene resolver turns {"xy": {"place": {...}}} into this)
    "fwd_m": 120, "lat_m": -30         metres ahead of / right of the camera at t = 0 (horizontal), like dust_motes
Heights are metres above the relief ("h_m")."""
from __future__ import annotations

import math

import numpy as np

LOOP_S = 15.0
STRIDE = 12


def ground_z(x, y) -> np.ndarray:
    """Relief height at world points (0 without a scene context, e.g. in unit tests)."""
    x = np.atleast_1d(np.asarray(x, np.float64)); y = np.atleast_1d(np.asarray(y, np.float64))
    try:
        from src.core.common import terrain_height
        return np.array([float(terrain_height(a, b)) for a, b in zip(x, y)])
    except Exception:
        return np.zeros(len(x))


def _unit_h(v):
    h = np.array([v[0], v[1], 0.0], np.float64)
    return h / (np.linalg.norm(h) + 1e-9)


def cam_basis(fc):
    """(origin xy, horizontal forward, horizontal right) of the camera at t = 0."""
    return np.asarray(fc.cam0["pos"], np.float64)[:2], _unit_h(fc.fwd0)[:2], _unit_h(fc.right0)[:2]


def anchor_xy(fc, spec: dict) -> np.ndarray:
    """World (x, y) of a position spec: "xy" or "fwd_m" / "lat_m"."""
    if spec.get("xy") is not None:
        return np.asarray(spec["xy"], np.float64)[:2]
    o, f, r = cam_basis(fc)
    return o + f * float(spec.get("fwd_m", 150.0)) + r * float(spec.get("lat_m", 0.0))


def wind_vector(fc, wind_deg: float) -> np.ndarray:
    """Unit ground vector of a wind direction given relative to the camera: 0 = to screen right, 90 = away."""
    _, f, r = cam_basis(fc)
    a = math.radians(wind_deg)
    return r * math.cos(a) + f * math.sin(a)


def px_per_m_at(fc, depth) -> np.ndarray:
    """Art pixels covered by one metre at `depth` metres (vertical field of view of the film camera)."""
    o = fc.cfg.get("output", {})
    h_art = float(o.get("height", 1920)) / max(1, int(o.get("pixel_scale", 1)))
    vfov = float(fc.cam0.get("vfov", math.radians(30.0)))
    return h_art / (2.0 * np.maximum(depth, 1.0) * math.tan(vfov / 2.0))


def legible_size(fc, size_m, depth, min_px=3.0, max_scale=6.0):
    """Sizes raised so the object spans >= min_px art pixels at its depth (capped at max_scale x its size)."""
    need = float(min_px) / px_per_m_at(fc, depth)
    return np.minimum(np.maximum(size_m, need), size_m * max_scale)


def as_times(v) -> list[float]:
    if v is None:
        return []
    if isinstance(v, (int, float)):
        return [float(v)]
    return [float(x) for x in v]


def loop_dt(t, t0):
    """Seconds since t0 on the 15 s loop, in [0, 15): events wrap, so the seam is continuous by construction."""
    return (np.asarray(t, np.float64) - t0) % LOOP_S


def expect(block, key, kind, lo=None, hi=None, optional=True):
    """Validation helper: raises ValueError naming the key."""
    if key not in block:
        if optional:
            return
        raise ValueError(f"missing {key!r}")
    v = block[key]
    if kind == "num":
        ok = isinstance(v, (int, float)) and not isinstance(v, bool)
    elif kind == "int":
        ok = isinstance(v, int) and not isinstance(v, bool)
    elif kind == "pair":
        ok = isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v) and v[0] <= v[1]
    elif kind == "list":
        ok = isinstance(v, (list, tuple))
    elif kind == "str":
        ok = isinstance(v, str)
    else:
        ok = True
    if not ok:
        raise ValueError(f"{key!r} must be a {kind}, got {v!r}")
    if kind in ("num", "int") and ((lo is not None and v < lo) or (hi is not None and v > hi)):
        raise ValueError(f"{key!r}={v} outside [{lo}, {hi}]")
