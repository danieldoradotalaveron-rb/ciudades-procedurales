"""Placement solver: put something where the film needs it, in any city, by criteria instead of coordinates.

    "centre": {"place": {"band": "low", "x": [0.55, 0.9], "dark": true, "on": "open",
                         "far_from": {"fires": 80, "landmark": 60}, "distance_m": [350, 800], "radius_m": 20}}

Candidates are ground points of the scene on a 5 m raster (OSM buildings and water excluded; `on` keeps lawns /
parks, open squares, roads or anything). Each one is projected with the film camera every 0.5 s of the loop and
scored:

    band / x / y       screen window it must stay in for the whole loop ("low" = lower third, "mid", "high")
    radius_m           its footprint must stay in frame too (a dance floor, a statue base)
    text               off the statement block (scene.json::text block_top .. safe_bottom) unless "text": false
    dark               low irradiance from the film's fires over the loop
    far_from           metres from the fires / the hero landmark
    distance_m         camera distance band (sets how big a figure reads)
    visible            (default true) not hidden behind buildings / terrain from the camera: a 2.5D ray test over a
                       height raster of the OSM buildings and the relief
    see_height_m       (default 1.5) the height above the ground that must be seen: a person 1.5, a fire or a blast
                       column 20-40 (it shows above the roofs where a figure would be hidden)
    at_s               the moments that matter (e.g. an event's time): the window and the visibility are judged at
                       those times only, instead of over the whole loop
    clear_focus        {"radius_m": 60, "plume": "plain", "margin": 0.03}: the smoke plume a large fire of that
                       radius and kind raises from the point (src/smoke/plumes.py: height by kind, widening and drifting
                       with smoke.wind like the shader's) must not cross the hero landmark's frame box, so the smoke
                       frames the focus. The resolver adds it to every fires.large placement request ("clear_focus":
                       false turns it off)
                       instead of hiding it (a low camera looking up sees every plume across the landmark)

`solve` returns the best point and the ranked table; results are cached by content in the scene cache, so the
resolver can call it on every load (src/scene/resolve.py turns {"place": {...}} into [x, y]).
"""
from __future__ import annotations

import hashlib
import json
import math

import numpy as np

STEP_M = 5.0
TIMES = np.arange(0.0, 15.0, 0.5)
BANDS = {"low": (2 / 3, 0.97), "mid": (1 / 3, 2 / 3), "high": (0.03, 1 / 3)}


def project(cfg, t_norm, P):
    """Public: world points P (N, 3) -> (sx, sy, w) with the film camera at loop time t_norm (0..1); sx, sy are
    frame fractions (0, 0 = top-left), w > 0 in front of the camera. Stable API for tools (src/agent)."""
    return _project(cfg, t_norm, np.asarray(P, np.float64).reshape(-1, 3))


def unproject(cfg, t_norm, sx, sy, max_m=20000.0):
    """Public: screen point(s) (frame fractions, 0, 0 = top-left) -> world point on the relief (N, 3); NaN where the ray
    misses the ground (sky). The inverse of project() for ground points."""
    from src.core.common import camera_state, look_matrices, terrain_height
    o = cfg["output"]
    cam = camera_state(cfg, t_norm)
    view, proj, *_ = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], o["width"] / o["height"],
                                   cam["near"], cam["far"], roll=cam.get("roll", 0.0))
    inv = np.linalg.inv(proj @ view)
    sx = np.atleast_1d(np.asarray(sx, np.float64)); sy = np.atleast_1d(np.asarray(sy, np.float64))
    ndc = np.stack([sx * 2 - 1, (1 - sy) * 2 - 1, np.ones_like(sx), np.ones_like(sx)], 1)
    far = ndc @ inv.T
    far = far[:, :3] / far[:, 3:4]
    C = cam["pos"][None, :]
    D = far - C
    D /= np.linalg.norm(D, axis=1, keepdims=True)
    ts = np.concatenate([np.linspace(1.0, 2000.0, 400), np.linspace(2000.0, max_m, 200)[1:]])
    out = np.full((len(sx), 3), np.nan)
    for i in range(len(sx)):
        Q = C[0] + D[i][None, :] * ts[:, None]
        below = Q[:, 2] <= np.asarray(terrain_height(Q[:, 0], Q[:, 1]))
        if not below.any():
            continue
        k = int(np.argmax(below))
        lo, hi = (ts[k - 1] if k else 0.0), ts[k]
        for _ in range(30):                               # bisection to ~cm
            mid = 0.5 * (lo + hi)
            q = C[0] + D[i] * mid
            if q[2] <= float(terrain_height(q[0], q[1])):
                hi = mid
            else:
                lo = mid
        out[i] = C[0] + D[i] * hi
    return out


