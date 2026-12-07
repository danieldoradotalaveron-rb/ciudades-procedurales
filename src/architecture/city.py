"""
Procedural Parisian architecture from OpenStreetMap footprints.

Every building becomes: limestone walls (per-facade UVs in metres so the
shader can draw windows / balconies / weathering), a zinc mansard roof (inset
ring + flat top), seeded chimneys and antennas. Buildings near large fires are
flagged as burning/burnt. Output is a packed vertex array cached on disk.

Vertex layout (float32):
  pos.xyz | nrm.xyz | uv.xy | mat | seed | p0 | p1
  mat  : material id (see MATERIALS)
  seed : per-building pseudo random in [0,1)
  p0   : building height (m)        p1 : damage / burning state
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import mapbox_earcut as earcut

from src.core.common import ROOT, terrain_height, rng, to_local

MATERIALS = {
    "ground": 1, "road": 2, "water": 3, "park": 4, "facade": 5, "roof": 6, "chimney": 7,
    "tower": 8, "person": 9, "torch": 10, "vehicle": 11, "drone": 12, "barricade": 13,
    "bridge": 14, "emergency": 15, "burnt": 16, "far_building": 17, "glass_tower": 18,
    "antenna": 19, "tower_lamp": 20, "fire_core": 21, "police": 22, "shield": 23, "drone_lamp": 24,
}
STRIDE = 12
BROKEN_TOP = 90                                    # broken concrete (src/architecture/instancer.py DETAIL_MATERIALS)


def _polygon_area(c):
    x, y = c[:, 0], c[:, 1]
    return 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)


def _ccw(c):
    return c if _polygon_area(c) > 0 else c[::-1]


def _dedupe(c):
    c = np.asarray(c, dtype=np.float64)
    if len(c) > 1 and np.allclose(c[0], c[-1]):
        c = c[:-1]
    keep = [0]
    for i in range(1, len(c)):
        if np.linalg.norm(c[i] - c[keep[-1]]) > 0.05:
            keep.append(i)
    return c[keep]


def extrude_ring(ring, z0, z1, mat, seed, p0, p1, uv_scale=1.0, u_start=0.0):
    """Walls of a closed ring between z0 (per-vertex array or scalar) and z1."""
    n = len(ring)
    z0 = np.broadcast_to(np.asarray(z0, dtype=np.float64), (n,))
    out = np.zeros((n * 6, STRIDE), np.float32)
    u = u_start
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        d = b - a
        L = float(np.hypot(*d))
        if L < 1e-6:
            continue
        nx, ny = d[1] / L, -d[0] / L  # outward normal for CCW ring
        za0, zb0 = z0[i], z0[(i + 1) % n]
        quad = [
            (a[0], a[1], za0, u, 0.0), (b[0], b[1], zb0, u + L, 0.0), (b[0], b[1], z1, u + L, z1 - zb0),
            (a[0], a[1], za0, u, 0.0), (b[0], b[1], z1, u + L, z1 - zb0), (a[0], a[1], z1, u, z1 - za0),
        ]
        for k, (x, y, z, uu, vv) in enumerate(quad):
            out[i * 6 + k] = (x, y, z, nx, ny, 0.0, uu * uv_scale, vv * uv_scale, mat, seed, p0, p1)
        u += L
    return out[np.any(out[:, 3:6] != 0, axis=1)]


def cap_polygon(ring, z, mat, seed, p0, p1, holes=()):
    """Flat triangulated cap (roof / ground polygon) at height z (scalar or per-vertex func)."""
    rings = [ring] + list(holes)
    verts = np.concatenate(rings).astype(np.float64)
    ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    try:
        tri = earcut.triangulate_float64(verts, ends)
    except Exception:
        return np.zeros((0, STRIDE), np.float32)
    if len(tri) == 0:
        return np.zeros((0, STRIDE), np.float32)
    pts = verts[tri]
    zz = z(pts[:, 0], pts[:, 1]) if callable(z) else np.full(len(pts), z)
    out = np.zeros((len(pts), STRIDE), np.float32)
    out[:, 0] = pts[:, 0]; out[:, 1] = pts[:, 1]; out[:, 2] = zz
    out[:, 5] = 1.0
    out[:, 6] = pts[:, 0]; out[:, 7] = pts[:, 1]
    out[:, 8] = mat; out[:, 9] = seed; out[:, 10] = p0; out[:, 11] = p1
    return out


def box(cx, cy, z0, sx, sy, sz, mat, seed, p0=0.0, p1=0.0, rot=0.0):
    c, s = math.cos(rot), math.sin(rot)
    hx, hy = sx / 2, sy / 2
    ring = np.array([[-hx, -hy], [hx, -hy], [hx, hy], [-hx, hy]])
    ring = ring @ np.array([[c, s], [-s, c]]) + np.array([cx, cy])
    walls = extrude_ring(ring, z0, z0 + sz, mat, seed, p0, p1)
    top = cap_polygon(ring, z0 + sz, mat, seed, p0, p1)
    return np.concatenate([walls, top])


def beam(a, b, thickness, mat, seed=0.0, p0=0.0, p1=0.0):
    """Square-section beam between 3D points a and b."""
    a = np.asarray(a, np.float64); b = np.asarray(b, np.float64)
    d = b - a
    L = np.linalg.norm(d)
    if L < 1e-6:
        return np.zeros((0, STRIDE), np.float32)
    d /= L
    helper = np.array([0, 0, 1.0]) if abs(d[2]) < 0.9 else np.array([1.0, 0, 0])
    u = np.cross(d, helper); u /= np.linalg.norm(u)
    v = np.cross(d, u)
    h = thickness / 2
    corners = [a + u * h + v * h, a - u * h + v * h, a - u * h - v * h, a + u * h - v * h]
    faces = []
    for i in range(4):
        c0, c1 = corners[i], corners[(i + 1) % 4]
        n = np.cross(c1 - c0, d); n /= (np.linalg.norm(n) + 1e-9)
        q = [c0, c1, c1 + d * L, c0, c1 + d * L, c0 + d * L]
        for p in q:
            faces.append((*p, *n, 0.0, 0.0, mat, seed, p0, p1))
    return np.array(faces, np.float32)


# --------------------------------------------------------------------------- buildings
def building_height(tags, seed_rng, dist, style=None):
    """Height (m): OSM height, else OSM levels, else the city style's typical heights (src/architecture/city_style.py)."""
    if style is None:
        from src.architecture.city_style import GENERIC as style
    if "height" in tags:
        try:
            return float(str(tags["height"]).replace("m", "").strip())
        except ValueError:
            pass
    if "building:levels" in tags:
        try:
            lv = float(tags["building:levels"])
            return style["levels"]["floor_m"] * lv + style["levels"]["extra_m"]
        except ValueError:
            pass
    kind = tags.get("building", "yes")
    if kind in ("house", "detached", "garage", "shed", "roof"):
        return seed_rng.uniform(5, 10)
    hs = style["heights"]
    if hs["mode"] == "choice":
        return seed_rng.choice(hs["values"], p=hs["p"]) + seed_rng.uniform(-hs["jitter_m"], hs["jitter_m"])
    base = float(hs["by_use"].get(kind, hs["default"]))
    return base * (1.0 + seed_rng.uniform(-hs["jitter_frac"], hs["jitter_frac"]))


