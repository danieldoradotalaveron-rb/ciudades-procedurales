"""Flat-shaded solid primitives for the kits. Everything is metres, Z up, returned as raw (positions, faces) arrays that
``Builder`` collects per material. No randomness here: callers pass a seeded Generator."""
from __future__ import annotations

import math

import numpy as np

from src.procgen.mesh import Mesh, make_mesh


class Builder:
    """Collects triangles per material and part id; ``meshes()`` merges them into one Mesh per material."""

    def __init__(self) -> None:
        self._tri: dict[str, list[tuple[str, np.ndarray]]] = {}
        self.part_tris: dict[str, int] = {}

    def add(self, material: str, tris: np.ndarray, part: str = "") -> None:
        """``tris``: float array (n, 3, 3) of triangles, counter-clockwise seen from outside."""
        if len(tris) == 0:
            return
        self._tri.setdefault(material, []).append((part, np.asarray(tris, dtype=np.float32)))
        self.part_tris[part] = self.part_tris.get(part, 0) + len(tris)

    def meshes(self, only: set[str] | None = None, exclude: set[str] | frozenset = frozenset()) -> list[Mesh]:
        """One Mesh per material. ``only``: just those part ids; ``exclude``: leave those parts out (they are animated separately)."""
        out = []
        for material in sorted(self._tri):
            chunks = [t for part, t in self._tri[material] if (only is None or part in only) and part not in exclude]
            if not chunks:
                continue
            t = np.concatenate(chunks).reshape(-1, 3)
            faces = np.arange(len(t), dtype=np.int32).reshape(-1, 3)
            tri = t.reshape(-1, 3, 3)
            n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            ln = np.linalg.norm(n, axis=1)
            keep = ln > 1e-9
            if not keep.any():
                continue
            tri, n, ln = tri[keep], n[keep], ln[keep]
            pos = tri.reshape(-1, 3)
            nrm = np.repeat((n / ln[:, None]).astype(np.float32), 3, axis=0)
            from src.procgen.mesh import Mesh as _Mesh
            out.append(_Mesh(pos, nrm, np.arange(len(pos), dtype=np.int32).reshape(-1, 3), material))
        return out


def _rot(points: np.ndarray, yaw_deg: float, cx: float = 0.0, cy: float = 0.0) -> np.ndarray:
    a = math.radians(yaw_deg)
    c, s = math.cos(a), math.sin(a)
    p = points.copy()
    x, y = p[..., 0] - cx, p[..., 1] - cy
    p[..., 0] = cx + c * x - s * y
    p[..., 1] = cy + s * x + c * y
    return p


def box(cx, cy, z0, w, d, h, yaw_deg=0.0, taper=1.0) -> np.ndarray:
    """Axis box centred on (cx, cy), base at z0; ``taper`` scales the top face (frustum when != 1)."""
    hx, hy = w / 2, d / 2
    bot = np.array([[-hx, -hy, 0], [hx, -hy, 0], [hx, hy, 0], [-hx, hy, 0]], dtype=np.float64)
    top = np.array([[-hx * taper, -hy * taper, h], [hx * taper, -hy * taper, h], [hx * taper, hy * taper, h],
                    [-hx * taper, hy * taper, h]], dtype=np.float64)
    return prism_between(bot, top, cx, cy, z0, yaw_deg)


def prism_between(bot: np.ndarray, top: np.ndarray, cx, cy, z0, yaw_deg=0.0, cap_top=True, cap_bot=True) -> np.ndarray:
    """Closed prism/frustum between two convex rings of equal length (counter-clockwise, relative to (cx, cy))."""
    n = len(bot)
    b = np.c_[bot[:, :2], bot[:, 2] + z0].astype(np.float64)
    t = np.c_[top[:, :2], top[:, 2] + z0].astype(np.float64)
    tris = []
    for i in range(n):
        j = (i + 1) % n
        tris.append([b[i], b[j], t[j]])
        tris.append([b[i], t[j], t[i]])
    cb = b.mean(axis=0)
    ct = t.mean(axis=0)
    for i in range(n):
        j = (i + 1) % n
        if cap_top:
            tris.append([t[i], t[j], ct])
        if cap_bot:
            tris.append([b[i], cb, b[j]])
    arr = np.array(tris)
    arr[..., 0] += cx
    arr[..., 1] += cy
    return _rot(arr, yaw_deg, cx, cy) if yaw_deg else arr


def ring(radius: float, n: int, phase_deg: float = 0.0) -> np.ndarray:
    a = np.radians(phase_deg) + np.arange(n) * 2 * math.pi / n
    return np.c_[radius * np.cos(a), radius * np.sin(a), np.zeros(n)]


def frustum(cx, cy, z0, r0, r1, h, n=12, phase_deg=0.0, cap_top=True) -> np.ndarray:
    bot = ring(r0, n, phase_deg)
    top = ring(max(r1, 1e-3), n, phase_deg)
    top[:, 2] = h
    return prism_between(bot, top, cx, cy, z0, cap_top=cap_top)


def cylinder(cx, cy, z0, r, h, n=12) -> np.ndarray:
    return frustum(cx, cy, z0, r, r, h, n)


def cone(cx, cy, z0, r, h, n=12) -> np.ndarray:
    return frustum(cx, cy, z0, r, 1e-3, h, n)