def _project(cfg, t_norm, P):
    from src.core.common import camera_state, look_matrices
    o = cfg["output"]
    cam = camera_state(cfg, t_norm)
    view, proj, *_ = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], o["width"] / o["height"],
                                   cam["near"], cam["far"], roll=cam.get("roll", 0.0))
    h = np.c_[P, np.ones(len(P))] @ (proj @ view).T
    w = h[:, 3]
    ndc = h[:, :2] / np.where(np.abs(w) < 1e-9, 1e-9, w)[:, None]
    return ndc[:, 0] * 0.5 + 0.5, 1.0 - (ndc[:, 1] * 0.5 + 0.5), w


def _rasters(feats, x0, y0, nx, ny):
    """uint8 masks on the candidate raster: blocked (buildings, water), park, open square, road."""
    import cv2
    blocked = np.zeros((ny, nx), np.uint8); park = blocked.copy(); square = blocked.copy(); road = blocked.copy()

    def poly(mask, coords):
        pts = ((np.asarray(coords, np.float64) - (x0, y0)) / STEP_M).astype(np.int32)
        if len(pts) >= 3:
            cv2.fillPoly(mask, [pts], 1)

    for f in feats.get("buildings", []):
        for ring in ([f["coords"]] if f["type"] == "way" else f.get("outers", [])):
            poly(blocked, ring)
    for f in feats.get("land", []):
        t = f["tags"]
        rings = [f["coords"]] if f["type"] == "way" else f.get("outers", [])
        if t.get("natural") == "water" or t.get("waterway") == "riverbank":
            for ring in rings:
                poly(blocked, ring)
        elif t.get("leisure") in ("park", "garden") or t.get("landuse") in ("grass",):
            for ring in rings:
                poly(park, ring)
        elif t.get("place") == "square" or t.get("highway") == "pedestrian" or t.get("area") == "yes":
            for ring in rings:
                poly(square, ring)
    for f in feats.get("roads", []):
        if f["type"] != "way" or not f["tags"].get("highway"):
            continue
        pts = ((np.asarray(f["coords"], np.float64) - (x0, y0)) / STEP_M).astype(np.int32)
        cv2.polylines(road, [pts], False, 1, thickness=2)
    return blocked, park, square, road


def _height_raster(cfg, feats, x0, y0, nx, ny):
    """Top of the world (m) on the candidate raster for occlusion tests: the relief, and every OSM building at the
    height the city builder gives it (same per-building seed, city style, imputed heights and roof)."""
    import cv2
    from src.architecture.city import building_height
    from src.architecture.city_style import city_style
    from src.core.common import rng, terrain_height
    from src.geography.heights import load as load_heights
    style = city_style(cfg)
    roof = style["roof"]
    imputed = load_heights(cfg)
    seed = cfg["seed"]
    top = np.full((ny, nx), -1e9, np.float32)
    # the buildings the city builder leaves out (landmarks' own footprints, OSM towers) are not in the way either
    rep = [lm.get("replaces_osm", {}) for lm in cfg.get("landmarks", [])]
    skip_ids = {i for r in rep for i in r.get("ids", [])}
    skip_names = [n for r in rep for n in r.get("names_contain", [])]
    skip_names += [lm["osm_name"] for lm in cfg.get("landmarks", []) if lm.get("type") == "osm_extrude" and lm.get("osm_name")]
    for i, f in enumerate(feats.get("buildings", [])):
        rings = [f["coords"]] if f["type"] == "way" else f.get("outers", [])
        if not rings or len(rings[0]) < 3:
            continue
        t = f["tags"]
        if f["id"] in skip_ids or t.get("man_made") == "tower" or any(n in t.get("name", "") for n in skip_names):
            continue
        r = rng(seed, 11, i)
        r.random()                                         # bseed, drawn first by build_city
        h = building_height(t, r, 0.0, style)
        if f["id"] in imputed and "height" not in t and "building:levels" not in t:
            h = imputed[f["id"]]
        from src.architecture.city_style import building_damage
        h, _, broken = building_damage(style, seed, i, h)
        rh = 0.0 if roof["style"] == "flat" or h > 45 or broken else min(roof["max_m"], roof["height_frac"] * h)
        c = np.asarray(rings[0], np.float64)
        z = float(terrain_height(*c.mean(axis=0))) + h + rh
        for ring in rings:
            pts = ((np.asarray(ring, np.float64) - (x0, y0)) / STEP_M).astype(np.int32)
            if len(pts) >= 3:
                cv2.fillPoly(top, [pts], z)
    gy, gx = np.mgrid[0:ny, 0:nx]
    ground = np.asarray(terrain_height(x0 + (gx + 0.5) * STEP_M, y0 + (gy + 0.5) * STEP_M), np.float32)
    return np.maximum(ground, top)


