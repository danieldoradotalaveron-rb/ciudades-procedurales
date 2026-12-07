"""Place-dependent choices of `cli new`, all data-driven: DEM source chain, water near the origin, hero landmark.

Nothing here names a place. The chains live in presets/dem_sources.json, the landmark ranking is the catalog's TF-IDF
(`cli catalog --for`), and the hero fallback is the OSM building the geocoder returned.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

PRESETS = Path(__file__).resolve().parents[2] / "presets"
CACHE = Path.home() / ".cache" / "pac" / "water"
USER_AGENT = "pac-scene-generator/1.0 (+https://github.com/danieldoradotalaveron-rb/ciudades-procedurales; coastline lookup)"
# Same mirrors, in the same order, as OVERPASS_URLS in src/geography/fetch_osm.py (copied: that module is engine code).
OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
OVERPASS = OVERPASS_MIRRORS[0]
WATER_TIMEOUT_S = 20.0         # per attempt; the lookup is optional, so it must fail fast
FAILURE_TTL_S = 600.0          # after a total failure, do not try again for 10 minutes
M_PER_DEG = 111320.0

WaterFinder = Callable[[float, float], "dict | None"]     # (lat, lon) -> {"lat", "lon", "kind": "sea"|"water", ...} | None
Catalog = Callable[[str], list]                           # text -> landmark entries ranked, best first, each with "score"


# ------------------------------------------------------------------------------------------------ DEM chain

def dem_chain(geo: dict | None, table: dict | None = None) -> tuple[list[str], str]:
    """(ordered source list, id of the matching entry) for a geocoder result; `default` when nothing matches."""
    table = table or json.loads((PRESETS / "dem_sources.json").read_text())
    geo = geo or {}
    iso = str(geo.get("iso3166_2") or "").upper()
    state = str(geo.get("state") or "").strip().lower()
    country = str(geo.get("country_code") or "").upper()
    best, best_rank = None, 0
    for e in table.get("regions", []):
        if e.get("country") and e["country"].upper() != country and not (iso and iso.startswith(e["country"].upper() + "-")):
            continue
        if e.get("iso3166_2") or e.get("states"):
            hit = (iso and iso == str(e.get("iso3166_2", "")).upper()) or \
                  (state and state in [s.lower() for s in e.get("states", [])])
            rank = 2 if hit else 0
        else:
            rank = 1 if country and e.get("country", "").upper() == country else 0
        if rank > best_rank:
            best, best_rank = e, rank
    if best:
        return list(best["sources"]), best["id"]
    return list(table["default"]), "default"


# ------------------------------------------------------------------------------------------------ water

def _query(lat, lon, radius_m):
    a = f"(around:{int(radius_m)},{lat:.6f},{lon:.6f})"
    return (f'[out:json][timeout:60];\n(\n  way["natural"="coastline"]{a};\n  way["natural"="water"]{a};\n'
            f'  relation["natural"="water"]{a};\n);\nout geom;')


def _xy(lat0, lon0, lat, lon):
    return ((lon - lon0) * M_PER_DEG * math.cos(math.radians(lat0)), (lat - lat0) * M_PER_DEG)


def _seg_nearest(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy or 1e-9
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    q = (ax + t * dx, ay + t * dy)
    return math.hypot(q[0] - p[0], q[1] - p[1]), q, (dx, dy)


def water_from_elements(lat, lon, elements, offset_m=150.0) -> dict | None:
    """Pick the water point from Overpass elements (pure). OSM puts the sea on the RIGHT of a coastline way, so
    the sea point is `offset_m` to the right of the nearest coastline segment. Otherwise a lake/river polygon's centre."""
    best_sea, best_water = None, None
    for el in elements:
        tags = el.get("tags", {})
        geoms = [el["geometry"]] if "geometry" in el else [m["geometry"] for m in el.get("members", []) if m.get("geometry")]
        for g in geoms:
            pts = [_xy(lat, lon, n["lat"], n["lon"]) for n in g]
            if tags.get("natural") == "coastline":
                for a, b in zip(pts, pts[1:]):
                    d, q, (dx, dy) = _seg_nearest((0.0, 0.0), a, b)
                    n = math.hypot(dx, dy) or 1.0
                    if best_sea is None or d < best_sea[0]:
                        best_sea = (d, (q[0] + offset_m * dy / n, q[1] - offset_m * dx / n))
            elif pts:
                cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
                d = math.hypot(cx, cy)
                if best_water is None or d < best_water[0]:
                    best_water = (d, (cx, cy))
    for kind, hit in (("sea", best_sea), ("water", best_water)):
        if hit:
            x, y = hit[1]
            return {"lat": round(lat + y / M_PER_DEG, 6), "lon": round(lon + x / (M_PER_DEG * math.cos(math.radians(lat))), 6),
                    "kind": kind, "distance_m": round(hit[0])}
    return None


