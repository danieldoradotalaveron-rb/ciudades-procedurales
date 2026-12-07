"""
Geographic data acquisition for PARIS, AFTER THE COLLAPSE.

Downloads OpenStreetMap data (© OpenStreetMap contributors, ODbL) through the
Overpass API for the visible wedge in front of the camera, converts it to the
scene's local metric frame (origin = scene.json::place.origin) and caches it as
JSON in scenes/<slug>/data/ so the provider is only queried once.

    python -m src.geography.fetch_osm [--scene <slug>] [--force]
"""
from __future__ import annotations

import argparse
import json
import math
import time

import requests

from src.core.scene import add_scene_arg, context, paths, use_scene_arg

OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]


def to_local(lat: float, lon: float) -> tuple[float, float]:
    return context().proj.to_local(lat, lon)


def to_geo(x: float, y: float) -> tuple[float, float]:
    return context().proj.to_geo(x, y)


def wedge_polygon(cam_lat, cam_lon, target_lat, target_lon, half_angle_deg, far_m, near_back_m=250.0):
    """Polygon (lat lon pairs) covering the camera frustum footprint."""
    cx, cy = to_local(cam_lat, cam_lon)
    tx, ty = to_local(target_lat, target_lon)
    ang = math.atan2(ty - cy, tx - cx)
    pts = []
    # start slightly behind the camera so near rooftops are included
    bx, by = cx - math.cos(ang) * near_back_m, cy - math.sin(ang) * near_back_m
    pts.append(to_geo(bx, by))
    for a in (ang + math.radians(half_angle_deg), ang - math.radians(half_angle_deg)):
        pass
    # fan the far edge with several points so the wedge is a proper sector
    n = 7
    left = ang + math.radians(half_angle_deg)
    right = ang - math.radians(half_angle_deg)
    # near-left, near-right edges
    nl = (bx + math.cos(left) * 150, by + math.sin(left) * 150)
    pts.insert(0, to_geo(*nl))
    for i in range(n + 1):
        a = left + (right - left) * i / n
        pts.append(to_geo(cx + math.cos(a) * far_m, cy + math.sin(a) * far_m))
    nr = (bx + math.cos(right) * 150, by + math.sin(right) * 150)
    pts.append(to_geo(*nr))
    return pts


def poly_str(pts):
    return " ".join(f"{lat:.6f} {lon:.6f}" for lat, lon in pts)


def overpass(query: str, name: str, force=False) -> dict:
    out = paths().data / f"{name}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not force:
        return json.loads(out.read_text())
    last_err = None
    for url in OVERPASS_URLS:
        for attempt in range(2):
            try:
                print(f"[osm] {name}: querying {url} (attempt {attempt+1})", flush=True)
                r = requests.post(url, data={"data": query}, timeout=400,
                                  headers={"User-Agent": "paris-after-collapse-procedural-art/1.0 (local, one-off cached fetch)"})
                if r.status_code == 200:
                    data = r.json()
                    out.write_text(json.dumps(data))
                    print(f"[osm] {name}: {len(data.get('elements', []))} elements cached -> {out}")
                    return data
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                print("[osm] ", last_err)
                time.sleep(5)
            except Exception as e:  # noqa
                last_err = str(e)
                print("[osm] error", e)
                time.sleep(5)
    raise RuntimeError(f"Overpass failed for {name}: {last_err}")


def elements_to_features(data: dict) -> list[dict]:
    """Convert Overpass JSON (out geom) into local-frame features."""
    feats = []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "way" and "geometry" in el:
            coords = [to_local(p["lat"], p["lon"]) for p in el["geometry"]]
            feats.append({"id": el["id"], "type": "way", "tags": tags, "coords": coords})
        elif el["type"] == "relation" and "members" in el:
            outers, inners = [], []
            for m in el["members"]:
                if m.get("type") != "way" or "geometry" not in m:
                    continue
                coords = [to_local(p["lat"], p["lon"]) for p in m["geometry"]]
                (outers if m.get("role") != "inner" else inners).append(coords)
            if outers:
                feats.append({"id": el["id"], "type": "relation", "tags": tags,
                              "outers": stitch_rings(outers), "inners": stitch_rings(inners)})
    return feats


def stitch_rings(segments):
    """Join open way segments of a multipolygon into closed rings."""
    segs = [list(s) for s in segments if len(s) >= 2]
    rings = []
    while segs:
        ring = segs.pop(0)
        changed = True
        while changed and (ring[0] != ring[-1]):
            changed = False
            for i, s in enumerate(segs):
                if s[0] == ring[-1]:
                    ring += s[1:]; segs.pop(i); changed = True; break
                if s[-1] == ring[-1]:
                    ring += s[::-1][1:]; segs.pop(i); changed = True; break
                if s[-1] == ring[0]:
                    ring = s[:-1] + ring; segs.pop(i); changed = True; break
                if s[0] == ring[0]:
                    ring = s[::-1][:-1] + ring; segs.pop(i); changed = True; break
        if len(ring) >= 4:
            rings.append(ring)
    return rings


