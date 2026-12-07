"""Flow-field helpers for the crowd: arc-length polylines built from OSM ways,
the arena frame (the open space the crowd occupies), periodic motion primitives.

Everything is a pure function of time and uses only harmonics of 1/T (T = film
length) or windows that close before T, so frame N == frame 0 exactly."""
from __future__ import annotations

import math

import numpy as np

T = 15.0                                   # loop length (s); 450 frames at 30 fps
TWO_PI_T = 2.0 * math.pi / T


class Arena:
    """Local frame of the open space the crowd occupies (scene.json crowds.arena {origin, toward}):
    origin at one end of the space, u along the axis towards the `toward` point (screen "up" for a camera
    looking down the axis), n perpendicular (screen "right" from the camera's point of view). In the Paris
    scene the arena is the Champ de Mars, from the Ecole Militaire end towards the tower."""

    def __init__(self, origin, toward):
        self.origin = np.array([float(v) for v in origin])
        axis = np.array([float(v) for v in toward]) - self.origin
        self.u = axis / np.linalg.norm(axis)
        self.n = np.array([self.u[1], -self.u[0]])
        self.heading = math.atan2(self.u[1], self.u[0])          # world heading of the axis

    def to_world(self, s, l):
        s = np.asarray(s, np.float64); l = np.asarray(l, np.float64)
        O, U, N = self.origin, self.u, self.n
        return O[0] + U[0] * s + N[0] * l, O[1] + U[1] * s + N[1] * l

    def to_local(self, x, y):
        O, U, N = self.origin, self.u, self.n
        rx = np.asarray(x, np.float64) - O[0]; ry = np.asarray(y, np.float64) - O[1]
        return rx * U[0] + ry * U[1], rx * N[0] + ry * N[1]

    def direction(self, name):
        """Unit vector named "u", "-u", "n" or "-n"."""
        v = {"u": self.u, "-u": -self.u, "n": self.n, "-n": -self.n}.get(name)
        if v is None:
            raise ValueError(f"arena direction must be one of u, -u, n, -n (got {name!r})")
        return v


def arena_frame(cfg, required_by=None):
    """The Arena of cfg["crowds"]["arena"]; None if the scene has none, unless `required_by` names the feature
    that needs it (then a missing arena is an error)."""
    a = (cfg.get("crowds", {}) or {}).get("arena")
    if a is None:
        if required_by is not None:
            raise ValueError(f"scene.json crowds.{required_by} is given in arena coordinates but crowds.arena "
                             "{origin: [x, y], toward: [x, y]} is missing")
        return None
    return Arena(a["origin"], a["toward"])


def arena_to_world(cfg, s, l):
    return arena_frame(cfg, "arena").to_world(s, l)


def world_to_arena(cfg, x, y):
    return arena_frame(cfg, "arena").to_local(x, y)


def front_specs(cfg):
    """Police lines of scene.json crowds.fronts as (s, l, spec) in arena coordinates; a front without `s_m`
    stands at crowds.front_s_m. Empty when the scene has no fronts."""
    cc = cfg.get("crowds", {}) or {}
    out = []
    for f in cc.get("fronts", []):
        s = float(cc["front_s_m"]) if f.get("s_m") is None else f["s_m"]
        out.append((s, f["l_m"], f))
    return out


