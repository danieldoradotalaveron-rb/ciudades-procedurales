"""Set dressing on the detailed ground: tree rows, dead lamp posts, benches, bins, rubble, burnt cars.

Everything is placed from the ground raster (src/core/ground.py) - classes, carriageway distance, the OSM
road polylines - and stands on `ground_height()`, the same surface the mesh, the crowds, the armour and the
rave use. Static geometry, uploaded once as the "dressing" draw group.

Materials (G-buffer ids, see gbuffer.frag):
    62 tree        p0 = trunk height (m)   p1 = burnt 0..1      seed per tree
    63 lamp post   p0 = post height (m)    p1 = 0 dead, 1 flickering, 2 steady dim
    64 furniture   p1 = 0 bench (wood slats), 1 bin, 2 rubble (stone / concrete lumps)
    59 scorched metal (press layer) for the burnt car shells
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, box
from src.core.common import rng
from src.core.ground import (ground_map, ground_height, inside_region, CLS_GRAVEL, CLS_PAVEMENT, CLS_COBBLE,
                             CLS_ASPHALT, CLS_LAWN, CLS_WATER)

MAT_TREE, MAT_LAMP, MAT_FURNITURE, MAT_CAR = 62, 63, 64, 59


def arena_axis(cfg):
    """(origin (2,), axis yaw rad) of the open-space axis, scene.json::ground.arena {origin: [x, y], yaw_deg}
    (e.g. the Champ de Mars axis, tower -> Ecole Militaire, in the Paris film); None when absent."""
    a = cfg.get("ground", {}).get("arena")
    if not a:
        return None
    return np.asarray(a.get("origin", [0.0, 0.0]), np.float64), math.radians(a["yaw_deg"])


def _cat(parts):
    return np.concatenate(parts).astype(np.float32) if parts else np.zeros((0, STRIDE), np.float32)


def _clear(p, avoid):
    return all(math.hypot(p[0] - a[0], p[1] - a[1]) > a[2] for a in avoid)


def _lane_clear(p, lane, clear_m):
    if lane is None or len(lane) == 0:
        return True
    d = lane - np.asarray(p)[None]
    return float(np.hypot(d[:, 0], d[:, 1]).min()) > clear_m


def tree(x, y, r, burnt=0.0, scale=1.0):
    """Low-poly tree: trunk box + 2-3 canopy boxes (bare / burnt ones keep a stub of canopy)."""
    gz = float(ground_height(x, y))
    seed = float(r.random())
    h = r.uniform(3.6, 5.6) * scale
    tw = r.uniform(0.32, 0.5) * scale
    parts = [box(x, y, gz - 0.1, tw, tw, h + 0.1, MAT_TREE, seed, p0=h, p1=burnt, rot=r.uniform(0, 3.14))]
    n_can = 1 if burnt > 0.6 else int(r.integers(2, 4))
    csz = (1.2 if burnt > 0.6 else 1.0) * scale
    for k in range(n_can):
        sx = r.uniform(2.2, 4.2) * csz * (0.45 if burnt > 0.6 else 1.0)
        sy = sx * r.uniform(0.7, 1.1)
        sz = r.uniform(1.6, 2.8) * csz * (0.5 if burnt > 0.6 else 1.0)
        ox, oy = r.normal(0, 0.8 * scale, 2)
        z0 = gz + h - sz * 0.55 + r.uniform(-0.3, 0.9) * scale
        parts.append(box(x + ox, y + oy, z0, sx, sy, sz, MAT_TREE, seed, p0=h, p1=burnt + 0.5, rot=r.uniform(0, 3.14)))
    return _cat(parts)


def lamp_post(x, y, toward, r, lit):
    gz = float(ground_height(x, y))
    h = r.uniform(6.5, 8.0)
    seed = float(r.random())
    parts = [box(x, y, gz - 0.05, 0.22, 0.22, h, MAT_LAMP, seed, p0=h, p1=lit)]
    hx, hy = x + toward[0] * 0.7, y + toward[1] * 0.7
    parts.append(box(hx, hy, gz + h - 0.35, 0.55, 0.32, 0.38, MAT_LAMP, seed, p0=0.0, p1=lit,
                     rot=math.atan2(toward[1], toward[0])))
    return _cat(parts)


def bench(x, y, yaw, r):
    gz = float(ground_height(x, y))
    return box(x, y, gz + 0.05, 1.8, 0.55, 0.42, MAT_FURNITURE, float(r.random()), p0=0.42, p1=0.0, rot=yaw)


def bin_(x, y, r):
    gz = float(ground_height(x, y))
    return box(x, y, gz, 0.55, 0.55, 1.0, MAT_FURNITURE, float(r.random()), p0=1.0, p1=1.0, rot=r.uniform(0, 3.14))


def rubble_patch(x, y, r, n=None):
    gz0 = float(ground_height(x, y))
    n = int(r.integers(5, 10)) if n is None else n
    parts = []
    for _ in range(n):
        ox, oy = r.normal(0, 1.6, 2)
        s = r.uniform(0.35, 1.2)
        gz = float(ground_height(x + ox, y + oy))
        parts.append(box(x + ox, y + oy, gz - 0.05, s, s * r.uniform(0.6, 1.0), s * r.uniform(0.35, 0.7), MAT_FURNITURE,
                         float(r.random()), p0=s, p1=2.0, rot=r.uniform(0, 3.14)))
    return _cat(parts)


def burnt_car(x, y, yaw, r):
    gz = float(ground_height(x, y))
    seed = float(r.random())
    parts = [box(x, y, gz + 0.25, 4.3, 1.8, 0.95, MAT_CAR, seed, p0=1.0, p1=1.0, rot=yaw),
             box(x - 0.3 * math.cos(yaw), y - 0.3 * math.sin(yaw), gz + 1.2, 2.1, 1.6, 0.62, MAT_CAR, seed, p0=1.0, p1=1.0, rot=yaw)]
    return _cat(parts)


def build_dressing(cfg, feats, avoid=(), lane_pts=None, fires=()):
    """Static set-dressing vertices. `avoid`: (x, y, r) zones kept clear (statue, rave, barricade fires...);
    `lane_pts`: (N,2) points of the armour lane (kept clear by 9 m); `fires`: (x, y, r) of the big fires
    (trees within 2.5 r are burnt)."""
    gm = ground_map(feats, cfg["seed"])
    r = rng(cfg["seed"], 95)
    avoid = list(avoid)
    parts = []
    counts = dict(trees=0, lamps=0, benches=0, bins=0, rubble=0, cars=0)

    def burnt_at(p):
        b = 0.0
        for fx, fy, fr in fires:
            d = math.hypot(p[0] - fx, p[1] - fy)
            b = max(b, float(np.clip(1.0 - (d - fr * 1.1) / (fr * 1.6), 0.0, 1.0)))
        return b

    def ok_tree_spot(p):
        if not inside_region(p[0], p[1]):
            return False
        k = int(gm.klass(p[0], p[1]))
        return k in (CLS_GRAVEL, CLS_PAVEMENT, CLS_COBBLE) and gm.road_distance(p[0], p[1]) > 1.5 and _clear(p, avoid) \
            and _lane_clear(p, lane_pts, 9.0)

    # ---- the arena (open space along ground.arena): tree rows flanking its central lawns and along the side
    # allees, scene.json::ground.tree_rows {laterals_m, s_m: [s0, s1, step], bench_every, bench_min_lateral_m,
    # bench_offset_m, bin_every, bin_phase, bin_offset_m}
    arena = arena_axis(cfg)
    rows = cfg.get("ground", {}).get("tree_rows") if arena is not None else None
    if arena is not None:
        o, a_yaw = arena
        ax = np.array([math.cos(a_yaw), math.sin(a_yaw)]); nr = np.array([ax[1], -ax[0]])
    if rows:
        s0, s1, ds = rows["s_m"]
        be, bmin, boff = rows.get("bench_every", 0), rows.get("bench_min_lateral_m", 0.0), rows.get("bench_offset_m", 0.0)
        ne, nph, noff = rows.get("bin_every", 0), rows.get("bin_phase", 0), rows.get("bin_offset_m", 0.0)
        for lat in rows["laterals_m"]:
            for s in np.arange(s0, s1, ds):
                p = o + ax * s + nr * lat + r.normal(0, 0.7, 2)
                if not ok_tree_spot(p):
                    continue
                b = burnt_at(p)
                parts.append(tree(p[0], p[1], r, burnt=b))
                counts["trees"] += 1
                k = int(round(s / ds))
                if be and k % be == 0 and abs(lat) > bmin:
                    q = p - nr * np.sign(lat) * boff
                    if ok_tree_spot(q):
                        parts.append(bench(q[0], q[1], a_yaw, r)); counts["benches"] += 1
                if ne and k % ne == nph:
                    q = p + ax * noff
                    if ok_tree_spot(q):
                        parts.append(bin_(q[0], q[1], r)); counts["bins"] += 1
    # ---- quays: a row of trees on the bank side of the quai roads; lamp posts along every carriageway
    lamp_n = 0
    for c, wd, k in (gm.roads_xy or []):
        if k != CLS_ASPHALT:
            continue
        name = ""
        seg = np.diff(c, axis=0); L = np.hypot(seg[:, 0], seg[:, 1]); total = L.sum()
        if total < 20:
            continue
        side = 1.0 if r.random() < 0.5 else -1.0
        for s in np.arange(14.0, total, 28.0):
            i = int(np.searchsorted(np.cumsum(L), s)); i = min(i, len(seg) - 1)
            s0 = np.cumsum(L)[i] - L[i]
            d = seg[i] / max(L[i], 1e-6); nrm = np.array([-d[1], d[0]])
            p = c[i] + d * (s - s0) + nrm * side * (wd / 2 + 1.1)
            if not inside_region(p[0], p[1]) or int(gm.klass(p[0], p[1])) in (CLS_WATER, CLS_ASPHALT) or not _clear(p, avoid):
                continue
            if lamp_n >= 700:
                break
            u = r.random()
            lit = 1.0 if u < 0.06 else (2.0 if u < 0.09 else 0.0)
            parts.append(lamp_post(p[0], p[1], -nrm * side, r, lit)); counts["lamps"] += 1; lamp_n += 1
        # bank-side trees on the quays (the road nearest the river)
        mid = c.mean(0)
        from src.core.common import river_distance
        if 20.0 < float(river_distance(mid[0], mid[1])) < 60.0:
            for s in np.arange(5.0, total, 10.0):
                i = int(np.searchsorted(np.cumsum(L), s)); i = min(i, len(seg) - 1)
                s0 = np.cumsum(L)[i] - L[i]
                d = seg[i] / max(L[i], 1e-6); nrm = np.array([-d[1], d[0]])
                for sd in (1.0, -1.0):
                    p = c[i] + d * (s - s0) + nrm * sd * (wd / 2 + 4.0)
                    if float(river_distance(p[0], p[1])) < float(river_distance(mid[0], mid[1])) and ok_tree_spot(p):
                        parts.append(tree(p[0], p[1], r, burnt=burnt_at(p), scale=1.1)); counts["trees"] += 1
                        break
    # ---- rubble and burnt cars on the carriageways, denser near the fires and the barricades
    road_pts = []
    for c, wd, k in (gm.roads_xy or []):
        if k != CLS_ASPHALT:
            continue
        seg = np.diff(c, axis=0); L = np.hypot(seg[:, 0], seg[:, 1])
        for i in range(len(seg)):
            n = max(1, int(L[i] / 12))
            for q in range(n):
                p = c[i] + seg[i] * (q + 0.5) / n
                yaw = math.atan2(seg[i][1], seg[i][0])
                lat = (wd / 2 - 2.6) * (1.0 if r.random() < 0.5 else -1.0) * r.uniform(0.3, 1.0)
                p = p + np.array([-math.sin(yaw), math.cos(yaw)]) * lat
                if inside_region(p[0], p[1]) and int(gm.klass(p[0], p[1])) == CLS_ASPHALT and _clear(p, avoid) and _lane_clear(p, lane_pts, 12.0):
                    road_pts.append((p[0], p[1], yaw))
    road_pts = np.array(road_pts) if road_pts else np.zeros((0, 3))
    if len(road_pts):
        w = np.ones(len(road_pts))
        for fx, fy, fr in list(fires) + [(a[0], a[1], a[2] * 3) for a in avoid]:
            d = np.hypot(road_pts[:, 0] - fx, road_pts[:, 1] - fy)
            w += 6.0 * np.exp(-(d / (fr * 2.5 + 40.0)) ** 2)
        idx = r.choice(len(road_pts), size=min(70, len(road_pts)), replace=False, p=w / w.sum())
        for j, i in enumerate(idx):
            x, y, yaw = road_pts[i]
            if j < 12:
                parts.append(burnt_car(x, y, yaw + r.normal(0, 0.25), r)); counts["cars"] += 1
            else:
                parts.append(rubble_patch(x, y, r)); counts["rubble"] += 1
    # a few rubble / debris patches on the arena allees too (abandoned barricade material),
    # scene.json::ground.arena_rubble {count, s_m: [s0, s1], half_width_m}
    rub = cfg.get("ground", {}).get("arena_rubble") if arena is not None else None
    for _ in range(rub["count"] if rub else 0):
        s = r.uniform(*rub["s_m"]); lat = r.uniform(-rub["half_width_m"], rub["half_width_m"])
        p = o + ax * s + nr * lat
        if ok_tree_spot(p):
            parts.append(rubble_patch(p[0], p[1], r, n=int(r.integers(3, 7)))); counts["rubble"] += 1
    out = _cat(parts)
    print(f"[dressing] {counts}  -> {len(out)} verts")
    return out