def build_city(cfg: dict, feats: dict, cam_xy, view_dir, fire_sources):
    """Return dict of vertex arrays per draw group."""
    seed = cfg["seed"]
    bld_verts = []
    chim_verts = []
    far_verts = []
    glass_verts = []
    half_angle = math.radians(cfg["geo"]["half_angle_deg"] + 2.0)
    n_built = 0
    burning_ids = []
    from src.architecture.city_style import building_damage, city_style
    style = city_style(cfg)
    roof_style = style["roof"]
    from src.geography.heights import load as load_heights
    imputed = load_heights(cfg)
    rep = [lm.get("replaces_osm", {}) for lm in cfg.get("landmarks", [])]
    skip_ids = {i for r in rep for i in r.get("ids", [])}
    skip_names = [n for r in rep for n in r.get("names_contain", [])]
    # an osm_extrude landmark *is* that OSM building: draw it once, as the landmark
    skip_names += [lm["osm_name"] for lm in cfg.get("landmarks", []) if lm.get("type") == "osm_extrude" and lm.get("osm_name")]
    for i, f in enumerate(feats["buildings"]):
        rings = [f["coords"]] if f["type"] == "way" else f["outers"]
        tags = f["tags"]
        # footprints of landmarks the scene builds procedurally (landmarks[].replaces_osm), and OSM towers
        if f["id"] in skip_ids or tags.get("man_made") == "tower" or any(n in tags.get("name", "") for n in skip_names):
            continue
        r = rng(seed, 11, i)
        bseed = float(r.random())
        for ring in rings:
            ring = _dedupe(ring)
            if len(ring) < 3:
                continue
            ring = _ccw(ring)
            cx, cy = ring.mean(axis=0)
            rel = np.array([cx, cy]) - cam_xy
            dist = float(np.hypot(*rel))
            # frustum culling in plan view (generous)
            ang = math.atan2(rel[1], rel[0])
            dang = (ang - view_dir + math.pi) % (2 * math.pi) - math.pi
            if dist > 320 and abs(dang) > half_angle:
                continue
            area = abs(_polygon_area(ring))
            if area < 12:
                continue
            h = building_height(tags, r, dist, style)
            if f["id"] in imputed and "height" not in tags and "building:levels" not in tags:
                h = imputed[f["id"]]                       # estimated from the neighbours (src/geography/heights.py)
            gz = float(terrain_height(cx, cy))
            # damage & burning state
            burn = 0.0
            for fs in fire_sources:
                d = math.hypot(cx - fs["x"], cy - fs["y"])
                if d < fs["radius"] * 1.05:
                    burn = max(burn, 1.0)
                elif d < fs["radius"] * 2.2:
                    burn = max(burn, 0.55 * (1 - (d - fs["radius"]) / (fs["radius"] * 1.2)))
            damage = float(np.clip(r.beta(1.4, 4.0) * 0.9 + burn * 0.5, 0, 1))
            h, dmg_floor, broken_top = building_damage(style, seed, i, h)      # city_style.damage (none: intact)
            damage = max(damage, dmg_floor)
            if burn >= 1.0:
                burning_ids.append(i)
            is_tall = h > 45
            if dist > 4200 and not is_tall:
                # far city: simple extrusion, cheap material
                v = extrude_ring(ring, gz, gz + h, MATERIALS["far_building"], bseed, h, damage)
                far_verts.append(v)
                far_verts.append(cap_polygon(ring, gz + h, MATERIALS["far_building"], bseed, h, damage))
                continue
            if is_tall and dist > 3000:
                # La Defense / Front de Seine style towers
                v = extrude_ring(ring, gz, gz + h, MATERIALS["glass_tower"], bseed, h, damage)
                glass_verts.append(v)
                glass_verts.append(cap_polygon(ring, gz + h, MATERIALS["glass_tower"], bseed, h, damage))
                continue
            mat_wall = MATERIALS["burnt"] if burn >= 1.0 else MATERIALS["facade"]
            wall_top = gz + h
            roof_h = 0.0 if (is_tall or burn >= 1.0 and r.random() < 0.6) else min(roof_style["max_m"], roof_style["height_frac"] * h)
            if roof_style["style"] == "flat" or broken_top:
                roof_h = 0.0
            bld_verts.append(extrude_ring(ring, gz, wall_top, mat_wall, bseed, h, damage))
            if roof_h > 0.5 and area > 60:
                # mansard: ring scaled towards centroid, sloped band + flat zinc top; pitched: a low hip almost to a ridge
                if roof_style["style"] == "pitched":
                    inset = 0.42 * math.sqrt(area)
                    scale = max(0.12, 1 - inset / math.sqrt(area))
                    roof_h = min(roof_h, inset * math.tan(math.radians(roof_style["pitch_deg"])))
                else:
                    inset = min(2.6, 0.18 * math.sqrt(area))
                    scale = max(0.55, 1 - inset / math.sqrt(area))
                inner = (ring - [cx, cy]) * scale + [cx, cy]
                n = len(ring)
                slope = np.zeros((n * 6, STRIDE), np.float32)
                for k in range(n):
                    a, b = ring[k], ring[(k + 1) % n]
                    a2, b2 = inner[k], inner[(k + 1) % n]
                    d = b - a; L = float(np.hypot(*d)) + 1e-9
                    nx, ny = d[1] / L, -d[0] / L
                    nz = inset / (roof_h + 1e-6)
                    nn = np.array([nx, ny, nz]); nn /= np.linalg.norm(nn)
                    quad = [(a, wall_top, 0, 0), (b, wall_top, L, 0), (b2, wall_top + roof_h, L, roof_h),
                            (a, wall_top, 0, 0), (b2, wall_top + roof_h, L, roof_h), (a2, wall_top + roof_h, 0, roof_h)]
                    for q, (p, z, uu, vv) in enumerate(quad):
                        slope[k * 6 + q] = (p[0], p[1], z, nn[0], nn[1], nn[2], uu, vv, MATERIALS["roof"], bseed, h, damage)
                bld_verts.append(slope)
                bld_verts.append(cap_polygon(inner, wall_top + roof_h, MATERIALS["roof"], bseed, h, damage))
                top_z = wall_top + roof_h
                # chimneys along the inner ring (only within ~2.5 km, they are tiny beyond)
                if dist < 2600:
                    n_ch = int(np.clip(area / 110, 1, 7))
                    for _ in range(n_ch):
                        k = r.integers(0, n)
                        t = r.random()
                        p = inner[k] * (1 - t) + inner[(k + 1) % n] * t
                        p = p * 0.93 + np.array([cx, cy]) * 0.07
                        w = r.uniform(0.9, 1.6)
                        chim_verts.append(box(p[0], p[1], top_z - 0.3, w, w * r.uniform(1.4, 2.6), r.uniform(1.6, 3.2),
                                              MATERIALS["chimney"], bseed, h, damage, rot=math.atan2(*(inner[(k + 1) % n] - inner[k])[::-1])))
                    if dist < 1500 and r.random() < 0.35:
                        p = inner.mean(axis=0) + r.normal(0, 2.0, 2)
                        chim_verts.append(beam((p[0], p[1], top_z), (p[0], p[1], top_z + r.uniform(2.5, 6.0)), 0.18, MATERIALS["antenna"], bseed))
            else:
                cap_mat = MATERIALS["burnt"] if burn >= 1 else (BROKEN_TOP if broken_top else MATERIALS["roof"])
                bld_verts.append(cap_polygon(ring, wall_top, cap_mat, bseed, h, damage))
            n_built += 1
    print(f"[city] built {n_built} detailed buildings, {len(burning_ids)} burning")
    out = {
        "buildings": np.concatenate(bld_verts) if bld_verts else np.zeros((0, STRIDE), np.float32),
        "chimneys": np.concatenate(chim_verts) if chim_verts else np.zeros((0, STRIDE), np.float32),
        "far": np.concatenate(far_verts) if far_verts else np.zeros((0, STRIDE), np.float32),
        "glass": np.concatenate(glass_verts) if glass_verts else np.zeros((0, STRIDE), np.float32),
    }
    return out