class WaterLookupError(RuntimeError):
    """Every Overpass mirror failed (or a recent failure is cached)."""


def _failure_stamp(cache_dir: Path) -> Path:
    return cache_dir / "last_failure.json"


def overpass_water_finder(lat: float, lon: float, radius_m: float = 5000.0, cache_dir: Path | None = None,
                          opener=urllib.request.urlopen, mirrors=None, sleep=time.sleep, now=time.time) -> dict | None:
    """Overpass query for coastline/water within `radius_m` (cached, identifiable User-Agent).

    Tries each mirror in turn with a short timeout and a growing pause between attempts. When all fail it raises
    :class:`WaterLookupError` and remembers the failure for ``FAILURE_TTL_S`` so repeated runs do not hammer the
    servers (the caller leaves ``sea_point`` pending; ``cli fetch`` derives the coast anyway)."""
    cache_dir = Path(cache_dir) if cache_dir else CACHE
    key = hashlib.sha1(f"{lat:.4f},{lon:.4f},{radius_m}".encode()).hexdigest()
    f = cache_dir / f"{key}.json"
    if f.exists():
        return water_from_elements(lat, lon, json.loads(f.read_text()))
    stamp = _failure_stamp(cache_dir)
    try:
        failed = json.loads(stamp.read_text())
        if now() - float(failed["t"]) < FAILURE_TTL_S:
            raise WaterLookupError(f"skipped, Overpass failed {int(now() - float(failed['t']))} s ago ({failed['why']})")
    except (OSError, ValueError, KeyError):
        pass
    data = urllib.parse.urlencode({"data": _query(lat, lon, radius_m)}).encode()
    last = "no mirror"
    for i, url in enumerate(mirrors or OVERPASS_MIRRORS):
        if i:
            sleep(min(2.0 ** i, 8.0))                          # backoff: 2 s, 4 s, ...
        try:
            with opener(urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT}),
                        timeout=WATER_TIMEOUT_S) as r:
                elements = json.loads(r.read().decode()).get("elements", [])
        except Exception as e:                                  # noqa: BLE001 - any failure moves on to the next mirror
            last = type(e).__name__
            continue
        cache_dir.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(elements))
        return water_from_elements(lat, lon, elements)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        stamp.write_text(json.dumps({"t": now(), "why": last}))
    except OSError:
        pass
    raise WaterLookupError(last)


# ------------------------------------------------------------------------------------------------ hero landmark

def catalog_landmarks(text: str) -> list:
    """Landmark presets ranked against `text` (the logic of `cli catalog --for ... --kind landmark`, without writing)."""
    from src.catalog import landmark_entries, rank_with_synonyms
    from src.core.scene import ROOT
    return rank_with_synonyms(landmark_entries(ROOT, thumbnails=False), text, 5)


def choose_hero(text: str, geo: dict | None, hints: dict, catalog: Catalog | None = None) -> dict:
    """{"preset": "<type>/<name>", "score"} | {"osm": {"name", "id"}} | {"none": reason}. Generic: ranking, then geocoded OSM way."""
    hits = (catalog or catalog_landmarks)(text) if text.strip() else []
    thr = float(hints.get("landmark_min_score", 0.25))
    if hits and hits[0]["score"] >= thr:
        return {"preset": hits[0]["id"], "score": hits[0]["score"]}
    g = geo or {}
    best = f"best catalog score {hits[0]['score']:.2f} < {thr}" if hits else "no catalog match"
    if g.get("osm_type") == "way" and g.get("osm_id") and g.get("name") and \
            g.get("category") in hints.get("osm_hero_classes", []):
        return {"osm": {"name": g["name"], "id": int(g["osm_id"])}, "why": best}
    return {"none": best + "; the geocoded place is not an OSM building/way with a name"}
