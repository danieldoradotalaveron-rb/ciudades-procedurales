"""
Procedural Eiffel Tower.

Real proportions (metres): 125 m square base, first floor at 57.6 m (70.7 m
platform), second floor at 115.7 m (41 m platform), third floor at 276 m
(18.6 m), summit 300 m, antenna to 330 m. Four lattice legs with corner rails,
horizontal rings and X-bracing, the four decorative arches under the first
floor, platforms, a single lattice pylon above the second floor, antenna, and
the residual amber lamps of the real illumination scheme (emissive material).
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import beam, box, MATERIALS, STRIDE
from src.core.common import terrain_height

MAT = MATERIALS["tower"]
LAMP = MATERIALS["tower_lamp"]


def leg_center(z):
    """Distance of a leg's centre from the tower axis (one coordinate), z in [0,116]."""
    return float(np.interp(z, [0, 20, 57.6, 90, 115.7], [50.0, 42.0, 31.0, 22.5, 17.0]))


def leg_half(z):
    return float(np.interp(z, [0, 57.6, 115.7], [8.0, 5.6, 4.2]))


def pylon_half(z):
    return float(np.interp(z, [115.7, 150, 200, 250, 276, 300], [19.5, 14.0, 10.5, 8.2, 7.4, 5.6]))