# --------------------------------------------------------------------------- ground / roads / water
ROAD_WIDTH = {"motorway": 22, "trunk": 20, "primary": 26, "secondary": 18, "tertiary": 14,
              "residential": 10, "unclassified": 9, "living_street": 7, "pedestrian": 8, "rail": 12}


def ribbon(coords, width, z_fn, mat, seed, lift=0.25, p0=0.0, p1=0.0):
    c = np.asarray(coords, np.float64)
    if len(c) < 2:
        return np.zeros((0, STRIDE), np.float32)
    out = []
    for i in range(len(c) - 1):
        a, b = c[i], c[i + 1]
        d = b - a; L = np.hypot(*d)
        if L < 0.5:
            continue
        n = np.array([-d[1], d[0]]) / L * (width / 2)
        quad = [a - n, b - n, b + n, a + n]
        z = [z_fn(p[0], p[1]) + lift for p in quad]
        tri = [0, 1, 2, 0, 2, 3]
        for k in tri:
            p = quad[k]
            out.append((p[0], p[1], z[k], 0, 0, 1, p[0], p[1], mat, seed, p0, p1))
    # every segment shorter than 0.5 m (a degenerate OSM way): an empty (0, STRIDE) block, not a 1-D array
    return np.array(out, np.float32).reshape(-1, STRIDE)


