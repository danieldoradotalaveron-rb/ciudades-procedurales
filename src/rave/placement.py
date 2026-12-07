"""Rendered-ground height and film-camera projection shared by the rave, weather and preview tools.

Where the rave goes is a placement request (`scene.json::rave.centre` may be {"place": {...}}, solved by
src/core/placement.py); this module no longer holds candidates of its own.

    python -m src.rave.placement          # ranks placements for the rave's default request in the active scene
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import load_config, camera_state, look_matrices, terrain_height
from src.core.scene import context, paths

FILM_S = 15.0
ASPECT = 9.0 / 16.0
RING_M = 20.0                             # radius of the dance floor (must stay inside the frame too)
# the rave's default placement request (a dark open patch, lower / right of frame, figures 3-6 art px tall)
DEFAULT_REQUEST = {"band": "low", "x": [0.55, 0.95], "dark": True, "on": "open", "far_from": {"fires": 80, "landmark": 60},
                   "distance_m": [350, 800], "radius_m": RING_M, "prefer_distance_m": 600}


# ----------------------------------------------------------------------------- rendered ground
def _park_cap_triangles():
    """The park caps named in `scene.json::place.surface_parks`, exactly as build_ground() triangulates them
    (earcut over the OSM ring, z = terrain + 0.15 at the ring vertices only). The big triangles float up to a few
    metres above the terrain model, so anything standing on such a lawn must use *this* surface."""
    if "_park_tri" in _CACHE:
        return _CACHE["_park_tri"]
    from src.architecture.city import cap_polygon, _ccw, _dedupe
    tris = []
    for ring in _park_polygons():
        cap = cap_polygon(_ccw(_dedupe(ring)), lambda x, y: terrain_height(x, y) + 0.15, 4, 0.0, 0.0, 0.0)
        tris.append(cap[:, :3].astype(np.float64).reshape(-1, 3, 3))
    _CACHE["_park_tri"] = np.concatenate(tris) if tris else None
    return _CACHE["_park_tri"]


def _park_polygons():
    import json
    names = context().place.get("surface_parks", [])
    if not names:
        return []
    feats = json.loads(paths().features.read_text())
    out = []
    for name in names:
        for w in feats["land"]:
            if w["tags"].get("name") == name and w["type"] == "way":
                out.append(np.asarray(w["coords"], np.float64))
                break
    return out


def ground_height(x, y):
    """Height of the rendered ground. Inside the detail region (src/core/ground.py) this is the shared ground raster
    the dense mesh is displaced by; outside it, the coarse park cap where the point is on a surface park, terrain_height
    elsewhere. Vectorised."""
    from src.core.ground import ground_height as detailed, inside_region
    x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
    shp = np.broadcast(x, y).shape
    P = np.stack([np.broadcast_to(x, shp).ravel(), np.broadcast_to(y, shp).ravel()], 1)
    z = np.asarray(terrain_height(P[:, 0], P[:, 1]), np.float64).copy()
    det = inside_region(P[:, 0], P[:, 1])
    if det.any():
        z[det] = detailed(P[det, 0], P[det, 1])
    tri = None if det.all() else _park_cap_triangles()
    if tri is not None and len(P):
        a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
        v0 = (b - a)[:, :2]; v1 = (c - a)[:, :2]
        d00 = (v0 * v0).sum(1); d01 = (v0 * v1).sum(1); d11 = (v1 * v1).sum(1)
        den = d00 * d11 - d01 * d01
        ok_t = np.abs(den) > 1e-9
        v2 = P[:, None, :] - a[None, :, :2]                         # (N,T,2)
        d20 = (v2 * v0[None]).sum(2); d21 = (v2 * v1[None]).sum(2)
        v = (d11 * d20 - d01 * d21) / np.where(ok_t, den, 1.0)
        w = (d00 * d21 - d01 * d20) / np.where(ok_t, den, 1.0)
        u = 1.0 - v - w
        inside = (u >= -1e-6) & (v >= -1e-6) & (w >= -1e-6) & ok_t[None]
        hit = inside.any(1) & ~det
        ti = inside.argmax(1)
        zc = u[np.arange(len(P)), ti] * a[ti, 2] + v[np.arange(len(P)), ti] * b[ti, 2] + w[np.arange(len(P)), ti] * c[ti, 2]
        z = np.where(hit, zc, z)
    return z.reshape(shp) if shp else float(z[0])


# ----------------------------------------------------------------------------- projection
def film_camera(cfg, t_s):
    """camera_state + look_matrices for film time t_s (seconds, loop of 15 s), portrait 9:16."""
    cam = camera_state(cfg, (t_s % FILM_S) / FILM_S)
    view, proj, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"],
                                               ASPECT, cam["near"], cam["far"])
    return cam, view, proj, fwd, right, up


def project(cfg, t_s, pts):
    """World points (N,3) -> (sx, sy, dist) with sx,sy in frame fractions (0,0 = top-left)
    and dist the view-space depth (m). Points behind the camera get dist < 0."""
    cam, view, proj, fwd, right, up = film_camera(cfg, t_s)
    P = np.asarray(pts, np.float64).reshape(-1, 3)
    h = np.c_[P, np.ones(len(P))] @ (proj @ view).T
    w = h[:, 3]
    ndc = h[:, :2] / np.where(np.abs(w) < 1e-9, 1e-9, w)[:, None]
    sx = ndc[:, 0] * 0.5 + 0.5
    sy = 1.0 - (ndc[:, 1] * 0.5 + 0.5)
    return np.stack([sx, sy, w], axis=1)


def figure_px(dist_m, cfg, height_m=1.8):
    """Height in art pixels (output grid / pixel_scale) of a figure at dist_m."""
    px_per_rad = (cfg["output"]["height"] / cfg["output"]["pixel_scale"]) / (2.0 * math.tan(math.radians(cfg["camera"]["vfov_deg"]) / 2))
    return height_m / dist_m * px_per_rad


_CACHE: dict = {}


if __name__ == "__main__":
    from src.core.placement import solve
    cfg = load_config()
    best, ranked = solve(cfg, DEFAULT_REQUEST, use_cache=False)
    for r in ranked:
        print(r)
    print("best:", best)
