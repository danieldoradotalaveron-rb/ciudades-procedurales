"""Small geometry kit on top of src.architecture.city (box / beam / STRIDE layout).

All builders emit the shared 12-float vertex layout
    pos.xyz | nrm.xyz | uv.xy | mat | seed | p0 | p1
with counter-clockwise front faces (outward normals) so the arrays survive the
renderer's back-face culling. Objects are built in a local frame (x right,
y front, z up, metres) and placed with `transform(verts, R=..., T=...)`.
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, box, beam  # noqa: F401  (re-exported)

EMPTY = np.zeros((0, STRIDE), np.float32)


def cat(parts) -> np.ndarray:
    parts = [p for p in parts if p is not None and len(p)]
    return np.concatenate(parts).astype(np.float32) if parts else EMPTY.copy()


# ----------------------------------------------------------------------------- rotations
def rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], np.float64)


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], np.float64)


def rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], np.float64)


def transform(verts, R=None, T=(0.0, 0.0, 0.0), scale: float = 1.0, about=(0.0, 0.0, 0.0)) -> np.ndarray:
    """out = R @ ((v - about) * scale) + about + T   (normals rotated, renormalised)."""
    if verts is None or len(verts) == 0:
        return EMPTY.copy()
    out = verts.copy()
    about = np.asarray(about, np.float64)
    p = (verts[:, :3].astype(np.float64) - about) * scale
    if R is not None:
        p = p @ np.asarray(R, np.float64).T
        n = verts[:, 3:6].astype(np.float64) @ np.asarray(R, np.float64).T
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-9
        out[:, 3:6] = n
    out[:, :3] = p + about + np.asarray(T, np.float64)
    return out.astype(np.float32)


# ----------------------------------------------------------------------------- primitives
def tri(a, b, c, uva, uvb, uvc, mat, seed=0.0, p0=0.0, p1=0.0, normal=None):
    a = np.asarray(a, np.float64); b = np.asarray(b, np.float64); c = np.asarray(c, np.float64)
    if normal is None:
        n = np.cross(b - a, c - a)
        L = np.linalg.norm(n)
        n = n / L if L > 1e-12 else np.array([0, 0, 1.0])
    else:
        n = np.asarray(normal, np.float64)
    out = np.zeros((3, STRIDE), np.float32)
    for i, (p, uv) in enumerate(((a, uva), (b, uvb), (c, uvc))):
        out[i, :3] = p; out[i, 3:6] = n; out[i, 6:8] = uv
    out[:, 8] = mat; out[:, 9] = seed; out[:, 10] = p0; out[:, 11] = p1
    return out


def quad(a, b, c, d, mat, seed=0.0, p0=0.0, p1=0.0, uvs=((0, 0), (1, 0), (1, 1), (0, 1)),
         normal=None, double_sided=False):
    """Quad a->b->c->d (CCW seen from the front). `double_sided` adds the back face."""
    out = [tri(a, b, c, uvs[0], uvs[1], uvs[2], mat, seed, p0, p1, normal),
           tri(a, c, d, uvs[0], uvs[2], uvs[3], mat, seed, p0, p1, normal)]
    if double_sided:
        nn = None if normal is None else -np.asarray(normal)
        out.append(tri(a, c, b, uvs[0], uvs[2], uvs[1], mat, seed, p0, p1, nn))
        out.append(tri(a, d, c, uvs[0], uvs[3], uvs[2], mat, seed, p0, p1, nn))
    return cat(out)


def _rot2(x, y, rot):
    c, s = math.cos(rot), math.sin(rot)
    return x * c - y * s, x * s + y * c


def frustum(cx, cy, z0, size0, size1, h, mat, seed=0.0, p0=0.0, p1=0.0, rot=0.0,
            cap_top=True, cap_bottom=False, face_p0=None):
    """Tapered box: footprint size0=(w,d) at z0, size1=(w,d) at z0+h, centred on (cx, cy).

    Faces are indexed front (+y) = 0, right (+x) = 1, back (-y) = 2, left (-x) = 3 (before rot).
    uv: u 0..1 across each face (left to right seen from outside), v 0..1 bottom to top.
    `face_p0`: optional per-face p0 override (e.g. 1.0 = textured front panel).
    """
    w0, d0 = size0; w1, d1 = size1

    def ring(w, d, z):
        pts = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]   # CCW
        return [(*(np.array(_rot2(x, y, rot)) + (cx, cy)), z) for x, y in pts]
    lo, hi = ring(w0, d0, z0), ring(w1, d1, z0 + h)
    parts = []
    for i in range(4):
        a, b = lo[i], lo[(i + 1) % 4]
        c, d = hi[(i + 1) % 4], hi[i]
        fp = p0 if face_p0 is None else face_p0[(2 - i) % 4]
        parts.append(quad(a, b, c, d, mat, seed, fp, p1))
    if cap_top:
        parts.append(quad(hi[0], hi[1], hi[2], hi[3], mat, seed, p0, p1, normal=(0, 0, 1)))
    if cap_bottom:
        parts.append(quad(lo[3], lo[2], lo[1], lo[0], mat, seed, p0, p1, normal=(0, 0, -1)))
    return cat(parts)


def oriented_box(center, size, R=None, mat=0, seed=0.0, p0=0.0, p1=0.0):
    """Box of `size` (sx, sy, sz) centred on `center`, rotated by 3x3 `R` about its centre."""
    sx, sy, sz = size
    v = frustum(0, 0, -sz / 2, (sx, sy), (sx, sy), sz, mat, seed, p0, p1, cap_top=True, cap_bottom=True)
    return transform(v, R=R, T=center)


def lathe(cx, cy, profile, mat, seed=0.0, p0=0.0, p1=0.0, n=10, phase=0.0, cap_top=True, cap_bottom=False):
    """Surface of revolution around the vertical axis through (cx, cy).
    profile: list of (z, radius) from bottom to top; radius may be 0 at the ends."""
    prof = [(float(z), float(r)) for z, r in profile]
    ang = np.linspace(0, 2 * math.pi, n + 1)[:-1] + phase
    rings = [[(cx + r * math.cos(a), cy + r * math.sin(a), z) for a in ang] for z, r in prof]
    parts = []
    nseg = len(prof) - 1
    for k in range(nseg):
        lo, hi = rings[k], rings[k + 1]
        if prof[k][1] < 1e-6 and prof[k + 1][1] < 1e-6:
            continue
        for i in range(n):
            j = (i + 1) % n
            a, b, c, d = lo[i], lo[j], hi[j], hi[i]
            u0, u1 = i / n, (i + 1) / n
            v0, v1 = k / nseg, (k + 1) / nseg
            if prof[k][1] < 1e-6:        # bottom apex
                parts.append(tri(a, c, d, (u0, v0), (u1, v1), (u0, v1), mat, seed, p0, p1))
            elif prof[k + 1][1] < 1e-6:  # top apex
                parts.append(tri(a, b, c, (u0, v0), (u1, v0), (u1, v1), mat, seed, p0, p1))
            else:
                parts.append(quad(a, b, c, d, mat, seed, p0, p1, uvs=((u0, v0), (u1, v0), (u1, v1), (u0, v1))))
    if cap_top and prof[-1][1] > 1e-6:
        top = rings[-1]; zc = prof[-1][0]
        for i in range(n):
            parts.append(tri((cx, cy, zc), top[i], top[(i + 1) % n], (0.5, 0.5), (0, 0), (1, 1), mat, seed, p0, p1, normal=(0, 0, 1)))
    if cap_bottom and prof[0][1] > 1e-6:
        bot = rings[0]; zc = prof[0][0]
        for i in range(n):
            parts.append(tri((cx, cy, zc), bot[(i + 1) % n], bot[i], (0.5, 0.5), (0, 0), (1, 1), mat, seed, p0, p1, normal=(0, 0, -1)))
    return cat(parts)


def cylinder(cx, cy, z, r0, r1, h, mat, seed=0.0, p0=0.0, p1=0.0, n=10, R=None, cap_top=True, cap_bottom=True):
    """(Tapered) cylinder with its base centre at (cx, cy, z), axis +z of length h; `R` rotates it about the base."""
    v = lathe(0, 0, [(0.0, r0), (h, r1)], mat, seed, p0, p1, n=n, cap_top=cap_top, cap_bottom=cap_bottom)
    return transform(v, R=R, T=(cx, cy, z))


def ellipsoid(center, radii, mat, seed=0.0, p0=0.0, p1=0.0, n_lon=10, n_lat=6, R=None):
    rx, ry, rz = radii if hasattr(radii, "__len__") else (radii,) * 3
    prof = []
    for k in range(n_lat + 1):
        th = -math.pi / 2 + math.pi * k / n_lat
        prof.append((rz * math.sin(th), 0.0 if k in (0, n_lat) else rx * math.cos(th)))
    v = lathe(0, 0, prof, mat, seed, p0, p1, n=n_lon, cap_top=False, cap_bottom=False)
    if len(v) and abs(ry - rx) > 1e-6:
        v[:, 1] *= ry / rx
        v[:, 4] *= rx / ry
        v[:, 3:6] /= np.linalg.norm(v[:, 3:6], axis=1, keepdims=True) + 1e-9
    return transform(v, R=R, T=center)


# ----------------------------------------------------------------------------- billboards
def billboards(centers, w, h, right, mats, seeds, p0s, p1s, uv_metric=True, double=True):
    """Camera-facing quads anchored at the bottom centre, same uv convention as src/crowds/agents.py
    (uv in metres: u 0..w, v 0..h) so the human-silhouette shaders work unchanged. Both windings by
    default so the array can be drawn with back-face culling on."""
    C = np.asarray(centers, np.float64).reshape(-1, 3)
    n = len(C)
    if n == 0:
        return EMPTY.copy()
    rx, ry = float(right[0]), float(right[1])
    nx, ny = ry, -rx                                   # -forward (towards the camera)
    um, vm = (w, h) if uv_metric else (1.0, 1.0)
    corners = [(-0.5, 0.0, 0.0, 0.0), (0.5, 0.0, um, 0.0), (0.5, 1.0, um, vm),
               (-0.5, 0.0, 0.0, 0.0), (0.5, 1.0, um, vm), (-0.5, 1.0, 0.0, vm)]
    if double:
        corners += [(-0.5, 0.0, 0.0, 0.0), (0.5, 1.0, um, vm), (0.5, 0.0, um, 0.0),
                    (-0.5, 0.0, 0.0, 0.0), (-0.5, 1.0, 0.0, vm), (0.5, 1.0, um, vm)]
    V = np.zeros((n, len(corners), STRIDE), np.float32)
    for k, (cx, cz, u, v) in enumerate(corners):
        V[:, k, 0] = C[:, 0] + rx * cx * w
        V[:, k, 1] = C[:, 1] + ry * cx * w
        V[:, k, 2] = C[:, 2] + cz * h
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 3] = nx; V[:, :, 4] = ny
    V[:, :, 8] = np.asarray(mats, np.float32).reshape(-1, 1)
    V[:, :, 9] = np.asarray(seeds, np.float32).reshape(-1, 1)
    V[:, :, 10] = np.asarray(p0s, np.float32).reshape(-1, 1)
    V[:, :, 11] = np.asarray(p1s, np.float32).reshape(-1, 1)
    return V.reshape(-1, STRIDE)