def build_tower(x0=0.0, y0=0.0, scale=1.0):
    gz = float(terrain_height(x0, y0))
    parts = []

    def B(a, b, t, mat=MAT):
        a = (x0 + a[0] * scale, y0 + a[1] * scale, gz + a[2] * scale)
        b = (x0 + b[0] * scale, y0 + b[1] * scale, gz + b[2] * scale)
        parts.append(beam(a, b, t * scale, mat, 0.0, 0.0, 0.0))

    # ------------------------------------------------------------- four legs
    zs = np.linspace(0, 115.7, 18)
    for sx in (-1, 1):
        for sy in (-1, 1):
            def corners(z):
                c, a = leg_center(z), leg_half(z)
                return [(sx * (c - a), sy * (c - a), z), (sx * (c + a), sy * (c - a), z),
                        (sx * (c + a), sy * (c + a), z), (sx * (c - a), sy * (c + a), z)]
            for i in range(len(zs) - 1):
                c0, c1 = corners(zs[i]), corners(zs[i + 1])
                for k in range(4):
                    B(c0[k], c1[k], 1.9)                     # corner rails
                    B(c1[k], c1[(k + 1) % 4], 1.0)           # ring
                    # X bracing on each face
                    B(c0[k], c1[(k + 1) % 4], 0.8)
                    B(c0[(k + 1) % 4], c1[k], 0.8)
                    # mid rail for density
                    m0 = tuple((np.array(c0[k]) + np.array(c0[(k + 1) % 4])) / 2)
                    m1 = tuple((np.array(c1[k]) + np.array(c1[(k + 1) % 4])) / 2)
                    B(m0, m1, 0.6)
    # ------------------------------------------------------------- arches under first floor
    R, zc = 37.5, 19.0
    for side in range(4):
        # plane of the arch: outer face of the pair of legs on this side
        for depth in (36.5, 29.0):
            pts = []
            for th in np.linspace(0.08, math.pi - 0.08, 26):
                u = R * math.cos(th); z = zc + R * math.sin(th)
                if side == 0: p = (u, -depth, z)
                elif side == 1: p = (u, depth, z)
                elif side == 2: p = (-depth, u, z)
                else: p = (depth, u, z)
                pts.append(p)
            for i in range(len(pts) - 1):
                B(pts[i], pts[i + 1], 1.6)
            # spandrel verticals up to the platform underside
            for p in pts[3:-3:2]:
                B(p, (p[0], p[1], 53.0), 0.7)
        # lattice girder under the first floor between legs
        for u in np.linspace(-30, 30, 13):
            if side == 0: a, b = (u, -36.5, 53.0), (u, -29.0, 57.0)
            elif side == 1: a, b = (u, 36.5, 53.0), (u, 29.0, 57.0)
            elif side == 2: a, b = (-36.5, u, 53.0), (-29.0, u, 57.0)
            else: a, b = (36.5, u, 53.0), (29.0, u, 57.0)
            B(a, b, 0.8)
    # ------------------------------------------------------------- platforms (square annuli)
    def annulus(z0, h, outer, inner, mat=MAT):
        w = outer - inner
        for (cx, cy, sx, sy) in [(0, -(inner + w / 2), 2 * outer, w), (0, inner + w / 2, 2 * outer, w),
                                 (-(inner + w / 2), 0, w, 2 * inner), (inner + w / 2, 0, w, 2 * inner)]:
            parts.append(box(x0 + cx * scale, y0 + cy * scale, gz + z0 * scale, sx * scale, sy * scale, h * scale, mat, 0.0))
    annulus(53.5, 5.0, 35.3, 17.0)
    # railing / lamps ring on first floor
    annulus(112.0, 4.8, 20.5, 7.5)
    parts.append(box(x0, y0, gz + 273.0 * scale, 18.6 * scale, 18.6 * scale, 6.0 * scale, MAT, 0.0))
    parts.append(box(x0, y0, gz + 294.0 * scale, 9.0 * scale, 9.0 * scale, 7.0 * scale, MAT, 0.0))
    # ------------------------------------------------------------- upper pylon lattice
    zp = np.linspace(115.7, 296.0, 26)
    for i in range(len(zp) - 1):
        a0, a1 = pylon_half(zp[i]), pylon_half(zp[i + 1])
        c0 = [(-a0, -a0, zp[i]), (a0, -a0, zp[i]), (a0, a0, zp[i]), (-a0, a0, zp[i])]
        c1 = [(-a1, -a1, zp[i + 1]), (a1, -a1, zp[i + 1]), (a1, a1, zp[i + 1]), (-a1, a1, zp[i + 1])]
        for k in range(4):
            B(c0[k], c1[k], 1.6)
            B(c1[k], c1[(k + 1) % 4], 0.9)
            B(c0[k], c1[(k + 1) % 4], 0.7)
            B(c0[(k + 1) % 4], c1[k], 0.7)
    # antenna
    B((0, 0, 300), (0, 0, 318), 1.4)
    B((0, 0, 318), (0, 0, 330), 0.7)
    # ------------------------------------------------------------- residual amber lamps
    lamps = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for z in np.arange(6, 115, 9.0):
                c = leg_center(z) + leg_half(z) * 0.9
                lamps.append((sx * c, sy * c, z))
                lamps.append((sx * (c - 1.8 * leg_half(z)), sy * c, z + 4))
    for z in np.arange(120, 296, 9.0):
        a = pylon_half(z)
        for sx in (-1, 1):
            for sy in (-1, 1):
                lamps.append((sx * a, sy * a, z))
    for (lx, ly, lz) in lamps:
        parts.append(box(x0 + lx * scale, y0 + ly * scale, gz + lz * scale, 0.9, 0.9, 0.9, LAMP, float((lz * 0.173 + lx * 0.011) % 1.0)))
    # beacon
    parts.append(box(x0, y0, gz + 300.5 * scale, 1.6, 1.6, 1.6, LAMP, 0.99))
    return np.concatenate(parts)


def tower_radius_m(z):
    """Distance from the axis to the outer corner of the iron at height z, plus a few metres.

    Legs and the upper pylon are square, so the corner sits at (half, half) and the sightline test
    needs the diagonal, not the half-width. The antenna is a thin mast; the extra metres there are
    only enough for a sheet whose centre straddles it.
    """
    z = np.asarray(z, np.float64)
    r = np.zeros(z.shape, np.float64)
    low = z <= 115.7
    half = (np.interp(z[low], [0.0, 20.0, 57.6, 90.0, 115.7], [50.0, 42.0, 31.0, 22.5, 17.0])
            + np.interp(z[low], [0.0, 57.6, 115.7], [8.0, 5.6, 4.2]))
    r[low] = half * math.sqrt(2.0) + 6.0
    hi = (z > 115.7) & (z <= 300.0)
    r[hi] = np.interp(z[hi], [115.7, 150.0, 200.0, 250.0, 276.0, 300.0],
                      [19.5, 14.0, 10.5, 8.2, 7.4, 5.6]) * math.sqrt(2.0) + 6.0
    ant = (z > 300.0) & (z <= 340.0)
    r[ant] = 12.0
    return r


