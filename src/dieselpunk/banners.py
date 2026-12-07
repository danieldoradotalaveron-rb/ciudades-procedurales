"""Vertical faction banners (2 x 8 m cloth) hung from facades and from free-standing
poles, plus shorter torn ones.

    banner(pos, facing, faction, height=8.0, width=2.0, torn=False, seed=0.0)
        -> (N,12) cloth geometry (both faces emitted, so culling state is irrelevant)
    pole_banner(pos_ground, facing, faction, ...)   -> banner + pole + cross-bar
    place_banners(feats, n_east=14, n_west=14, seed=1830, cam_xy=..., spec=cfg["dieselpunk"]["banners"])
        -> (N,12) all banners: facade clusters around the spec's centres (in the Paris scene: EAST around the
           Champ de Mars west edge fire, WEST around the Passy fire and the Trocadero) and pole banners in pairs
           along the spec's axis (Paris: the Champ de Mars axis). No spec, no banners.

uv: u across the width 0..1, v along the height 0..1 (1 = top bar). Materials
48 / 49 (see shader_snippets.glsl); p0 = wave phase, p1 = 1 for torn banners.
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, _dedupe, _ccw, _polygon_area, building_height
from src.core.common import rng
from src.core.ground import ground_height as terrain_height   # the shared rendered ground (src/core/ground.py)
from . import geom as G
from .materials import EAST, WEST, BANNER, HULL, METAL

_EMPTY = np.zeros((0, STRIDE), np.float32)
FACTIONS = {"east": EAST, "west": WEST}


def banner(pos, facing, faction, height=8.0, width=2.0, torn=False, seed=0.0, cols=4, rows=8, wave=0.12):
    """Cloth hanging from the top edge centred at `pos` (top centre), its front face
    pointing along the horizontal unit vector `facing`. Gentle wind ripple baked into the
    mesh; torn banners get a ragged bottom edge and a couple of missing cells."""
    pos = np.asarray(pos, np.float64)
    f = np.asarray([facing[0], facing[1], 0.0], np.float64); f /= np.linalg.norm(f)
    side = np.array([-f[1], f[0], 0.0])              # left-to-right across the cloth as seen from the front
    r = np.random.default_rng(int(seed * 1e6) & 0xFFFFFFFF)
    mat = BANNER[faction]
    phase = float(r.random())
    # vertex grid (rows+1) x (cols+1); row 0 = top bar, hanging down
    H = height
    pts = np.zeros((rows + 1, cols + 1, 3))
    for i in range(rows + 1):
        v = i / rows
        z = -v * H
        sag = wave * H * 0.25 * math.sin(v * math.pi * 1.5 + phase * 6.283) * v       # the lower part flaps out
        for j in range(cols + 1):
            u = j / cols
            ripple = wave * 0.5 * math.sin(u * math.pi * 2 + v * 5.0 + phase * 6.283) * v
            pts[i, j] = pos + side * ((u - 0.5) * width) + f * (sag + ripple) + np.array([0, 0, z])
    bottom = np.full(cols, rows)
    holes = set()
    if torn:
        for j in range(cols):
            bottom[j] = rows - r.integers(0, max(1, rows // 3))
        for _ in range(r.integers(1, 3)):
            holes.add((int(r.integers(rows // 3, rows - 1)), int(r.integers(0, cols))))
    parts = []
    for i in range(rows):
        for j in range(cols):
            if i >= bottom[j] or (i, j) in holes:
                continue
            p00, p01, p10, p11 = pts[i, j], pts[i, j + 1], pts[i + 1, j], pts[i + 1, j + 1]
            u0, u1 = j / cols, (j + 1) / cols
            v0, v1 = 1 - i / rows, 1 - (i + 1) / rows
            parts.append(G.quad(p10, p11, p01, p00, mat, seed, phase, 1.0 if torn else 0.0,
                                uvs=((u0, v1), (u1, v1), (u1, v0), (u0, v0)), outward=f, double=True))
        # ragged triangle flaps under torn columns
        if torn:
            for j in range(cols):
                if bottom[j] == i + 1 and bottom[j] < rows:
                    a, b = pts[i + 1, j], pts[i + 1, j + 1]
                    tip = 0.5 * (a + b) + np.array([0, 0, -H / rows * 0.6]) + f * 0.05
                    parts.append(G.quad(a, tip, b, 0.5 * (a + b), mat, seed, phase, 1.0,
                                        uvs=((j / cols, 1 - (i + 1) / rows), ((j + 0.5) / cols, 1 - (i + 1.6) / rows),
                                             ((j + 1) / cols, 1 - (i + 1) / rows), ((j + 0.5) / cols, 1 - (i + 1) / rows)),
                                        outward=f, double=True))
    # top bar (dark metal / wood)
    hull = HULL[faction]
    parts.append(G.beam(pos + side * (-width / 2 - 0.15), pos + side * (width / 2 + 0.15), 0.08, hull, seed, 0.0, METAL))
    return G.cat(parts)


def pole_banner(pos_ground, facing, faction, height=8.0, width=2.0, torn=False, seed=0.0, pole_h=11.0):
    """Free-standing pole with a cross-bar and a banner hung from it."""
    pg = np.asarray(pos_ground, np.float64)
    hull = HULL[faction]
    f = np.asarray([facing[0], facing[1], 0.0]); f /= np.linalg.norm(f)
    top = pg + np.array([0, 0, pole_h])
    parts = [G.beam(pg, top, 0.22, hull, seed, 0.0, METAL),
             G.beam(top - f * 0.3 + np.array([0, 0, -0.4]), top + f * 1.3 + np.array([0, 0, -0.4]), 0.08, hull, seed, 0.0, METAL),
             banner(top + f * 1.25 + np.array([0, 0, -0.5]), f, faction, height, width, torn, seed)]
    return G.cat(parts)


# ------------------------------------------------------------- placement
def _facade_slots(feats, centre, r_min, r_max, cam_xy, seed_rng, min_len=7.0, max_slots=200, style=None):
    """Candidate (top-centre position, outward facing, wall height) on building walls that
    face the camera, inside the annulus [r_min, r_max] around `centre`."""
    cx0, cy0 = centre
    slots = []
    for i, fb in enumerate(feats["buildings"]):
        tags = fb["tags"]
        rings = [fb["coords"]] if fb["type"] == "way" else fb.get("outers", [])
        if not rings or tags.get("man_made") == "tower":
            continue
        ring = np.asarray(rings[0], np.float64)
        c = ring.mean(axis=0)
        d = math.hypot(c[0] - cx0, c[1] - cy0)
        if d < r_min or d > r_max:
            continue
        ring = _dedupe(ring)
        if len(ring) < 3:
            continue
        ring = _ccw(ring)
        if abs(_polygon_area(ring)) < 40:
            continue
        r = rng(1830, 11, i)                      # same stream the city builder uses -> same heights
        h = building_height(tags, r, d, style)          # the same heights the city was built with
        if h < 9.0:
            continue
        gz = float(terrain_height(c[0], c[1]))
        n = len(ring)
        for k in range(n):
            a, b = ring[k], ring[(k + 1) % n]
            e = b - a; L = float(np.hypot(*e))
            if L < min_len:
                continue
            nrm = np.array([e[1], -e[0]]) / L          # outward for CCW
            mid = 0.5 * (a + b)
            to_cam = np.asarray(cam_xy) - mid
            if np.dot(nrm, to_cam) / (np.linalg.norm(to_cam) + 1e-9) < 0.25:
                continue                               # wall not facing the camera
            t = seed_rng.uniform(0.3, 0.7)
            p = a + e * t + nrm * 0.45
            slots.append((np.array([p[0], p[1], gz + h - 0.6]), nrm, h))
        if len(slots) > max_slots * 4:
            break
    return slots


def place_banners(feats, n_east=14, n_west=14, seed=1830, cam_xy=(0.0, 0.0), torn_fraction=0.3, spec=None, style=None):
    """All banners of the scene, placed from `spec` (cfg["dieselpunk"]["banners"]):

        "clusters": [{"centre": [x, y], "r_min": m, "r_max": m, "faction": "east" | "west",
                      "div": k (default 1), "min": n (default 0)}, ...]
            facade banners on camera-facing walls in the annulus; count = max(min, n_<faction> // div)
        "poles": {"origin": [x, y], "axis": [dx, dy], "stations_m": [...], "offset_m": m, "jitter_m": m,
                  "faction": "east" | "west", "torn_scale": f, "height_m": m, "torn_height_m": m}
            pairs of pole banners flanking the axis at each station
    No spec (or an empty one) builds no banners."""
    spec = spec or {}
    r = rng(seed, 77)
    parts = []
    budget = {EAST: n_east, WEST: n_west}
    jobs = []
    for c in spec.get("clusters", []):
        faction = FACTIONS[c["faction"]]
        jobs.append((tuple(c["centre"]), c["r_min"], c["r_max"], faction,
                     max(int(c.get("min", 0)), budget[faction] // int(c.get("div", 1)))))
    for centre, r0, r1, faction, n in jobs:
        slots = _facade_slots(feats, centre, r0, r1, cam_xy, r, style=style)
        if not slots:
            continue
        idx = r.permutation(len(slots))[:n]
        for j in idx:
            p, nrm, h = slots[j]
            torn = r.random() < torn_fraction
            hgt = min(8.0, h - 3.0) if not torn else min(5.5, h - 4.0) * r.uniform(0.7, 1.0)
            parts.append(banner(p, nrm, faction, hgt, 2.0, torn, float(r.random())))
    # pole banners: pairs flanking an axis (in the Paris scene the Champ de Mars axis, tower -> Ecole Militaire, SE)
    poles = spec.get("poles")
    if poles:
        origin = np.asarray(poles.get("origin", (0.0, 0.0)), np.float64)
        axis = np.array(poles["axis"], np.float64); axis /= np.linalg.norm(axis)
        lat = np.array([axis[1], -axis[0]])
        off, jit = float(poles["offset_m"]), float(poles.get("jitter_m", 3.0))
        pf = FACTIONS[poles.get("faction", "east")]
        ts = float(poles.get("torn_scale", 0.6))
        hh, th = float(poles.get("height_m", 8.0)), float(poles.get("torn_height_m", 5.0))
        for s in poles["stations_m"]:
            for sgn in (1, -1):
                g = origin + axis * s + lat * (sgn * off) + r.normal(0, jit, 2)
                gz = float(terrain_height(g[0], g[1]))
                facing = np.asarray(cam_xy) - g; facing /= np.linalg.norm(facing)
                torn = r.random() < torn_fraction * ts
                parts.append(pole_banner((g[0], g[1], gz), facing, pf, hh if not torn else th, 2.0, torn, float(r.random())))
    return G.cat(parts) if parts else _EMPTY.copy()


if __name__ == "__main__":
    from src.architecture.city import load_features
    from src.core.common import load_config
    v = place_banners(load_features(), spec=load_config().get("dieselpunk", {}).get("banners"))
    print("banners:", len(v), "verts", "mats", np.unique(v[:, 8]))