class Polyline:
    """Arc-length parametrised 2D polyline."""

    def __init__(self, pts):
        P = np.asarray(pts, np.float64)
        keep = [0]
        for i in range(1, len(P)):
            if np.hypot(*(P[i] - P[keep[-1]])) > 0.05:
                keep.append(i)
        self.P = P[keep]
        seg = np.diff(self.P, axis=0)
        self.seg_len = np.hypot(seg[:, 0], seg[:, 1])
        self.cum = np.concatenate([[0.0], np.cumsum(self.seg_len)])
        self.L = float(self.cum[-1])
        self.dir = seg / self.seg_len[:, None]

    def reversed(self):
        return Polyline(self.P[::-1])

    def extended(self, before=0.0, after=0.0):
        P = self.P
        a = P[0] - self.dir[0] * before if before > 0 else P[0]
        b = P[-1] + self.dir[-1] * after if after > 0 else P[-1]
        return Polyline(np.vstack([a, P, b]))

    def trimmed(self, s0):
        """Polyline starting at arc length s0."""
        s0 = float(np.clip(s0, 0.0, self.L - 1.0))
        x, y, _, _ = self.point(s0)
        keep = self.P[self.cum > s0 + 0.05]
        return Polyline(np.vstack([[float(x), float(y)], keep]))

    def point(self, s):
        """(x, y, dirx, diry) at arc length s (clamped)."""
        s = np.clip(np.asarray(s, np.float64), 0.0, self.L)
        k = np.clip(np.searchsorted(self.cum, s, side="right") - 1, 0, len(self.seg_len) - 1)
        f = s - self.cum[k]
        x = self.P[k, 0] + self.dir[k, 0] * f
        y = self.P[k, 1] + self.dir[k, 1] * f
        return x, y, self.dir[k, 0], self.dir[k, 1]

    def distance(self, x, y):
        """Distance from points (n,) to the polyline, and arc length of the closest point."""
        x = np.asarray(x, np.float64)[:, None]; y = np.asarray(y, np.float64)[:, None]
        A = self.P[:-1]; D = self.dir * self.seg_len[:, None]
        t = ((x - A[None, :, 0]) * D[None, :, 0] + (y - A[None, :, 1]) * D[None, :, 1]) / (self.seg_len ** 2)[None]
        t = np.clip(t, 0.0, 1.0)
        px = A[None, :, 0] + D[None, :, 0] * t; py = A[None, :, 1] + D[None, :, 1] * t
        d = np.hypot(x - px, y - py)
        k = d.argmin(axis=1)
        idx = np.arange(len(k))
        return d[idx, k], self.cum[k] + t[idx, k] * self.seg_len[k]


def chain_ways(feats, names, min_pts=2):
    """Stable public API (src/agent uses it). Join OSM ways (by name) into one polyline by endpoint proximity; gaps are bridged."""
    ways = []
    for f in feats["roads"]:
        if f["type"] == "way" and f["tags"].get("name") in names and len(f["coords"]) >= min_pts:
            ways.append(np.asarray(f["coords"], np.float64))
    if not ways:
        return None
    # greedy chaining starting from the way with the westernmost endpoint
    ways.sort(key=lambda c: min(c[0, 0], c[-1, 0]))
    chain = ways.pop(0)
    if chain[0, 0] > chain[-1, 0]:
        chain = chain[::-1]
    while ways:
        best, bi, flip = 1e9, -1, False
        for i, c in enumerate(ways):
            d0 = np.hypot(*(c[0] - chain[-1])); d1 = np.hypot(*(c[-1] - chain[-1]))
            if d0 < best: best, bi, flip = d0, i, False
            if d1 < best: best, bi, flip = d1, i, True
        if best > 120:
            break
        c = ways.pop(bi)
        if flip:
            c = c[::-1]
        chain = np.vstack([chain, c])
    return Polyline(chain)