def _visibility(cfg, P, times, top, x0, y0, samples=40):
    """Fraction of `times` at which each point of P (N, 3) is seen from the film camera over the height raster."""
    from src.core.common import camera_state
    ny, nx = top.shape
    seen = np.zeros(len(P))
    s = np.linspace(0.03, 0.96, samples)[None, :, None]           # along camera -> point, short of the point
    for t in times:
        C = camera_state(cfg, (t % 15.0) / 15.0)["pos"]
        Q = C[None, None, :] + s * (P[:, None, :] - C[None, None, :])
        ix = np.clip(((Q[..., 0] - x0) / STEP_M).astype(int), 0, nx - 1)
        iy = np.clip(((Q[..., 1] - y0) / STEP_M).astype(int), 0, ny - 1)
        blocked = (top[iy, ix] > Q[..., 2] + 0.5).any(axis=1)
        seen += ~blocked
    return seen / max(len(times), 1)


def _fire_lights(cfg, feats, t):
    from src.core.common import camera_state
    from src.fire.fires import FireSystem
    large = [f for f in cfg.get("fires", {}).get("large", []) if "x" in f]   # fires still being placed are left out
    key = ("fires", json.dumps([[f["x"], f["y"]] for f in large]), json.dumps(cfg["camera"], sort_keys=True, default=str))
    if key not in _MEMO:
        cam0 = camera_state(cfg, 0.0)
        c = dict(cfg, fires=dict(cfg.get("fires", {}), large=large))
        _MEMO[key] = FireSystem(c, feats["roads"], cam0["pos"][:2], cam0["yaw"])
    _MEMO["fires"] = _MEMO[key]
    lp, lc = _MEMO[key].lights(t)
    return lp, lc


_MEMO: dict = {}


def _focus_cover(cfg, feats, P, times, spec):
    """Fraction (N,) of samples of each point's rising column (ground to height_m, drifting with smoke.wind) that
    fall inside the hero landmark's screen box (+ margin), over `times`. 0 when the scene has no hero landmark."""
    hero = next((lm for lm in cfg.get("landmarks", []) if lm.get("role") == "hero" and "x" in lm), None)
    if hero is None:
        return np.zeros(len(P))
    from src.smoke.plumes import plume_height, plume_radius
    spec = spec if isinstance(spec, dict) else {}
    radius = float(spec.get("radius_m", 50.0))
    H = float(spec.get("height_m", plume_height({"radius": radius, "plume": spec.get("plume", "plain")})))
    m, r0 = float(spec.get("margin", 0.03)), radius * 1.1
    from src.core.scene import active_slug
    key = ("hero_box", active_slug(), json.dumps(hero, sort_keys=True, default=str))   # per scene and landmark spec
    if key not in _MEMO:
        from src.architecture.landmarks import landmark_geometry
        v = landmark_geometry(cfg, hero, feats)[:, :3]
        lo, hi = v.min(0), v.max(0)
        _MEMO[key] = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    corners = _MEMO[key]
    wind = np.asarray(cfg.get("smoke", {}).get("wind", (0.0, 0.0)), np.float64)[:2]
    ks = np.linspace(0.1, 1.0, 8)
    cover = np.zeros(len(P))
    from src.core.common import camera_state
    for t in times:
        tn = t / 15.0
        yaw = camera_state(cfg, tn)["yaw"]
        side = np.array([math.sin(yaw), -math.cos(yaw)])          # camera right in plan: the plume's visible width
        bx, by, bw = _project(cfg, tn, corners)
        if not (bw > 0).any():
            continue
        x0, x1, y0, y1 = bx.min() - m, bx.max() + m, by.min() - m, by.max() + m
        hit = np.zeros(len(P))
        n = 0
        for k in ks:
            z = H * k
            drift = wind * (0.45 * z + 0.001 * z * z)               # the shader's centreline
            for lat in (-1.0, 0.0, 1.0):
                off = side * lat * 0.8 * plume_radius(r0, z, H)
                Q = P + np.c_[np.full(len(P), drift[0] + off[0]), np.full(len(P), drift[1] + off[1]), np.full(len(P), z)]
                sx, sy, w = _project(cfg, tn, Q)
                hit += ((w > 0) & (sx > x0) & (sx < x1) & (sy > y0) & (sy < y1))
                n += 1
        cover = np.maximum(cover, hit / n)
    return cover


