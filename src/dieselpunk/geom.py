"""Oriented primitives for vehicle geometry, in the project's STRIDE-12 layout
(pos3 nrm3 uv2 mat seed p0 p1).

Vehicles are authored in a BODY frame: x forward (nose), y port/left, z up,
metres. `transform()` moves a template into the world frame (x east, y north,
z up) with heading yaw / pitch / roll / scale. All faces are wound CCW seen
from outside so back-face culling works; normals are flat per triangle.
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE

_EMPTY = np.zeros((0, STRIDE), np.float32)


def rot_matrix(yaw: float, pitch: float = 0.0, roll: float = 0.0) -> np.ndarray:
    """Body->world rotation. yaw: heading (atan2(vy, vx)), pitch: nose up +, roll: right bank +."""
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    Rz = np.array([[cy, -sy, 0.0], [sy, cy, 0.0], [0.0, 0.0, 1.0]])
    Ry = np.array([[cp, 0.0, sp], [0.0, 1.0, 0.0], [-sp, 0.0, cp]])       # Ry(-pitch): nose up
    Rx = np.array([[1.0, 0.0, 0.0], [0.0, cr, -sr], [0.0, sr, cr]])
    return Rz @ Ry @ Rx


def transform(verts: np.ndarray, pos, M: np.ndarray, scale: float = 1.0) -> np.ndarray:
    """Apply scale, rotation M and translation pos to a template (positions + normals)."""
    out = verts.copy()
    if len(out) == 0:
        return out
    out[:, 0:3] = (out[:, 0:3] * scale) @ M.T.astype(np.float32) + np.asarray(pos, np.float32)
    out[:, 3:6] = out[:, 3:6] @ M.T.astype(np.float32)
    return out


def cat(parts) -> np.ndarray:
    parts = [p for p in parts if p is not None and len(p)]
    return np.concatenate(parts).astype(np.float32) if parts else _EMPTY.copy()


# ------------------------------------------------------------------ triangles
def _tri(a, b, c, uva, uvb, uvc, mat, seed, p0, p1):
    a = np.asarray(a, np.float64); b = np.asarray(b, np.float64); c = np.asarray(c, np.float64)
    n = np.cross(b - a, c - a)
    L = np.linalg.norm(n)
    if L < 1e-10:
        return None
    n /= L
    return [(*a, *n, *uva, mat, seed, p0, p1), (*b, *n, *uvb, mat, seed, p0, p1), (*c, *n, *uvc, mat, seed, p0, p1)]


def quad(p0, p1, p2, p3, mat, seed=0.0, pa=0.0, pb=0.0, uvs=((0, 0), (1, 0), (1, 1), (0, 1)),
         outward=None, double=False) -> np.ndarray:
    """Quad p0..p3 (two triangles). If `outward` is given the winding is flipped so the
    normal points along it. `double` emits both faces (cloth, decals seen from below)."""
    pts = [np.asarray(p, np.float64) for p in (p0, p1, p2, p3)]
    uvs = [tuple(u) for u in uvs]
    n = np.cross(pts[1] - pts[0], pts[2] - pts[0])
    if outward is not None and np.dot(n, np.asarray(outward, np.float64)) < 0:
        pts = [pts[0], pts[3], pts[2], pts[1]]
        uvs = [uvs[0], uvs[3], uvs[2], uvs[1]]
    rows = []
    for tri in (_tri(pts[0], pts[1], pts[2], uvs[0], uvs[1], uvs[2], mat, seed, pa, pb),
                _tri(pts[0], pts[2], pts[3], uvs[0], uvs[2], uvs[3], mat, seed, pa, pb)):
        if tri:
            rows += tri
    if double:
        for tri in (_tri(pts[0], pts[2], pts[1], uvs[0], uvs[2], uvs[1], mat, seed, pa, pb),
                    _tri(pts[0], pts[3], pts[2], uvs[0], uvs[3], uvs[2], mat, seed, pa, pb)):
            if tri:
                rows += tri
    return np.array(rows, np.float32) if rows else _EMPTY.copy()


# ---------------------------------------------------------------------- lofts
def loft(sections, mat, seed=0.0, p0=0.0, p1=0.0, closed=True, cap_start=True, cap_end=True,
         uv_scale=1.0) -> np.ndarray:
    """Skin consecutive rings (each (K,3), same K, same point order) with quads, plus
    optional fan caps. uv = (axial distance along the loft, perimeter distance) in metres
    so the shader can draw panel lines / seams. Convex rings assumed for outward tests."""
    secs = [np.asarray(s, np.float64) for s in sections]
    K = len(secs[0])
    cents = np.array([s.mean(axis=0) for s in secs])
    centre = cents.mean(axis=0)
    axial = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(cents, axis=0), axis=1))])
    rows = []
    nseg = K if closed else K - 1
    for i in range(len(secs) - 1):
        A, B = secs[i], secs[i + 1]
        perA = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(np.vstack([A, A[:1]]), axis=0), axis=1))])
        for j in range(nseg):
            k = (j + 1) % K
            pts = (A[j], A[k], B[k], B[j])
            qc = np.mean(pts, axis=0)
            out = qc - 0.5 * (cents[i] + cents[i + 1])
            uvq = ((axial[i] * uv_scale, perA[j] * uv_scale), (axial[i] * uv_scale, perA[j + 1] * uv_scale),
                   (axial[i + 1] * uv_scale, perA[j + 1] * uv_scale), (axial[i + 1] * uv_scale, perA[j] * uv_scale))
            q = quad(*pts, mat, seed, p0, p1, uvs=uvq, outward=out if np.linalg.norm(out) > 1e-9 else None)
            if len(q):
                rows.append(q)
    for do, idx, ax in ((cap_start, 0, axial[0]), (cap_end, -1, axial[-1])):
        if not do:
            continue
        S = secs[idx]
        c = cents[idx]
        out = c - centre
        if np.linalg.norm(out) < 1e-9:
            out = None
        for j in range(K if closed else K - 1):
            k = (j + 1) % K
            tri = _tri(c, S[j], S[k], (ax, 0.0), (ax, 0.0), (ax, 0.0), mat, seed, p0, p1)
            if tri is None:
                continue
            tri = np.array(tri, np.float32)
            if out is not None and np.dot(tri[0, 3:6], out) < 0:
                tri = tri[[0, 2, 1]]
                tri[:, 3:6] *= -1
            rows.append(tri)
    return cat(rows)


def ring_x(x, ry, rz, n=8, cy=0.0, cz=0.0, phase=None):
    """Elliptical ring in the yz plane at station x (K=n points, CCW seen from +x)."""
    ph = (math.pi / n) if phase is None else phase        # flat top/bottom for octagons
    a = np.linspace(0, 2 * math.pi, n, endpoint=False) + ph
    return np.stack([np.full(n, x), cy + ry * np.cos(a), cz + rz * np.sin(a)], axis=1)


def rect_x(x, w, h, cy=0.0, cz=0.0):
    hw, hh = w / 2, h / 2
    return np.array([[x, cy - hw, cz - hh], [x, cy + hw, cz - hh], [x, cy + hw, cz + hh], [x, cy - hw, cz + hh]])


def rect_z(z, sx, sy, cx=0.0, cy=0.0):
    hx, hy = sx / 2, sy / 2
    return np.array([[cx - hx, cy - hy, z], [cx + hx, cy - hy, z], [cx + hx, cy + hy, z], [cx - hx, cy + hy, z]])


def airfoil_y(x_le, y, z, chord, thick):
    """6-point airfoil polygon in an xz plane at span station y (leading edge at x_le)."""
    c, t = chord, thick
    return np.array([
        [x_le, y, z], [x_le - 0.28 * c, y, z + 0.5 * t], [x_le - 0.72 * c, y, z + 0.32 * t],
        [x_le - c, y, z + 0.02 * t], [x_le - 0.72 * c, y, z - 0.28 * t], [x_le - 0.28 * c, y, z - 0.5 * t],
    ])


def airfoil_z(x_le, y, z, chord, thick):
    """Same airfoil but lying in an xy plane at height z (vertical fins)."""
    c, t = chord, thick
    return np.array([
        [x_le, y, z], [x_le - 0.28 * c, y + 0.5 * t, z], [x_le - 0.72 * c, y + 0.32 * t, z],
        [x_le - c, y, z], [x_le - 0.72 * c, y - 0.32 * t, z], [x_le - 0.28 * c, y - 0.5 * t, z],
    ])


def wing(stations, mat, seed=0.0, p1=0.0, axis="y") -> np.ndarray:
    """Lofted lifting surface. stations: list of (x_le, span_coord, other_coord, chord, thick).
    axis='y': span along y, station = (x_le, y, z, chord, thick)   (wings, tailplanes)
    axis='z': span along z, station = (x_le, y, z, chord, thick)   (fins)"""
    secs = []
    for (x_le, y, z, c, t) in stations:
        secs.append(airfoil_y(x_le, y, z, c, t) if axis == "y" else airfoil_z(x_le, y, z, c, t))
    return loft(secs, mat, seed, 0.0, p1, closed=True, cap_start=True, cap_end=True)


def body(stations, mat, seed=0.0, p1=0.0, n=8, cap_start=True, cap_end=True) -> np.ndarray:
    """Fuselage from (x, ry, rz, cz) stations with n-gon rings."""
    secs = [ring_x(x, ry, rz, n, 0.0, cz) for (x, ry, rz, cz) in stations]
    return loft(secs, mat, seed, 0.0, p1, cap_start=cap_start, cap_end=cap_end)


def box(center, size, mat, seed=0.0, p0=0.0, p1=0.0) -> np.ndarray:
    """Axis-aligned box in the body frame."""
    cx, cy, cz = center
    sx, sy, sz = size
    return loft([rect_x(cx - sx / 2, sy, sz, cy, cz), rect_x(cx + sx / 2, sy, sz, cy, cz)], mat, seed, p0, p1)


def beam(a, b, thickness, mat, seed=0.0, p0=0.0, p1=0.0) -> np.ndarray:
    """Square-section strut between two points (struts, antennas, wires)."""
    a = np.asarray(a, np.float64); b = np.asarray(b, np.float64)
    d = b - a
    L = np.linalg.norm(d)
    if L < 1e-6:
        return _EMPTY.copy()
    d /= L
    helper = np.array([0, 0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0, 0])
    u = np.cross(d, helper); u /= np.linalg.norm(u)
    v = np.cross(d, u)
    h = thickness / 2
    r0 = np.array([a + u * h + v * h, a - u * h + v * h, a - u * h - v * h, a + u * h - v * h])
    return loft([r0, r0 + d * L], mat, seed, p0, p1)


def cylinder(x0, x1, r0, r1, mat, seed=0.0, p0=0.0, p1=0.0, cy=0.0, cz=0.0, n=8, caps=True) -> np.ndarray:
    """Tapered cylinder along x (nacelles, jet pods, spinners)."""
    return loft([ring_x(x0, r0, r0, n, cy, cz), ring_x(x1, r1, r1, n, cy, cz)], mat, seed, p0, p1,
                cap_start=caps, cap_end=caps)


def disc(center, radius, depth, mat, seed=0.0, p0=0.0, p1=0.0, axis="x") -> np.ndarray:
    """Thin square plate whose two faces carry uv in -1..1 (local disc coords) so the
    shader can discard r>1 and draw rotating blades. Side faces get uv (1.5,1.5) -> discarded."""
    cx, cy, cz = center
    r, h = radius, depth / 2
    if axis == "x":
        nrm = np.array([1.0, 0, 0])
        front = [np.array([cx + h, cy - r, cz - r]), np.array([cx + h, cy + r, cz - r]),
                 np.array([cx + h, cy + r, cz + r]), np.array([cx + h, cy - r, cz + r])]
        back = [p - nrm * (2 * h) for p in front]
    else:  # axis z (airship ventral dish etc.)
        nrm = np.array([0, 0, 1.0])
        front = [np.array([cx - r, cy - r, cz + h]), np.array([cx + r, cy - r, cz + h]),
                 np.array([cx + r, cy + r, cz + h]), np.array([cx - r, cy + r, cz + h])]
        back = [p - nrm * (2 * h) for p in front]
    uvd = ((-1, -1), (1, -1), (1, 1), (-1, 1))
    parts = [quad(*front, mat, seed, p0, p1, uvs=uvd, outward=nrm),
             quad(*back, mat, seed, p0, p1, uvs=uvd, outward=-nrm)]
    side_uv = ((1.5, 1.5),) * 4
    for i in range(4):
        j = (i + 1) % 4
        out = 0.5 * (front[i] + front[j]) - np.array(center)
        out = out - nrm * np.dot(out, nrm)
        parts.append(quad(front[i], front[j], back[j], back[i], mat, seed, p0, p1, uvs=side_uv, outward=out))
    return cat(parts)


def decal(center, u_axis, v_axis, su, sv, mat, seed=0.0, p0=0.0, p1=0.0, double=False) -> np.ndarray:
    """Flat insignia quad: uv 0..1, emblem 'up' along +v_axis, normal = u x v."""
    c = np.asarray(center, np.float64)
    u = np.asarray(u_axis, np.float64) * (su / 2)
    v = np.asarray(v_axis, np.float64) * (sv / 2)
    return quad(c - u - v, c + u - v, c + u + v, c - u + v, mat, seed, p0, p1, double=double)


def curved_decal(x_c, angle_c, radius, size, mat, seed=0.0, p0=0.0, p1=0.0, n=4, cy=0.0, cz=0.0):
    """Insignia wrapped on a cylinder around the x axis (airship hull sides).
    angle_c: angle of the decal centre in the yz plane (0 = +y port side, pi = starboard)."""
    rows = []
    for i in range(n):
        for j in range(n):
            u0, u1 = i / n, (i + 1) / n
            v0, v1 = j / n, (j + 1) / n
            def P(uu, vv):
                # u runs toward the tail on the port side so the emblem is not mirrored
                sgn = 1.0 if math.cos(angle_c) >= 0 else -1.0
                x = x_c - sgn * (uu - 0.5) * size
                a = angle_c + (vv - 0.5) * size / radius
                return np.array([x, cy + radius * math.cos(a), cz + radius * math.sin(a)])
            pts = (P(u0, v0), P(u1, v0), P(u1, v1), P(u0, v1))
            qc = np.mean(pts, axis=0)
            out = qc - np.array([x_c, cy, cz])
            rows.append(quad(*pts, mat, seed, p0, p1, uvs=((u0, v0), (u1, v0), (u1, v1), (u0, v1)), outward=out))
    return cat(rows)


def mirror_y(verts: np.ndarray) -> np.ndarray:
    """Mirror a body-frame part across the xz plane (port -> starboard), fixing winding."""
    out = verts.copy().reshape(-1, 3, STRIDE)
    out[:, :, 1] *= -1
    out[:, :, 4] *= -1
    out = out[:, [0, 2, 1], :]
    return out.reshape(-1, STRIDE)
