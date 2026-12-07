"""Scene geography: local metric frame, relief and distance to water, all parametrised by `scene.json::place`.

The local frame is the tangent plane at `place.origin`: x east, y north, metres (equirectangular, accurate to
well under a metre over the ~10 km a scene covers). Every OSM feature, camera position and layer anchor lives in
this frame.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np
from pydantic import Field

from src.modules import Module, Params, register

M_PER_DEG_LAT = 110_574.0


class LocalProjection:
    def __init__(self, lat0: float, lon0: float):
        self.lat0, self.lon0 = float(lat0), float(lon0)
        self.m_per_deg_lat = M_PER_DEG_LAT
        self.m_per_deg_lon = 111_320.0 * math.cos(math.radians(self.lat0))

    def to_local(self, lat, lon):
        return ((lon - self.lon0) * self.m_per_deg_lon, (lat - self.lat0) * self.m_per_deg_lat)

    def to_geo(self, x, y):
        return (self.lat0 + y / self.m_per_deg_lat, self.lon0 + x / self.m_per_deg_lon)


def _smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a + 1e-12), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def _gauss(x, y, cx, cy, s):
    return np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * s * s))


class RiverDistance:
    """Distance (m) to the nearest OSM water surface on a regular raster, built once and cached as .npy.

    spec: {"x0", "y0", "w_m", "h_m", "res_m"} in the local frame."""

    def __init__(self, spec: dict, features_path: Path, cache_path: Path):
        self.x0, self.y0, self.res = float(spec["x0"]), float(spec["y0"]), float(spec["res_m"])
        self.w_m, self.h_m = float(spec["w_m"]), float(spec["h_m"])
        self.features_path, self.cache_path = Path(features_path), Path(cache_path)
        self._grid = None

    @property
    def grid(self):
        if self._grid is None:
            self._grid = self._load()
        return self._grid

    def _load(self):
        if self.cache_path.exists():
            return np.load(self.cache_path)
        import cv2
        from scipy.ndimage import distance_transform_edt
        feats = json.loads(self.features_path.read_text())
        nx, ny = int(self.w_m / self.res), int(self.h_m / self.res)
        mask = np.zeros((ny, nx), np.uint8)
        for w in feats["land"]:
            t = w["tags"]
            if t.get("natural") == "water" or t.get("waterway") == "riverbank":
                rings = [w["coords"]] if w["type"] == "way" else w.get("outers", [])
                for ring in rings:
                    if len(ring) >= 3:
                        pts = ((np.asarray(ring) - (self.x0, self.y0)) / self.res).astype(np.int32)
                        cv2.fillPoly(mask, [pts], 1)
        dist = distance_transform_edt(mask == 0) * self.res
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.save(self.cache_path, dist.astype(np.float32))
        return dist.astype(np.float32)

    def __call__(self, x, y):
        g = self.grid
        ix = np.clip((np.asarray(x, dtype=np.float64) - self.x0) / self.res, 0, g.shape[1] - 1.001)
        iy = np.clip((np.asarray(y, dtype=np.float64) - self.y0) / self.res, 0, g.shape[0] - 1.001)
        i0 = np.floor(ix).astype(int); j0 = np.floor(iy).astype(int)
        fx = ix - i0; fy = iy - j0
        d = (g[j0, i0] * (1 - fx) * (1 - fy) + g[j0, i0 + 1] * fx * (1 - fy)
             + g[j0 + 1, i0] * (1 - fx) * fy + g[j0 + 1, i0 + 1] * fx * fy)
        return d


class AnalyticRelief:
    """Smooth hand-authored relief: a base height plus gaussian hills, with the river corridor carved from the OSM
    water polygons (flat low banks, the channel under the water plane). Heights are metres above the water (z = 0).

    spec: {"base_m", "bumps": [{"x", "y", "sigma_m", "h_m"}...],
           "river": {"corridor_m", "flatten", "bank_m", "channel_dip_m", "channel_m"}}"""

    def __init__(self, spec: dict, river: RiverDistance):
        self.base = float(spec["base_m"])
        self.bumps = [(float(b["h_m"]), float(b["x"]), float(b["y"]), float(b["sigma_m"])) for b in spec.get("bumps", [])]
        r = spec["river"]
        self.corridor, self.flatten, self.bank = float(r["corridor_m"]), float(r["flatten"]), float(r["bank_m"])
        self.dip, self.channel = float(r["channel_dip_m"]), float(r["channel_m"])
        self.river = river

    def __call__(self, x, y):
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        h = self.base + 0.0 * x
        for a, cx, cy, s in self.bumps:
            h = h + a * _gauss(x, y, cx, cy, s)
        d = self.river(x, y)
        river = np.exp(-(d / self.corridor) ** 2)
        h = h * (1.0 - self.flatten * river) + self.bank * river
        h = h - self.dip * _smoothstep(self.channel, 0.0, d)
        return h


class _Bump(Params):
    name: str | None = None
    x: float
    y: float
    sigma_m: float = Field(gt=0)
    h_m: float


class _RiverGrid(Params):
    x0: float
    y0: float
    w_m: float = Field(gt=0)
    h_m: float = Field(gt=0)
    res_m: float = Field(gt=0)


class _River(Params):
    corridor_m: float = Field(gt=0)
    flatten: float = Field(ge=0, le=1)
    bank_m: float
    channel_dip_m: float
    channel_m: float = Field(gt=0)
    grid: _RiverGrid


@register("place.relief", "analytic")
class AnalyticReliefModule(Module):
    """Hand-authored relief: base height + gaussian hills, river corridor carved from the OSM water, e.g.
    {"type": "analytic", "base_m": 5, "bumps": [{"x": -650, "y": 560, "sigma_m": 520, "h_m": 33}], "river": {...}}"""

    class Params(Params):
        type: str = "analytic"
        base_m: float
        bumps: list[_Bump] = []
        river: _River

    @staticmethod
    def build(spec, river):
        return AnalyticRelief(spec, river)


class DemRelief:
    """Real relief: a DTM from src/geo/dem (first available source of `sources`), reprojected to the local grid,
    minus the water level, with the water carved exactly like the analytic relief (flat low banks, the channel under
    the water plane). z = 0 is the water surface: the sea, or the river's level.

    The DEM package grids in an azimuthal-equidistant projection, the engine's local frame is equirectangular; they
    differ by a few metres at the corners of a 10 km scene, well under a DEM cell for terrain purposes."""

    def __init__(self, spec: dict, river: RiverDistance, origin, extent_half_m: float, cache_dir: Path):
        self.spec, self.river = spec, river
        self.res = float(spec.get("res_m", 10.0))
        self.half = float(spec.get("extent_half_m", extent_half_m))
        r = spec.get("river", {})
        self.corridor, self.flatten = float(r.get("corridor_m", 200.0)), float(r.get("flatten", 0.9))
        self.bank, self.dip, self.channel = float(r.get("bank_m", 2.0)), float(r.get("channel_dip_m", 6.0)), float(r.get("channel_m", 30.0))
        key = hashlib.sha256(json.dumps([spec, origin, self.half], sort_keys=True).encode()).hexdigest()[:12]
        self.cache = Path(cache_dir) / f"dem_{key}.npz"
        self.origin = origin
        self._grid = None
        self.source = self.license = None

    def _load(self):
        if self.cache.exists():
            d = np.load(self.cache)
            self.source, self.license = str(d["source"]), str(d["license"])
            return d["z"]
        from src.geo.dem import fetch_dtm, to_local_grid
        lat0, lon0 = self.origin
        dlat = self.half / M_PER_DEG_LAT
        dlon = self.half / (111_320.0 * math.cos(math.radians(lat0)))
        bbox = (lon0 - dlon, lat0 - dlat, lon0 + dlon, lat0 + dlat)
        cache_dir = Path(self.spec.get("download_cache", Path.home() / ".cache" / "pac" / "dem")).expanduser()
        hf = fetch_dtm(bbox, list(self.spec["sources"]), cache_dir)
        loc = to_local_grid(hf, lat0, lon0, 2 * self.half, self.res)
        if self.spec.get("flatten_buildings", "copernicus" in hf.source.lower()):
            loc = self._flatten(loc)                       # a DSM carries the buildings: cut them out
        z = np.asarray(loc.array, np.float64)
        if np.isnan(z).any():                              # nodata (sea in some products): the water level
            z = np.where(np.isnan(z), np.nanmin(z), z)
        z = z[::-1]                                        # row 0 south, so row index grows with y
        level = self.spec.get("water_level_m")
        if level is None:
            level = self._water_level(z)
        z = (z - float(level)).astype(np.float32)
        self.source, self.license = hf.source, hf.license
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(self.cache, z=z, source=hf.source, license=hf.license, water_level=float(level))
        return z

    def _flatten(self, loc):
        from src.geo.dem import flatten_under_footprints
        try:
            feats = json.loads(self.river.features_path.read_text())
        except (AttributeError, FileNotFoundError):
            return loc
        rings = []
        for f in feats.get("buildings", []):
            for ring in ([f["coords"]] if f["type"] == "way" else f.get("outers", [])):
                if len(ring) >= 3:
                    rings.append([tuple(p) for p in ring])
        return flatten_under_footprints(loc, rings, margin_m=4.0) if rings else loc

    def _water_level(self, z):
        """Median DEM height on the OSM water surfaces (the river or the sea); 0 if the scene has no water."""
        n = z.shape[0]
        ax = -self.half + (np.arange(n) + 0.5) * self.res
        X, Y = np.meshgrid(ax, ax)
        try:
            wet = self.river(X, Y) <= 0.0
        except (FileNotFoundError, KeyError):
            return 0.0
        return float(np.median(z[wet])) if wet.any() else 0.0

    @property
    def grid(self):
        if self._grid is None:
            self._grid = self._load()
        return self._grid

    def _sample(self, x, y):
        g = self.grid
        n = g.shape[0]
        ix = np.clip((np.asarray(x, np.float64) + self.half) / self.res - 0.5, 0, n - 1.001)
        iy = np.clip((np.asarray(y, np.float64) + self.half) / self.res - 0.5, 0, n - 1.001)
        i0 = np.floor(ix).astype(int); j0 = np.floor(iy).astype(int)
        fx = ix - i0; fy = iy - j0
        return (g[j0, i0] * (1 - fx) * (1 - fy) + g[j0, i0 + 1] * fx * (1 - fy)
                + g[j0 + 1, i0] * (1 - fx) * fy + g[j0 + 1, i0 + 1] * fx * fy)

    def __call__(self, x, y):
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        h = self._sample(x, y)
        d = self.river(x, y)
        river = np.exp(-(d / self.corridor) ** 2)
        h = np.maximum(h, 0.0) * (1.0 - self.flatten * river) + self.bank * river
        h = h - self.dip * _smoothstep(self.channel, 0.0, d)
        return h


@register("place.relief", "dem")
class DemReliefModule(Module):
    """Real relief from a DTM (src/geo/dem: icgc_met1, icgc_met2, cnig, copernicus-glo-30/90, fabdem), e.g.
    {"type": "dem", "sources": ["icgc_met2", "copernicus-glo-30"], "res_m": 10, "river": {...}}"""

    class Params(Params):
        type: str = "dem"
        sources: list[str] = Field(min_length=1)
        res_m: float = Field(default=10.0, gt=0)
        extent_half_m: float | None = None
        water_level_m: float | None = None
        download_cache: str | None = None
        river: dict = {}

    @staticmethod
    def build(spec, river, origin=None, extent_half_m=8000.0, cache_dir=None):
        return DemRelief(spec, river, origin, extent_half_m, cache_dir)


def make_relief(spec: dict, river: RiverDistance, origin=None, extent_half_m=8000.0, cache_dir=None):
    from src import modules
    m = modules.get("place.relief", spec.get("type", "analytic"))
    if spec.get("type", "analytic") == "analytic":
        return m.build(spec, river)
    return m.build(spec, river, origin=origin, extent_half_m=extent_half_m, cache_dir=cache_dir)