def _sane_sea(rings, buildings, max_built=0.05):
    """Drop sea rings that hold more than `max_built` of the buildings: a coast closed the wrong way round (piers,
    harbours, a misleading sea hint) would otherwise flood the city - the relief would flatten it to the shore and the
    placement solver would find no ground."""
    import numpy as np
    from matplotlib.path import Path as MplPath
    cent = np.array([np.mean(f["coords"], axis=0) for f in buildings if f["type"] == "way" and len(f["coords"]) >= 3])
    if not len(cent):
        return rings
    keep = []
    for ring in rings:
        inside = MplPath(np.asarray(ring, np.float64)).contains_points(cent).mean()
        if inside > max_built:
            print(f"[osm] coast: dropped a sea polygon holding {100 * inside:.0f}% of the buildings (coast closed the "
                  "wrong way round; check place.sea_point)")
        else:
            keep.append(ring)
    return keep


def fetch_all(cfg: dict, force=False):
    from src.core.common import camera_xy
    cam = cfg["camera"]
    (cx, cy), (tx, ty) = camera_xy(cfg)
    clat, clon = (cam["lat"], cam["lon"]) if "lat" in cam else to_geo(cx, cy)
    # the wedge points at the camera target, or at the scene origin (geo.wedge_target: "origin")
    if cfg["geo"].get("wedge_target", "look_at") == "origin":
        tlat, tlon = cfg["place"]["origin"]["lat"], cfg["place"]["origin"]["lon"]
    elif "look_at_lat" in cam:
        tlat, tlon = cam["look_at_lat"], cam["look_at_lon"]
    else:
        tlat, tlon = to_geo(tx, ty)
    poly_far = poly_str(wedge_polygon(clat, clon, tlat, tlon,
                                      cfg["geo"]["half_angle_deg"], cfg["geo"]["far_m"]))
    poly_near = poly_str(wedge_polygon(clat, clon, tlat, tlon,
                                       cfg["geo"]["half_angle_deg"], cfg["geo"]["detail_m"]))

    q_buildings = f"""[out:json][timeout:600];
(
  way["building"](poly:"{poly_far}");
  relation["building"](poly:"{poly_far}");
);
out geom;"""

    q_roads = f"""[out:json][timeout:300];
(
  way["highway"~"^(motorway|trunk|primary|secondary|tertiary|residential|unclassified|living_street|pedestrian)$"](poly:"{poly_near}");
  way["railway"~"^(rail)$"](poly:"{poly_near}");
);
out geom;"""

    q_land = f"""[out:json][timeout:300];
(
  way["natural"="water"](poly:"{poly_far}");
  relation["natural"="water"](poly:"{poly_far}");
  way["waterway"="riverbank"](poly:"{poly_far}");
  way["leisure"~"^(park|garden)$"](poly:"{poly_near}");
  relation["leisure"~"^(park|garden)$"](poly:"{poly_near}");
  way["landuse"~"^(grass|cemetery|railway)$"](poly:"{poly_near}");
  way["man_made"="bridge"](poly:"{poly_near}");
  way["bridge"="yes"]["highway"](poly:"{poly_near}");
);
out geom;"""

    # Overpass clauses of the named landmarks, from scene.json::place.osm.landmarks
    clauses = cfg["place"].get("osm", {}).get("landmarks", [])
    q_landmarks = "[out:json][timeout:120];\n(\n" + "".join(f"  {c}\n" for c in clauses) + ");\nout geom;"

    feats = {}
    feats["buildings"] = elements_to_features(overpass(q_buildings, "buildings", force))
    feats["roads"] = elements_to_features(overpass(q_roads, "roads", force))
    feats["land"] = elements_to_features(overpass(q_land, "land", force))
    feats["landmarks"] = elements_to_features(overpass(q_landmarks, "landmarks", force))
    # the sea: OSM draws it as coastline lines (land on the left); close them against the scene square
    # (the whole scene square, not the wedge: the coast must cross the square's edges to close against them)
    half = float(cfg["geo"]["far_m"])
    s_, w_ = to_geo(-half, -half)
    n_, e_ = to_geo(half, half)
    q_coast = f"""[out:json][timeout:300];
(
  way["natural"="coastline"]({s_:.6f},{w_:.6f},{n_:.6f},{e_:.6f});
);
out geom;"""
    coast = [f for f in elements_to_features(overpass(q_coast, "coast_square", force)) if f["type"] == "way"]
    if coast:
        from src.geo.coast import as_water_features, sea_polygons
        hint = cfg["place"].get("sea_point")
        sea_point = None if hint is None else (tuple(hint["xy"]) if "xy" in hint else to_local(hint["lat"], hint["lon"]))
        rings = sea_polygons(coast, (-half, -half, half, half), sea_point=sea_point)
        rings = _sane_sea(rings, feats["buildings"])
        feats["land"] += as_water_features(rings)
        print(f"[osm] coast: {len(coast)} coastline ways -> {len(rings)} sea polygons")
    paths().features.write_text(json.dumps(feats))
    if cfg["place"].get("heights", {}).get("enabled"):
        from src.geography.heights import compute
        compute(cfg, feats)
    for k, v in feats.items():
        print(f"[osm] {k}: {len(v)} features")
    return feats


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    add_scene_arg(ap)
    ap.add_argument("--force", action="store_true", help="query Overpass again even if cached")
    a = ap.parse_args()
    use_scene_arg(a)
    from src.core.common import load_config
    fetch_all(load_config(places=False), force=a.force)      # placement requests need the data being fetched
