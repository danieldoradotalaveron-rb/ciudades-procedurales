"""Building heights for a scene: OSM height / levels plus the src/geo/heights estimator (external sources when the
scene enables them, gradient-boosted imputation from the neighbours for the rest), computed once at fetch time.

    "place": {"heights": {"enabled": true}}      -> scenes/<slug>/data/heights.json  {osm_id: height_m}

The city uses it only for buildings without an OSM height or levels (src/architecture/city.py), so OSM data wins.
"""
from __future__ import annotations

import json
import time


def compute(cfg: dict, feats: dict) -> dict:
    from src.core.scene import context, paths
    from src.geo.heights import estimate_heights
    proj = context().proj
    fc = {"type": "FeatureCollection", "features": []}
    for f in feats["buildings"]:
        if f["type"] != "way" or len(f["coords"]) < 3:
            continue
        ring = [[float(v) for v in proj.to_geo(x, y)][::-1] for x, y in f["coords"]]
        if ring[0] != ring[-1]:
            ring.append(ring[0])
        fc["features"].append({"type": "Feature", "id": f["id"], "properties": {"osm_id": f["id"], **f["tags"]},
                               "geometry": {"type": "Polygon", "coordinates": [ring]}})
    t0 = time.time()
    rows = estimate_heights(fc, profile=cfg.get("region"), seed=int(cfg.get("seed", 0)))
    out = {str(r["osm_id"]): round(float(r["height_m"]), 2) for r in rows if str(r.get("source", "")).startswith("imputed")}
    path = paths().data / "heights.json"
    path.write_text(json.dumps({"source": "src/geo/heights", "n": len(rows), "imputed": len(out), "heights": out}))
    print(f"[heights] {len(rows)} footprints, {len(out)} imputed, {time.time() - t0:.0f}s -> {path}")
    return out


def load(cfg: dict) -> dict:
    """{osm_id (int): height_m} of the imputed heights, or {} when the scene does not use them."""
    if not cfg.get("place", {}).get("heights", {}).get("enabled"):
        return {}
    from src.core.scene import paths
    path = paths().data / "heights.json"
    if not path.exists():
        return {}
    return {int(k): v for k, v in json.loads(path.read_text())["heights"].items()}