def _irradiance(cfg, feats, P, times):
    """Max over the loop of the fire irradiance proxy at points P (N, 3); same attenuation as lighting.frag."""
    E = np.zeros(len(P))
    lum_w = np.array([0.2126, 0.7152, 0.0722])
    for t in times:
        lp, lc = _fire_lights(cfg, feats, t)
        if not len(lp):
            continue
        L = lp[None, :, :3] - P[:, None, :]
        d = np.linalg.norm(L, axis=2) + 1e-6
        r = lp[None, :, 3]
        att = 1.0 / (1.0 + d * d / (r * r)) * (1.0 - np.clip((d - r * 10) / (r * 4), 0, 1))
        ndl = np.maximum((L[..., 2] / d + 0.25) / 1.25, 0.0)
        E = np.maximum(E, (att * ndl * (lc[None, :, :3] @ lum_w)).sum(1))
    return E


def _key(cfg, request):
    blocks = {k: cfg.get(k) for k in ("seed", "camera", "place", "fires", "landmarks", "output", "text")}
    return hashlib.sha256(json.dumps([blocks, request], sort_keys=True, default=str).encode()).hexdigest()[:16]


def solve(cfg: dict, request: dict, feats: dict | None = None, use_cache: bool = True, top: int = 5):
    """Best (x, y) for `request` and the ranked candidates [{x, y, score, ...}]."""
    from src.core.scene import paths
    cache = paths().cache / "placement" / f"{_key(cfg, request)}.json"
    if use_cache and cache.exists():
        d = json.loads(cache.read_text())
        return tuple(d["best"]), d["ranked"]
    if feats is None:
        feats = json.loads(paths().features.read_text())
    from src.core.common import camera_state
    from src.core.ground import ground_height
    cam0 = camera_state(cfg, 0.0)
    cx, cy = cam0["pos"][:2]
    dmin, dmax = request.get("distance_m", [150.0, 2500.0])
    x0, y0 = cx - dmax, cy - dmax
    nx = ny = int(2 * dmax / STEP_M)
    blocked, park, square, road = _rasters(feats, x0, y0, nx, ny)
    gy, gx = np.mgrid[0:ny, 0:nx]
    X = x0 + (gx.ravel() + 0.5) * STEP_M
    Y = y0 + (gy.ravel() + 0.5) * STEP_M
    on = request.get("on", "any")
    ok = blocked.ravel() == 0
    if on == "lawn":
        ok &= park.ravel() > 0
    elif on == "open":
        ok &= (park.ravel() > 0) | (square.ravel() > 0)
    elif on == "road":
        ok &= road.ravel() > 0
    dist = np.hypot(X - cx, Y - cy)
    ok &= (dist >= dmin) & (dist <= dmax)
    # frame test at t = 0 first (cheap), then over the whole loop
    Z = np.zeros_like(X)
    sx, sy, w = _project(cfg, 0.0, np.c_[X, Y, Z + 1.0])
    ok &= (w > 0) & (sx > -0.1) & (sx < 1.1) & (sy > -0.1) & (sy < 1.1)
    X, Y, dist = X[ok], Y[ok], dist[ok]
    if not len(X):
        raise ValueError(f"placement {request}: no candidate ground in view")
    Z = np.asarray(ground_height(X, Y), np.float64)
    P = np.c_[X, Y, Z + 1.0]
    y_lo, y_hi = BANDS[request["band"]] if "band" in request else tuple(request.get("y", (0.03, 0.97)))
    x_lo, x_hi = tuple(request.get("x", (0.03, 0.97)))
    o, txt = cfg["output"], cfg.get("text", {})
    text_band = (txt.get("block_top", o["height"]) / o["height"], txt.get("safe_bottom", o["height"]) / o["height"])
    rad = float(request.get("radius_m", 0.0))
    viol = np.zeros(len(X))
    on_text = np.zeros(len(X))
    times = np.asarray(request["at_s"], np.float64) if "at_s" in request else TIMES
    for t in times:
        tn = t / 15.0
        sx, sy, w = _project(cfg, tn, P)
        out = np.maximum(np.maximum(x_lo - sx, sx - x_hi), np.maximum(y_lo - sy, sy - y_hi))
        viol = np.maximum(viol, np.where(w > 0, np.maximum(out, 0.0), 1.0))
        if rad > 0:                                       # the footprint's near / far edges stay in frame
            for dx, dy in ((rad, 0), (-rad, 0), (0, rad), (0, -rad)):
                ex, ey, ew = _project(cfg, tn, P + np.array([dx, dy, 0.0]))
                e_out = np.maximum(np.maximum(0.01 - ex, ex - 0.99), np.maximum(0.01 - ey, ey - 0.99))
                viol = np.maximum(viol, np.where(ew > 0, np.maximum(e_out, 0.0), 1.0))
        if request.get("text", True):
            on_text = np.maximum(on_text, ((sy > text_band[0]) & (sy < text_band[1])).astype(float))
    score = viol * 100.0 + (viol > 0) * 50.0 + on_text * 5.0        # leaving the window is a hard constraint
    far = request.get("far_from", {})
    if "fires" in far:
        fires = [(f["x"], f["y"]) for f in cfg.get("fires", {}).get("large", []) if "x" in f]   # unsolved ones are not yet anywhere
        _fire_lights(cfg, feats, 0.0)                     # the fire system of this cfg (memoised by fire positions)
        fires += [(f["x"], f["y"]) for f in _MEMO["fires"].medium + _MEMO["fires"].small]
        if fires:
            F = np.asarray(fires, np.float64)
            dfire = np.min(np.hypot(X[:, None] - F[None, :, 0], Y[:, None] - F[None, :, 1]), axis=1)
            score += np.maximum(0.0, float(far["fires"]) - dfire) * 0.05
    if "landmark" in far:
        for lm in cfg.get("landmarks", []):
            if "x" in lm:
                dl = np.hypot(X - lm["x"], Y - lm["y"])
                score += np.maximum(0.0, float(far["landmark"]) - dl) * 0.05
    if request.get("clear_focus"):
        score += _focus_cover(cfg, feats, P, times, request["clear_focus"]) * 30.0
    # visibility and darkness only on the shortlist (the expensive terms)
    order = np.argsort(score)[: max(300, top)]
    vis = np.ones(len(X))
    if request.get("visible", True):
        top_r = _height_raster(cfg, feats, x0, y0, nx, ny)
        lift = np.array([0.0, 0.0, float(request.get("see_height_m", 1.5)) - 1.0])
        vis[:] = 0.0                                       # unchecked candidates count as hidden
        vis[order] = _visibility(cfg, P[order] + lift, times if "at_s" in request else TIMES[::3], top_r, x0, y0)
        score = score + (1.0 - vis) * 20.0                 # hidden behind the city: as bad as leaving the frame
        order = np.argsort(score)[: max(200, top)]
    E = np.zeros(len(X))
    if request.get("dark"):
        E[order] = _irradiance(cfg, feats, P[order], TIMES[::2])
        score = score + E * 10.0
    if "prefer_distance_m" in request:
        score += np.abs(dist - float(request["prefer_distance_m"])) * 0.002
    best = np.argsort(score)[:top]
    ranked = [{"x": round(float(X[i]), 1), "y": round(float(Y[i]), 1), "score": round(float(score[i]), 4),
               "dist_m": round(float(dist[i]), 1), "fits": bool(viol[i] == 0), "on_text": bool(on_text[i]),
               "visible": round(float(vis[i]), 2),
               "irradiance": round(float(E[i]), 4)} for i in best]
    result = (ranked[0]["x"], ranked[0]["y"])
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"request": request, "best": result, "ranked": ranked}, indent=1))
    return result, ranked