def _sightline_hits(P, cam):
    """True where a point is inside the tower volume or the ray from the camera through it crosses the volume."""
    P = np.asarray(P, np.float64)
    if len(P) == 0:
        return np.zeros(0, bool)
    C = np.asarray(cam, np.float64).reshape(3)
    # physical overlap of the volume itself (axis x, y = 0, from the base through the antenna)
    inside = (P[:, 2] > 2.0) & (np.hypot(P[:, 0], P[:, 1]) < tower_radius_m(P[:, 2]))
    D = P - C
    dz = D[:, 2]
    zs = np.linspace(0.0, 335.0, 68)
    safe = np.where(np.abs(dz) < 1e-3, np.nan, dz)
    t = (zs[None, :] - C[2]) / safe[:, None]          # (n, k) parameter along camera -> sheet
    X = C[0] + t * D[:, 0:1]
    Y = C[1] + t * D[:, 1:2]
    A = np.stack([X[:, :-1], Y[:, :-1]], -1)
    B = np.stack([X[:, 1:], Y[:, 1:]], -1)
    AB = B - A
    ab2 = np.sum(AB * AB, axis=-1)
    R = tower_radius_m(zs)
    Rseg = np.maximum(R[:-1], R[1:])
    t0, t1 = t[:, :-1], t[:, 1:]
    # keep only the part of each segment in front of the camera. t = 1 is the sheet; larger t is the
    # tower behind it, smaller t is the tower between the camera and the sheet.
    dt = t1 - t0
    t_cut = 0.02
    s_cut = (t_cut - t0) / np.where(np.abs(dt) < 1e-8, 1.0, dt)
    pos_dt = dt >= 0.0
    s_lo = np.where(pos_dt, np.clip(s_cut, 0.0, 1.0), 0.0)
    s_hi = np.where(pos_dt, 1.0, np.clip(s_cut, 0.0, 1.0))
    s_star = -np.sum(A * AB, axis=-1) / np.maximum(ab2, 1e-9)
    s_star = np.clip(s_star, np.minimum(s_lo, s_hi), np.maximum(s_lo, s_hi))
    closest = A + s_star[..., None] * AB
    dist = np.sqrt(np.sum(closest * closest, axis=-1))
    front = np.isfinite(t0) & np.isfinite(t1) & (np.maximum(t0, t1) > t_cut)
    cross = np.any(front & (dist < Rseg[None, :]), axis=1)
    return inside | cross


def leaflet_hits_tower(P, cam, right=None, up=None, half_w=None, half_h=None):
    """Sheets that occupy the tower, or whose sightline from the camera passes through it.

    The axis is x, y = 0. A small cylinder around the axis misses the close pass: those sheets are
    hundreds of metres out and still cover the lattice because they sit on the sightline. Passing the
    quad half-extents culls a sheet whose centre clears the iron but whose corners still cross it.
    This is a volume test, not a screen-space darkening.
    """
    P = np.asarray(P, np.float64)
    hit = _sightline_hits(P, cam)
    if right is None or half_w is None or len(P) == 0:
        return hit
    R = np.asarray(right, np.float64).reshape(3)
    U = np.array([0.0, 0.0, 1.0]) if up is None else np.asarray(up, np.float64).reshape(3)
    hw = np.asarray(half_w, np.float64).reshape(-1)
    hh = hw if half_h is None else np.asarray(half_h, np.float64).reshape(-1)
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            Q = P + R * (sx * hw)[:, None] + U * (sy * hh)[:, None]
            hit = hit | _sightline_hits(Q, cam)
    return hit


if __name__ == "__main__":
    v = build_tower()
    print(v.shape, v[:, 2].min(), v[:, 2].max())