def _grid_mesh(X, Y, Z, N=None, p0=0.0):
    """Two triangles per cell of a height grid -> STRIDE-12 vertices (mat ground, uv = world xy)."""
    c00 = np.stack([X[:-1, :-1], Y[:-1, :-1], Z[:-1, :-1]], -1)
    c10 = np.stack([X[:-1, 1:], Y[:-1, 1:], Z[:-1, 1:]], -1)
    c01 = np.stack([X[1:, :-1], Y[1:, :-1], Z[1:, :-1]], -1)
    c11 = np.stack([X[1:, 1:], Y[1:, 1:], Z[1:, 1:]], -1)
    tris = np.stack([c00, c10, c11, c00, c11, c01], -2).reshape(-1, 3)
    out = np.zeros((len(tris), STRIDE), np.float32)
    out[:, :3] = tris; out[:, 6:8] = tris[:, :2]
    if N is None:
        out[:, 5] = 1.0
    else:
        n00, n10, n01, n11 = N[:-1, :-1], N[:-1, 1:], N[1:, :-1], N[1:, 1:]
        out[:, 3:6] = np.stack([n00, n10, n11, n00, n11, n01], -2).reshape(-1, 3)
    out[:, 8] = MATERIALS["ground"]; out[:, 10] = p0
    return out


