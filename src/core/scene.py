"""The active scene: one film = one folder under scenes/<slug>/.

    scenes/<slug>/
        scene.json          the film (config)
        translations.json   the statement in every language
        data/               cached OSM extract (features_local.json + raw Overpass responses)
        cache/              derived static data: river distance, ground map, static geometry (git-ignored)
        renders/ previews/ output/

The scene is chosen with `--scene <slug>` on the entry points or the `SCENE` environment variable (worker
processes inherit it); without either it is scenes/paris-after-collapse. `PAC_CACHE_DIR` redirects cache/ (the
golden check uses it to rebuild every cache from scratch).

`context()` is the process-wide SceneContext of the active scene: projection, relief and river distance built once
from `scene.json::place`.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCENES = ROOT / "scenes"
DEFAULT_SCENE = "paris-after-collapse"


def active_slug() -> str:
    return os.environ.get("SCENE") or DEFAULT_SCENE


def set_scene(slug: str):
    if not (SCENES / slug / "scene.json").exists():
        raise SystemExit(f"scene {slug!r}: {SCENES / slug / 'scene.json'} not found")
    os.environ["SCENE"] = slug
    _CTX.clear()


class active:
    """`with active(slug):` makes `slug` the active scene for the block (its data, caches and timeline), then restores
    the previous one. For code that works on a scene it did not activate (validate, apply, the studio)."""

    def __init__(self, slug: str):
        self.slug = slug

    def __enter__(self):
        self.prev = os.environ.get("SCENE")
        os.environ["SCENE"] = self.slug
        return self

    def __exit__(self, *exc):
        if self.prev is None:
            os.environ.pop("SCENE", None)
        else:
            os.environ["SCENE"] = self.prev
        return False


@dataclass(frozen=True)
class ScenePaths:
    slug: str
    root: Path

    @property
    def scene_json(self): return self.root / "scene.json"
    @property
    def translations(self): return self.root / "translations.json"
    @property
    def data(self): return self.root / "data"
    @property
    def features(self): return self.data / "features_local.json"
    @property
    def cache(self):
        env = os.environ.get("PAC_CACHE_DIR")
        return Path(env) / self.slug if env else self.root / "cache"
    @property
    def renders(self): return self.root / "renders"
    @property
    def previews(self): return self.root / "previews"
    @property
    def output(self): return self.root / "output"

    @property
    def basename(self) -> str:
        """Stem of the deliverables: scene.json::output.basename, else the slug with "_" for "-"."""
        try:
            name = json.loads(self.scene_json.read_text()).get("output", {}).get("basename")
        except FileNotFoundError:
            name = None
        return name or self.slug.replace("-", "_")

    def resolve(self, p: str | Path) -> Path:
        """CLI paths: absolute as given, relative to the scene folder."""
        p = Path(p)
        if p.is_absolute():
            return p
        if p.parts and p.parts[0] == "scenes":            # repo-relative (scenes/<slug>/...), not scene-relative
            return ROOT / p
        return self.root / p


def paths(slug: str | None = None) -> ScenePaths:
    slug = slug or active_slug()
    return ScenePaths(slug, SCENES / slug)


def add_scene_arg(ap):
    ap.add_argument("--scene", default=None, help=f"scene slug under scenes/ (default: $SCENE or {DEFAULT_SCENE})")


def use_scene_arg(args):
    if getattr(args, "scene", None):
        set_scene(args.scene)


class SceneContext:
    """Static geography of one scene, built once per process."""

    def __init__(self, slug: str):
        from src.core.geo import LocalProjection, RiverDistance, make_relief
        self.paths = paths(slug)
        self.cfg = json.loads(self.paths.scene_json.read_text())
        place = self.cfg.get("place")
        if not place:
            raise ValueError(f"{self.paths.scene_json}: missing the 'place' block")
        self.place = place
        self.proj = LocalProjection(place["origin"]["lat"], place["origin"]["lon"])
        relief = place["relief"]
        tg = place.get("terrain_grid") or self._default_terrain_grid()
        grid = relief.get("river", {}).get("grid") or {"x0": tg["x0"], "y0": tg["y0"], "w_m": tg["x1"] - tg["x0"],
                                                        "h_m": tg["y1"] - tg["y0"], "res_m": 10.0}
        key = hashlib.sha256(json.dumps(grid, sort_keys=True).encode()).hexdigest()[:8]
        river_cache = "river_dist.npy" if relief.get("river", {}).get("grid") else f"water_dist_{key}.npy"
        self.river_distance = RiverDistance(grid, self.paths.features, self.paths.cache / river_cache)
        half = max(abs(float(tg[k])) for k in ("x0", "y0", "x1", "y1"))
        self.terrain_height = make_relief(relief, self.river_distance, origin=(self.proj.lat0, self.proj.lon0),
                                          extent_half_m=half, cache_dir=self.paths.cache)
        self.terrain_grid = tg                                                     # coarse terrain mesh extent
        self.detail_region = tuple(float(v) for v in (place.get("detail_region") or self._default_detail_region()))

    # defaults for scenes that do not author the grids: a square of geo.far_m around the origin, and a dense
    # ground region covering the ground between the camera and its target, aligned to the coarse grid
    def _default_terrain_grid(self):
        step = 60.0
        half = step * math.ceil(float(self.cfg.get("geo", {}).get("far_m", 7000.0)) / step)
        return {"x0": -half, "y0": -half, "x1": half, "y1": half, "step_m": step}

    def _default_detail_region(self, pad=150.0, max_side=1500.0):
        c = self.cfg["camera"]
        la = c.get("look_at", {})
        if "xy" in la:
            tx, ty = la["xy"]
        elif "landmark" in la:
            lm = next(m for m in self.cfg.get("landmarks", []) if m["id"] == la["landmark"])
            at = lm.get("at", {})
            tx, ty = at["xy"] if "xy" in at else self.proj.to_local(at["lat"], at["lon"])
        else:
            tx, ty = self.proj.to_local(c["look_at_lat"], c["look_at_lon"])
        if "from" in c:
            b, d = math.radians(c["from"]["bearing_deg"]), float(c["from"]["distance_m"])
            cx, cy = tx + d * math.sin(b), ty + d * math.cos(b)
        else:
            cx, cy = self.proj.to_local(c["lat"], c["lon"])
        x0, x1 = sorted((cx, tx)); y0, y1 = sorted((cy, ty))
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        hx = min((x1 - x0) / 2 + pad, max_side / 2); hy = min((y1 - y0) / 2 + pad, max_side / 2)
        tg, step = self.terrain_grid, float(self.terrain_grid.get("step_m", 60.0))
        snap = lambda v, o: o + step * round((v - o) / step)
        return (snap(mx - hx, tg["x0"]), snap(my - hy, tg["y0"]), snap(mx + hx, tg["x0"]), snap(my + hy, tg["y0"]))


_CTX: dict = {}


def context() -> SceneContext:
    slug = active_slug()
    if slug not in _CTX:
        _CTX[slug] = SceneContext(slug)
    return _CTX[slug]