def figure_px(cfg, dist_m, height_m=1.8):
    """Height in art pixels of a figure at dist_m (how readable a placement is)."""
    o = cfg["output"]
    px_per_rad = (o["height"] / o.get("pixel_scale", 1)) / (2.0 * math.tan(math.radians(cfg["camera"]["vfov_deg"]) / 2))
    return height_m / dist_m * px_per_rad


def scatter(cfg: dict, spec: dict, feats: dict, seed: int):
    """Deterministic scatter of `spec["count"]` points on the visible ground, for the details instancer and the plane
    recipes. Returns (N, 4) [x, y, z, yaw_rad].

    spec: count, depth_m [d0, d1] (from the camera), on ("any" | "road" | "open" | "lawn"), x / y (screen window, default
    the whole frame) judged at at_s (seconds, one or a list; default t = 0), clear_landmark_m (25), spacing_m (0),
    yaw ("random" | "face_camera")."""
    from src.core.common import camera_state, rng
    from src.core.ground import ground_height
    at = spec.get("at_s")
    loop_s = cfg["output"]["frames"] / cfg["output"]["fps"]
    times = [0.0] if at is None else [float(v) for v in (at if isinstance(at, (list, tuple)) else [at])]
    cam = camera_state(cfg, (times[0] / loop_s) % 1.0)          # depth from the camera at the (first) instant
    cx, cy = cam["pos"][:2]
    d0, d1 = (float(v) for v in spec.get("depth_m", (5.0, 400.0)))
    step = min(STEP_M, max(0.5, d1 / 400.0))
    x0, y0 = cx - d1, cy - d1
    n = int(2 * d1 / step)
    import cv2
    blocked = np.zeros((n, n), np.uint8); park = blocked.copy(); square = blocked.copy(); road = blocked.copy()
    sc = lambda c: ((np.asarray(c, np.float64) - (x0, y0)) / step).astype(np.int32)
    for f in feats.get("buildings", []):
        for ring in ([f["coords"]] if f["type"] == "way" else f.get("outers", [])):
            if len(ring) >= 3:
                cv2.fillPoly(blocked, [sc(ring)], 1)
    for f in feats.get("land", []):
        t = f["tags"]
        for ring in ([f["coords"]] if f["type"] == "way" else f.get("outers", [])):
            if len(ring) < 3:
                continue
            if t.get("natural") == "water" or t.get("waterway") == "riverbank":
                cv2.fillPoly(blocked, [sc(ring)], 1)
            elif t.get("leisure") in ("park", "garden") or t.get("landuse") == "grass":
                cv2.fillPoly(park, [sc(ring)], 1)
            elif t.get("place") == "square" or t.get("highway") == "pedestrian":
                cv2.fillPoly(square, [sc(ring)], 1)
    for f in feats.get("roads", []):
        if f["type"] == "way" and f["tags"].get("highway"):
            cv2.polylines(road, [sc(f["coords"])], False, 1, thickness=max(1, int(6.0 / step)))
    gy, gx = np.mgrid[0:n, 0:n]
    X = x0 + (gx.ravel() + 0.5) * step
    Y = y0 + (gy.ravel() + 0.5) * step
    ok = blocked.ravel() == 0
    on = spec.get("on", "any")
    if on == "road":
        ok &= road.ravel() > 0
    elif on == "open":
        ok &= (park.ravel() > 0) | (square.ravel() > 0) | (road.ravel() > 0)
    elif on == "lawn":
        ok &= park.ravel() > 0
    dist = np.hypot(X - cx, Y - cy)
    ok &= (dist >= d0) & (dist <= d1)
    xs, ys = spec.get("x", (-0.02, 1.02)), spec.get("y", (-0.02, 1.04))
    # the screen window holds at at_s (the instant of a key, or several), else at t = 0
    for t in times:
        sx, sy, w = _project(cfg, (t / loop_s) % 1.0, np.c_[X, Y, np.zeros_like(X)])
        ok &= (w > 0) & (sx >= xs[0]) & (sx <= xs[1]) & (sy >= ys[0]) & (sy <= ys[1])
    clear = float(spec.get("clear_landmark_m", 25.0))
    for lm in cfg.get("landmarks", []):
        if "x" in lm:
            ok &= np.hypot(X - lm["x"], Y - lm["y"]) > clear
    X, Y = X[ok], Y[ok]
    r = rng(int(cfg["seed"]), 7001, int(seed))
    want = int(spec.get("count", 100))
    if not len(X) or want <= 0:
        return np.zeros((0, 4))
    order = r.permutation(len(X))
    spacing = float(spec.get("spacing_m", 0.0))
    if spacing > 0:
        keep, cells = [], set()
        for i in order:
            k = (int(X[i] // spacing), int(Y[i] // spacing))
            if k not in cells:
                cells.add(k); keep.append(i)
            if len(keep) >= want:
                break
        idx = np.array(keep, int)
    else:
        idx = order[:want]
    X, Y = X[idx] + (r.random(len(idx)) - 0.5) * step, Y[idx] + (r.random(len(idx)) - 0.5) * step
    Z = np.asarray(ground_height(X, Y), np.float64)
    if spec.get("yaw", "random") == "face_camera":
        yaw = np.arctan2(cy - Y, cx - X) + (r.random(len(X)) - 0.5) * 0.6
    else:
        yaw = r.random(len(X)) * 2 * np.pi
    return np.c_[X, Y, Z, yaw]


def camera_check(cfg: dict, feats: dict, times=None, near_m: float = 4.0) -> dict:
    """Does the film camera stay clear of the city and keep the hero in view over the loop? For rigs written by
    moods or agents (descents, crawls) that never look at the buildings around them.

    Returns {"min_clearance_m", "at_s" (where it is smallest), "inside" (times with the camera below a roof or the
    relief + near_m), "hero_visible" (fraction of times the hero's centre is seen), "hero_in_frame" (fraction in
    frame), "warnings": [...]}."""
    from src.core.common import camera_state
    times = TIMES if times is None else np.asarray(times, np.float64)
    loop_s = cfg["output"]["frames"] / cfg["output"]["fps"]
    C = np.array([camera_state(cfg, (t / loop_s) % 1.0)["pos"] for t in times])
    x0, y0 = C[:, 0].min() - 3000.0, C[:, 1].min() - 3000.0
    nx = int((C[:, 0].max() + 3000.0 - x0) / STEP_M) + 1
    ny = int((C[:, 1].max() + 3000.0 - y0) / STEP_M) + 1
    top = _height_raster(cfg, feats, x0, y0, nx, ny)
    ix = np.clip(((C[:, 0] - x0) / STEP_M).astype(int), 0, nx - 1)
    iy = np.clip(((C[:, 1] - y0) / STEP_M).astype(int), 0, ny - 1)
    # the worst roof / ground within a few metres of the camera (a lens just outside a wall still sees the wall)
    r = 1
    under = np.max([top[np.clip(iy + dy, 0, ny - 1), np.clip(ix + dx, 0, nx - 1)]
                    for dy in range(-r, r + 1) for dx in range(-r, r + 1)], axis=0)
    clear = C[:, 2] - under
    out = {"min_clearance_m": round(float(clear.min()), 1), "at_s": round(float(times[int(clear.argmin())]), 2),
           "inside": [round(float(t), 2) for t, c in zip(times, clear) if c < near_m], "warnings": []}
    if out["inside"]:
        out["warnings"].append(f"camera within {near_m:.0f} m of a roof or the ground at t = {out['inside'][:6]} s "
                               f"(min clearance {out['min_clearance_m']} m at {out['at_s']} s)")
    hero = next((lm for lm in cfg.get("landmarks", []) if lm.get("role") == "hero" and "x" in lm), None)
    if hero is not None:
        from src.core.common import terrain_height
        z = float(terrain_height(hero["x"], hero["y"])) + float(cfg["camera"].get("look_at", {}).get("z_m", 20.0))
        P = np.array([[hero["x"], hero["y"], z]])
        out["hero_visible"] = round(float(_visibility(cfg, P, times, top, x0, y0)[0]), 2)
        inside = 0
        for t in times:
            sx, sy, w = _project(cfg, (t / loop_s) % 1.0, P)
            inside += bool(w[0] > 0 and 0.0 <= sx[0] <= 1.0 and 0.0 <= sy[0] <= 1.0)
        out["hero_in_frame"] = round(inside / len(times), 2)
        if out["hero_visible"] < 0.7:
            out["warnings"].append(f"the hero is hidden behind the city {100 * (1 - out['hero_visible']):.0f} % of the loop")
        if out["hero_in_frame"] < 0.9:
            out["warnings"].append(f"the hero leaves the frame {100 * (1 - out['hero_in_frame']):.0f} % of the loop")
    return out