def build_ground(cfg, feats, cam_xy, view_dir):
    from src.core.ground import MESH_STEP, detail_region, ground_map, inside_region
    from src.core.scene import context
    seed = cfg["seed"]
    gm = ground_map(feats, seed)
    rx0, ry0, rx1, ry1 = detail_region()
    tg = context().terrain_grid
    # terrain: coarse 60 m grid everywhere except the detail region, which gets a dense 2.5 m mesh
    # displaced by the ground raster (undulation, lawn beds, allees, kerb steps) with real normals
    xs = np.arange(tg["x0"], tg["x1"], tg["step_m"])
    ys = np.arange(tg["y0"], tg["y1"], tg["step_m"])
    X, Y = np.meshgrid(xs, ys)
    Z = terrain_height(X, Y) - 0.05
    coarse = _grid_mesh(X, Y, Z)
    cx = coarse[:, 0].reshape(-1, 6).mean(1); cy = coarse[:, 1].reshape(-1, 6).mean(1)   # per-triangle centroid
    keep = ~inside_region(cx, cy)
    coarse = coarse[np.repeat(keep, 6)]
    xd = np.arange(rx0, rx1 + 1e-6, MESH_STEP)
    yd = np.arange(ry0, ry1 + 1e-6, MESH_STEP)
    Xd, Yd = np.meshgrid(xd, yd)
    Zd = gm.height(Xd, Yd)
    # normals from the raster gradient, sampled at the mesh vertices
    Nr = gm.normal()
    Nd = np.stack([gm._bilinear(Nr[..., k], Xd, Yd) for k in range(3)], -1)
    Nd /= np.linalg.norm(Nd, axis=-1, keepdims=True)
    dense = _grid_mesh(Xd, Yd, Zd, Nd, p0=1.0)                 # p0 = 1: detailed ground (samples t_ground)
    ground = np.concatenate([coarse, dense]).astype(np.float32)
    print(f"[ground] coarse {len(coarse)} verts, dense {len(dense)} verts ({MESH_STEP} m over {rx1-rx0:.0f}x{ry1-ry0:.0f} m)")

    roads, water, parks, bridges = [], [], [], []
    zf = lambda x, y: float(terrain_height(x, y))

    def in_region_way(c):
        c = np.asarray(c, np.float64)
        return bool(inside_region(c[:, 0], c[:, 1]).mean() > 0.5)

    for i, f in enumerate(feats["roads"]):
        t = f["tags"]
        cls = t.get("highway") or ("rail" if t.get("railway") == "rail" else None)
        if cls is None or f["type"] != "way":
            continue
        w = ROAD_WIDTH.get(cls, 9)
        if cls == "rail":
            roads.append(ribbon(f["coords"], w, zf, MATERIALS["ground"], 0.3, lift=0.1))
            continue
        lift = 0.3
        if t.get("bridge") == "yes":
            roads.append(ribbon(f["coords"], w + 4, lambda x, y: 0.0, MATERIALS["bridge"], float(rng(seed, 5, i).random()), lift=7.0, p0=w))
            roads.append(ribbon(f["coords"], w, lambda x, y: 0.0, MATERIALS["road"], 0.0, lift=7.4))
        elif in_region_way(f["coords"]):
            continue                                           # drawn by the dense mesh + ground raster
        else:
            roads.append(ribbon(f["coords"], w, zf, MATERIALS["road"], float(rng(seed, 5, i).random()), lift=lift, p0=w))
    for i, f in enumerate(feats["land"]):
        t = f["tags"]
        rings = [f["coords"]] if f["type"] == "way" else f.get("outers", [])
        holes = [] if f["type"] == "way" else f.get("inners", [])
        is_water = t.get("natural") == "water" or t.get("waterway") == "riverbank"
        is_park = t.get("leisure") in ("park", "garden") or t.get("landuse") in ("grass", "cemetery")
        is_bridge = t.get("man_made") == "bridge"
        for ring in rings:
            ring = _dedupe(ring)
            if len(ring) < 3:
                continue
            ring = _ccw(ring)
            hs = [_ccw(_dedupe(h)) for h in holes if len(_dedupe(h)) >= 3]
            if is_water:
                water.append(cap_polygon(ring, 0.0, MATERIALS["water"], 0.0, 0.0, 0.0, holes=hs))
            elif is_park:
                if in_region_way(ring):
                    continue                                   # the dense mesh carries the lawns / allees
                parks.append(cap_polygon(ring, lambda x, y: terrain_height(x, y) + 0.15, MATERIALS["park"], 0.0, 0.0, 0.0, holes=hs))
            elif is_bridge:
                bridges.append(cap_polygon(ring, 7.5, MATERIALS["bridge"], 0.0, 0.0, 0.0))
                bridges.append(extrude_ring(ring, 1.0, 7.5, MATERIALS["bridge"], 0.0, 0.0, 0.0))
    cat = lambda L: np.concatenate(L) if L else np.zeros((0, STRIDE), np.float32)
    return {"terrain": ground, "roads": cat(roads), "water": cat(water), "parks": cat(parks), "bridges": cat(bridges)}


def load_features():
    from src.core.scene import context
    return json.loads(context().paths.features.read_text())