def tube(p0, p1, r, n=6) -> np.ndarray:
    """Straight pipe/rod of radius r between two 3D points (open caps closed)."""
    p0, p1 = np.asarray(p0, np.float64), np.asarray(p1, np.float64)
    d = p1 - p0
    ln = np.linalg.norm(d)
    if ln < 1e-9:
        return np.zeros((0, 3, 3))
    d /= ln
    helper = np.array([0, 0, 1.0]) if abs(d[2]) < 0.95 else np.array([1.0, 0, 0])
    u = np.cross(d, helper)
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    a = np.arange(n) * 2 * math.pi / n
    ring_pts = np.cos(a)[:, None] * u + np.sin(a)[:, None] * v
    b = p0 + r * ring_pts
    t = p1 + r * ring_pts
    tris = []
    for i in range(n):
        j = (i + 1) % n
        tris += [[b[i], b[j], t[j]], [b[i], t[j], t[i]], [t[i], t[j], p1], [b[i], p0, b[j]]]
    return np.array(tris)[:, ::-1]


def gable(cx, cy, z0, w, d, rise, yaw_deg=0.0, overhang=0.0) -> np.ndarray:
    """Roof with the ridge along the local Y axis: a triangular prism of depth d, width w and height rise."""
    hx, hy = w / 2 + overhang, d / 2 + overhang
    p = np.array([[-hx, -hy, 0], [hx, -hy, 0], [hx, hy, 0], [-hx, hy, 0], [0, -hy, rise], [0, hy, rise]], dtype=np.float64)
    quads = [(0, 1, 4), (3, 5, 2), (1, 2, 5, 4), (0, 4, 5, 3), (0, 3, 2, 1)]
    tris = []
    for q in quads:
        for k in range(1, len(q) - 1):
            tris.append([p[q[0]], p[q[k]], p[q[k + 1]]])
    arr = np.array(tris)
    arr[..., 0] += cx
    arr[..., 1] += cy
    arr[..., 2] += z0
    return _rot(arr, yaw_deg, cx, cy) if yaw_deg else arr


def column_grid(cx, cy, z0, w, d, heights: np.ndarray, yaw_deg=0.0) -> np.ndarray:
    """A w x d slab split into ``heights.shape`` cells (rows along Y), each an independent prism: ragged tops."""
    ny, nx = heights.shape
    cw, cd = w / nx, d / ny
    out = []
    for iy in range(ny):
        for ix in range(nx):
            h = float(heights[iy, ix])
            if h <= 0.02:
                continue
            out.append(box(cx - w / 2 + (ix + 0.5) * cw, cy - d / 2 + (iy + 0.5) * cd, z0, cw, cd, h))
    arr = np.concatenate(out) if out else np.zeros((0, 3, 3))
    return _rot(arr, yaw_deg, cx, cy) if yaw_deg and len(arr) else arr


def lump(cx, cy, z0, size, rng, yaw_deg=None) -> np.ndarray:
    """A chunk of debris: a slightly skewed, tapered box."""
    w, d, h = size * rng.uniform(0.6, 1.4, 3)
    yaw = rng.uniform(0, 360) if yaw_deg is None else yaw_deg
    t = box(cx, cy, z0, w, d, h * 0.8, yaw, taper=rng.uniform(0.6, 1.0))
    return t


def tilt(tris: np.ndarray, pivot, axis_deg: float, angle_deg: float) -> np.ndarray:
    """Rotate triangles about a horizontal axis (heading axis_deg) through pivot: leaning/falling parts."""
    if len(tris) == 0 or abs(angle_deg) < 1e-6:
        return tris
    a = math.radians(axis_deg)
    k = np.array([math.cos(a), math.sin(a), 0.0])
    th = math.radians(angle_deg)
    p = tris - np.asarray(pivot, np.float64)
    out = (p * math.cos(th) + np.cross(k, p) * math.sin(th) + k * (p @ k)[..., None] * (1 - math.cos(th)))
    return out + np.asarray(pivot, np.float64)


def translate(tris: np.ndarray, dx=0.0, dy=0.0, dz=0.0) -> np.ndarray:
    return tris + np.array([dx, dy, dz])


def yaw_about(tris: np.ndarray, yaw_deg: float, cx=0.0, cy=0.0) -> np.ndarray:
    return _rot(tris, yaw_deg, cx, cy) if len(tris) else tris


def loft(stations: list[np.ndarray], x_positions: list[float], cap_ends: bool = True) -> np.ndarray:
    """Closed solid through cross-sections: ``stations[i]`` is a ring (k, 2) of (y, z) points, clockwise seen from +X,
    placed at ``x_positions[i]``. Used for hulls: sections narrow to a point at the bow."""
    rings = [np.c_[np.full(len(s), x), s[:, 0], s[:, 1]] for s, x in zip(stations, x_positions)]
    k = len(rings[0])
    tris = []
    for a, b in zip(rings[:-1], rings[1:]):
        for i in range(k):
            j = (i + 1) % k
            tris += [[a[i], b[i], b[j]], [a[i], b[j], a[j]]]
    if cap_ends:
        for ring, flip in ((rings[0], True), (rings[-1], False)):
            c = ring.mean(axis=0)
            for i in range(k):
                j = (i + 1) % k
                tris.append([ring[j], ring[i], c] if not flip else [ring[i], ring[j], c])
    return np.array(tris)[:, ::-1]
