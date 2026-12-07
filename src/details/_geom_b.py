"""Private geometry and parameter helpers shared by the C1b generators (tubes, ribbons, flat blobs, transforms).

Underscore-prefixed, so the registry does not treat it as a generator. numpy + ``base`` only; metres, Z up.
"""

from __future__ import annotations

import dataclasses
import math
from typing import Any, Mapping, Sequence

import numpy as np

from src.procgen.mesh import Mesh, make_mesh

from .base import ground_at_zero


# ------------------------------------------------------------------------------------------------ parameters
def need(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(msg)


def in_range(name: str, v: float, lo: float, hi: float) -> float:
    need(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi,
         f"{name} must be a number in [{lo}, {hi}], got {v!r}")
    return float(v)


def in_int(name: str, v: int, lo: int, hi: int) -> int:
    need(isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi, f"{name} must be an int in [{lo}, {hi}], got {v!r}")
    return int(v)


def one_of(name: str, v: Any, options: Sequence[Any]) -> Any:
    need(v in options, f"{name} must be one of {list(options)}, got {v!r}")
    return v


def parse(cls: type, d: Mapping[str, Any]) -> Any:
    """Build a frozen dataclass from a dict: unknown keys rejected, keys starting with ``_`` ignored, lists -> tuples."""
    need(isinstance(d, Mapping), "params must be a mapping")
    names = {f.name for f in dataclasses.fields(cls)}
    unknown = sorted(k for k in d if not str(k).startswith("_") and k not in names)
    need(not unknown, f"unknown parameter(s) {unknown}; valid: {sorted(names)}")
    kw = {k: (tuple(v) if isinstance(v, list) else v) for k, v in d.items() if k in names}
    return cls(**kw)


# ------------------------------------------------------------------------------------------------ transforms
def rotation(rx: float = 0.0, ry: float = 0.0, rz: float = 0.0) -> np.ndarray:
    """Rotation matrix (degrees): about X, then Y, then Z."""
    a, b, c = (math.radians(v) for v in (rx, ry, rz))
    ca, sa, cb, sb, cc, sc = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(c), math.sin(c)
    rxm = np.array([[1, 0, 0], [0, ca, -sa], [0, sa, ca]])
    rym = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
    rzm = np.array([[cc, -sc, 0], [sc, cc, 0], [0, 0, 1]])
    return rzm @ rym @ rxm


def xform(meshes: Sequence[Mesh], rot: np.ndarray, offset: Sequence[float] = (0, 0, 0)) -> list[Mesh]:
    off = np.asarray(offset, dtype=np.float64)
    return [make_mesh(m.positions.astype(np.float64) @ rot.T + off, m.faces, m.material) for m in meshes]


def settle(meshes: Sequence[Mesh], rot: np.ndarray, x: float, y: float) -> list[Mesh]:
    """Rotate an object, drop it so it rests on z = 0 and place its origin at (x, y)."""
    return xform(ground_at_zero(xform(meshes, rot)), np.eye(3), (x, y, 0.0))


# ------------------------------------------------------------------------------------------------ surfaces
def tube(points: np.ndarray, radii: float | Sequence[float], sides: int = 6, material: str = "metal_burnt",
         caps: bool = True) -> Mesh:
    """Tube along a polyline, parallel-transport frames, optional per-point radii."""
    p = np.asarray(points, dtype=np.float64)
    n, k = len(p), max(3, int(sides))
    need(n >= 2, "tube needs at least 2 points")
    r = np.broadcast_to(np.asarray(radii, dtype=np.float64), (n,)).copy()
    t = np.gradient(p, axis=0) if n > 2 else np.vstack([p[1] - p[0]] * 2)
    ln = np.linalg.norm(t, axis=1, keepdims=True)
    t = t / np.where(ln < 1e-9, 1.0, ln)
    ref = np.array([0.0, 0.0, 1.0]) if abs(t[0, 2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(t[0], ref)
    u /= np.linalg.norm(u)
    us, vs = [], []
    for i in range(n):
        u = u - t[i] * float(u @ t[i])
        nu = np.linalg.norm(u)
        if nu < 1e-9:
            u = np.cross(t[i], ref)
            nu = np.linalg.norm(u)
        u = u / nu
        us.append(u)
        vs.append(np.cross(t[i], u))
    a = np.linspace(0.0, 2 * math.pi, k, endpoint=False)
    ca, sa = np.cos(a), np.sin(a)
    rings = np.stack([p[i] + r[i] * (ca[:, None] * us[i] + sa[:, None] * vs[i]) for i in range(n)])  # n,k,3
    verts = [rings.reshape(-1, 3)]
    faces = []
    for i in range(n - 1):
        for j in range(k):
            j2 = (j + 1) % k
            a0, a1, b0, b1 = i * k + j, i * k + j2, (i + 1) * k + j, (i + 1) * k + j2
            faces += [[a0, b0, b1], [a0, b1, a1]]
    if caps:
        base = n * k
        verts.append(np.array([p[0], p[-1]]))
        for j in range(k):
            j2 = (j + 1) % k
            faces += [[base, j2, j], [base + 1, (n - 1) * k + j, (n - 1) * k + j2]]
    return make_mesh(np.concatenate(verts), np.asarray(faces, dtype=np.int32), material)


def ribbon(left: np.ndarray, right: np.ndarray, material: str = "cloth", double: bool = True) -> Mesh:
    """Strip between two polylines of equal length (rows of quads), optionally double-sided."""
    l, r = np.asarray(left, dtype=np.float64), np.asarray(right, dtype=np.float64)
    n = len(l)
    need(n >= 2 and len(r) == n, "ribbon needs two polylines of equal length >= 2")
    v = np.empty((2 * n, 3))
    v[0::2], v[1::2] = l, r
    f = []
    for i in range(n - 1):
        a, b, c, d = 2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 3
        f += [[a, c, b], [b, c, d]]
        if double:
            f += [[a, b, c], [b, d, c]]
    return make_mesh(v, np.asarray(f, dtype=np.int32), material)


def blob(radii: np.ndarray, cx: float, cy: float, z_top: float, z_bot: float = 0.0, inner: float = 0.0,
         material: str = "water") -> Mesh:
    """Star-shaped polygon (radius per angle, evenly spaced) as a flat slab with skirt. ``inner`` > 0 makes an
    annulus (rim) between ``inner * radii`` and ``radii`` instead of a full disc."""
    r = np.asarray(radii, dtype=np.float64)
    n = len(r)
    a = np.linspace(0.0, 2 * math.pi, n, endpoint=False)
    outer = np.stack([cx + r * np.cos(a), cy + r * np.sin(a)], axis=1)
    f = []
    if inner > 0:
        inn = np.stack([cx + inner * r * np.cos(a), cy + inner * r * np.sin(a)], axis=1)
        v = np.concatenate([np.c_[outer, np.full(n, z_top)], np.c_[inn, np.full(n, z_top)],
                            np.c_[outer, np.full(n, z_bot)]])
        for i in range(n):
            j = (i + 1) % n
            f += [[i, n + j, n + i], [i, j, n + j], [i, 2 * n + j, j], [i, 2 * n + i, 2 * n + j]]
    else:
        v = np.concatenate([np.c_[outer, np.full(n, z_top)], [[cx, cy, z_top]], np.c_[outer, np.full(n, z_bot)]])
        for i in range(n):
            j = (i + 1) % n
            f += [[n, i, j], [i, n + 1 + j, j], [i, n + 1 + i, n + 1 + j]]
    return make_mesh(v, np.asarray(f, dtype=np.int32), material)
