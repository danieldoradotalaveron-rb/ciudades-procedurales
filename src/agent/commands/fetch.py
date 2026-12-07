"""``cli fetch <slug>``: the scene's OSM extract plus its DEM, cached and idempotent (logic below, injectable)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

NAME = "fetch"
HELP = "fetch the OSM extract and preload the DEM of the scene (cached; nothing is redone)"
NEEDS_SCENE = True

CACHE_HOME = Path.home() / ".cache" / "pac"


def add_arguments(parser):
    parser.add_argument("--force", action="store_true", help="query OSM again even if the extract is cached")
    parser.add_argument("--json", action="store_true", help="print only the JSON report")


def _osm_subprocess(slug: str, force: bool = False) -> None:
    """Block A's fetcher, through its CLI (geography is not edited or imported from here)."""
    from src.core.scene import ROOT
    cmd = [sys.executable, "-m", "src.geography.fetch_osm", "--scene", slug] + (["--force"] if force else [])
    subprocess.run(cmd, cwd=ROOT, check=True)


def _dem_preload(slug: str) -> dict:
    """Load the relief of the scene through the engine's own module so the cache key is the one the render uses."""
    from src.core.scene import context
    rel = context().terrain_height
    if not hasattr(rel, "cache"):
        return {"status": "analytic"}
    was = rel.cache.exists()
    rel.grid                                               # downloads (tiles in ~/.cache/pac/dem) and crops
    return {"status": "cached" if was else "fetched", "source": rel.source, "license": rel.license,
            "path": str(rel.cache)}


def _relief_spec(p) -> dict:
    raw = json.loads(p.scene_json.read_text())
    try:
        from src.scene.resolve import resolve
        raw = resolve(raw)
    except Exception:                                       # a scene that does not resolve is validate's job
        pass
    return (raw.get("place") or {}).get("relief") or {}


def fetch_scene(slug: str | None = None, force: bool = False, osm_fn=None, dem_fn=None, clock=time.monotonic) -> dict:
    """{"osm": {...}, "dem": {...}, "ok": bool}; an item already on disk is reported "cached" and not fetched again."""
    from src.core.scene import paths
    p = paths(slug)
    osm_fn, dem_fn = osm_fn or _osm_subprocess, dem_fn or _dem_preload
    rep: dict = {"scene": p.slug, "cache_home": str(CACHE_HOME), "ok": True}

    t0 = clock()
    if p.features.exists() and not force:
        status = "cached"
    else:
        osm_fn(p.slug, force)
        status = "fetched"
    counts = {}
    if p.features.exists():
        try:
            counts = {k: len(v) for k, v in json.loads(p.features.read_text()).items()}
        except (ValueError, AttributeError):
            counts = {}
    rep["osm"] = {"status": status, "path": str(p.features), "features": counts, "seconds": round(clock() - t0, 2)}

    t0 = clock()
    spec = _relief_spec(p)
    if spec.get("type", "analytic") == "analytic":
        rep["dem"] = {"status": "analytic", "note": "place.relief is analytic: no DEM to fetch"}
    else:
        rep["dem"] = {**dem_fn(p.slug), "sources": list(spec.get("sources", []))}
    rep["dem"]["seconds"] = round(clock() - t0, 2)
    return rep


def all_cached(rep: dict) -> bool:
    return rep["osm"]["status"] == "cached" and rep["dem"]["status"] in ("cached", "analytic")


def run(args) -> int:
    try:
        rep = fetch_scene(args.slug, force=args.force)
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError) as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 1
    if not args.json:
        print(f"[fetch] osm {rep['osm']['status']} {rep['osm']['features']}; dem {rep['dem']['status']}"
              f"{' ' + rep['dem'].get('source', '') if rep['dem'].get('source') else ''}")
    print(json.dumps(rep, ensure_ascii=False))
    return 0