# ------------------------------------------------------------------ ground probe
class GroundProbe:
    """Height of the *rendered* ground: the park polygons are flat-triangulated caps whose
    interpolated surface sits up to ~3 m above the analytic terrain in the middle of a large
    park, so anything placed at terrain_height() there is buried. The probe returns
    max(terrain, park cap) so agents and vehicles stand on what the camera sees."""

    def __init__(self, feats, bbox=(-900.0, -900.0, 900.0, 900.0)):
        import mapbox_earcut as earcut
        from src.architecture.city import _dedupe, _ccw
        from src.core.common import terrain_height
        tris = []
        x0, y0, x1, y1 = bbox
        for w in feats["land"]:
            t = w["tags"]
            if not (t.get("leisure") in ("park", "garden") or t.get("landuse") in ("grass", "cemetery")):
                continue
            rings = [w["coords"]] if w["type"] == "way" else w.get("outers", [])
            holes = [] if w["type"] == "way" else w.get("inners", [])
            for ring in rings:
                ring = _dedupe(ring)
                if len(ring) < 3:
                    continue
                ring = _ccw(ring)
                if ring[:, 0].max() < x0 or ring[:, 0].min() > x1 or ring[:, 1].max() < y0 or ring[:, 1].min() > y1:
                    continue
                hs = [_ccw(_dedupe(h)) for h in holes if len(_dedupe(h)) >= 3]
                verts = np.concatenate([ring] + hs)
                ends = np.cumsum([len(ring)] + [len(h) for h in hs]).astype(np.uint32)
                try:
                    tri = earcut.triangulate_float64(verts, ends).reshape(-1, 3)
                except Exception:
                    continue
                z = terrain_height(verts[:, 0], verts[:, 1]) + 0.15
                for a, b, c in tri:
                    tris.append((*verts[a], z[a], *verts[b], z[b], *verts[c], z[c]))
        self.tris = np.array(tris, np.float64).reshape(-1, 9)
        Tt = self.tris
        self.xmin = Tt[:, [0, 3, 6]].min(1); self.xmax = Tt[:, [0, 3, 6]].max(1)
        self.ymin = Tt[:, [1, 4, 7]].min(1); self.ymax = Tt[:, [1, 4, 7]].max(1)
        self.den = (Tt[:, 4] - Tt[:, 7]) * (Tt[:, 0] - Tt[:, 6]) + (Tt[:, 6] - Tt[:, 3]) * (Tt[:, 1] - Tt[:, 7])
        self.den = np.where(np.abs(self.den) < 1e-9, np.nan, self.den)

    def _eval(self, tr_idx, x, y):
        """Max cap height over triangles tr_idx for points x, y (broadcast: tris x points)."""
        Tt = self.tris[tr_idx]
        ax, ay, az, bx, by, bz, cx, cy, cz = [Tt[:, k][:, None] for k in range(9)]
        d = self.den[tr_idx][:, None]
        l1 = ((by - cy) * (x[None] - cx) + (cx - bx) * (y[None] - cy)) / d
        l2 = ((cy - ay) * (x[None] - cx) + (ax - cx) * (y[None] - cy)) / d
        l3 = 1.0 - l1 - l2
        inside = (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
        zz = np.where(inside, l1 * az + l2 * bz + l3 * cz, -np.inf)
        return zz.max(axis=0) if len(tr_idx) else np.full(len(x), -np.inf)

    def __call__(self, x, y):
        from src.core.common import terrain_height
        from src.core.ground import ground_height, inside_region
        x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
        scalar = x.ndim == 0
        x = np.atleast_1d(x).ravel(); y = np.atleast_1d(y).ravel()
        z = np.asarray(terrain_height(x, y), np.float64).copy()
        # inside the detail region the ground is the shared raster (src/core/ground.py): same surface as the
        # dense mesh, the rave, the press layer and the set dressing. The park-cap search below only matters
        # for the coarse caps outside it.
        det = inside_region(x, y)
        if det.any():
            z[det] = ground_height(x[det], y[det])
        if len(self.tris) == 0 or det.all():
            return float(z[0]) if scalar else z
        if len(x) <= 64:
            for i in range(len(x)):
                if det[i]:
                    continue
                cand = np.where((self.xmin <= x[i]) & (self.xmax >= x[i]) & (self.ymin <= y[i]) & (self.ymax >= y[i]))[0]
                if len(cand):
                    z[i] = max(z[i], float(self._eval(cand, x[i:i + 1], y[i:i + 1])[0]))
        else:
            order = np.argsort(x); xs = x[order]; ys = y[order]; zs = z[order]
            for k in range(len(self.tris)):
                a = np.searchsorted(xs, self.xmin[k]); b = np.searchsorted(xs, self.xmax[k], side="right")
                if b <= a:
                    continue
                sl = slice(a, b)
                m = (ys[sl] >= self.ymin[k]) & (ys[sl] <= self.ymax[k])
                if not m.any():
                    continue
                idx = np.arange(a, b)[m]
                idx = idx[~det[order][idx]]
                if not len(idx):
                    continue
                zz = self._eval(np.array([k]), xs[idx], ys[idx])
                zs[idx] = np.maximum(zs[idx], zz)
            z[order] = zs
        return float(z[0]) if scalar else z


# ------------------------------------------------------------------ vectorised geometry
_CUBE_FACES = []
for _n, _axes in (((0, 0, 1), (0, 1)), ((0, 0, -1), (1, 0)), ((1, 0, 0), (1, 2)), ((-1, 0, 0), (2, 1)),
                  ((0, 1, 0), (2, 0)), ((0, -1, 0), (0, 2))):
    _CUBE_FACES.append((np.array(_n, np.float64), _axes))


def cubes(cx, cy, cz, size, mat, seed, p0=0.0, p1=0.0, sz=None):
    """Axis-aligned cubes (centre bottom at cz) as a (n*36, 12) vertex array; vectorised."""
    from src.architecture.city import STRIDE
    cx = np.asarray(cx, np.float64); n = len(cx)
    if n == 0:
        return np.zeros((0, STRIDE), np.float32)
    cy = np.asarray(cy, np.float64); cz = np.asarray(cz, np.float64)
    size = np.broadcast_to(np.asarray(size, np.float64), (n,))
    szz = size if sz is None else np.broadcast_to(np.asarray(sz, np.float64), (n,))
    seed = np.broadcast_to(np.asarray(seed, np.float64), (n,))
    p0 = np.broadcast_to(np.asarray(p0, np.float64), (n,)); p1 = np.broadcast_to(np.asarray(p1, np.float64), (n,))
    C = np.stack([cx, cy, cz + szz / 2], axis=1)                       # (n,3) centres
    half = np.stack([size / 2, size / 2, szz / 2], axis=1)
    V = np.zeros((n, 6, 6, STRIDE), np.float32)
    for fi, (nrm, (a, b)) in enumerate(_CUBE_FACES):
        base = C + half * nrm[None]
        ea = np.zeros(3); ea[a] = 1.0
        eb = np.zeros(3); eb[b] = 1.0
        corners = [(-1, -1), (1, -1), (1, 1), (-1, -1), (1, 1), (-1, 1)]
        for k, (sa, sb) in enumerate(corners):
            p = base + half * (ea * sa + eb * sb)[None]
            V[:, fi, k, 0:3] = p
            V[:, fi, k, 3:6] = nrm
            V[:, fi, k, 6] = (sa * 0.5 + 0.5) * size; V[:, fi, k, 7] = (sb * 0.5 + 0.5) * szz
    V[..., 8] = mat
    V[..., 9] = seed[:, None, None]; V[..., 10] = p0[:, None, None]; V[..., 11] = p1[:, None, None]
    return V.reshape(-1, STRIDE)


# ------------------------------------------------------------------ periodic primitives
def harmonic(tt, k, phase):
    """sin of an integer harmonic of the loop: exactly periodic over T."""
    return np.sin(TWO_PI_T * k * tt + phase)


def window(tt, t0, rise, hold, fall):
    """Smooth 0->1->0 envelope starting at t0 (vectorised in tt or in t0)."""
    a = np.asarray(tt - t0, np.float64)
    up = np.clip(a / max(rise, 1e-6), 0.0, 1.0)
    up = up * up * (3 - 2 * up)
    dn = np.clip((a - rise - hold) / max(fall, 1e-6), 0.0, 1.0)
    dn = dn * dn * (3 - 2 * dn)
    return up * (1.0 - dn)


def staircase(tt, times, step, width):
    """Sum of smooth steps (police line advancing in jolts)."""
    out = np.zeros_like(np.asarray(tt, np.float64))
    for t0 in times:
        u = np.clip((tt - t0) / width, 0.0, 1.0)
        out = out + step * u * u * (3 - 2 * u)
    return out
