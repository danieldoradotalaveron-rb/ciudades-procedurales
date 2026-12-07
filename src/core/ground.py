"""The one ground surface every layer stands on.

`terrain_height()` (core/common.py) is the smooth relief model. Inside the DETAIL REGION (the Champ de
Mars, the quays and the first blocks either side - everything the camera sees from ~500 m to the river)
the rendered ground is a dense 2.5 m mesh displaced by `GroundMap`, a 1 m/texel raster built from the OSM
roads and land-use polygons:

    z            terrain + low-frequency undulation (+-0.45 m over 30-80 m) + lawn beds raised 0.22 m,
                 gravel allees sunk 0.08 m, carriageways sunk 0.13 m (the kerb step), smoothed over 3 m so
                 the 2.5 m mesh follows it exactly
    class        0 pavement, 1 asphalt carriageway, 2 gravel allee / compacted path, 3 cobbles (quays,
                 setts, paved squares), 4 lawn, 5 water
    d_road       signed distance to the nearest carriageway edge (m, negative inside)
    trample      0..1 crowd wear (set from the crowd layout; darkens and muddies the lawn)

The same raster is uploaded as a texture (unit 9 of the G-buffer pass, unit 4 of the volumetric pass) so
the fragment shader draws kerbs / puddles / allees from the same data and the ground fog knows the ground
height along the ray. `ground_height(x, y)` samples the raster bilinearly inside the region and falls back
to `terrain_height` outside; crowds, armour, press, rave, set dressing and the mesh itself all call it, so
nothing can float or sink.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

from src.core.common import terrain_height, river_distance, rng
from src.core.scene import context


def detail_region():
    """x0, y0, x1, y1 (m) of the detail region (scene.json::place.detail_region), aligned to the coarse terrain
    grid so its cells butt against the dense mesh."""
    return context().detail_region


RES = 1.0                                        # m per texel
MESH_STEP = 2.5                                  # dense ground mesh spacing (m)

KERB_M = 0.13                                    # carriageway below the pavement
LAWN_RAISE_M = 0.22
ALLEE_SINK_M = 0.08
UNDULATION_M = 0.45

CLS_PAVEMENT, CLS_ASPHALT, CLS_GRAVEL, CLS_COBBLE, CLS_LAWN, CLS_WATER = 0, 1, 2, 3, 4, 5

ROAD_WIDTH = {"motorway": 22, "trunk": 20, "primary": 26, "secondary": 18, "tertiary": 14,
              "residential": 10, "unclassified": 9, "living_street": 7, "pedestrian": 8, "service": 6,
              "footway": 4, "path": 3, "cycleway": 3, "track": 4}
GRAVEL_SURFACES = {"compacted", "gravel", "fine_gravel", "dirt", "ground", "earth", "sand", "unpaved"}
COBBLE_SURFACES = {"sett", "paving_stones", "cobblestone", "unhewn_cobblestone"}

_CACHE: dict = {}


def _gravel_parks():
    """scene.json::ground.gravel_parks: names of parks whose base is gravel (their lawns are separate polygons)."""
    return list(context().cfg.get("ground", {}).get("gravel_parks", []))


def inside_region(x, y):
    x0, y0, x1, y1 = detail_region()
    return (x >= x0) & (x < x1) & (y >= y0) & (y < y1)


def _value_noise(shape, cell_px, r):
    """Smooth periodic-free value noise on a raster: random lattice upsampled with a cubic kernel."""
    import cv2
    h, w = shape
    gh, gw = h // cell_px + 3, w // cell_px + 3
    lattice = r.random((gh, gw)).astype(np.float32)
    big = cv2.resize(lattice, (gw * cell_px, gh * cell_px), interpolation=cv2.INTER_CUBIC)
    return big[:h, :w]


class GroundMap:
    """1 m raster of the detailed ground (see module doc). Built once from the OSM features and cached."""

    VERSION = 3

    def __init__(self, feats: dict | None = None, seed: int = 1830):
        self.x0, self.y0, self.x1, self.y1 = detail_region()
        self.w = int(round((self.x1 - self.x0) / RES))
        self.h = int(round((self.y1 - self.y0) / RES))
        self.seed = seed
        cache = context().paths.cache / f"groundmap_v{self.VERSION}_{self._key()}.npz"
        if cache.exists():
            d = np.load(cache)
            self.z, self.cls, self.width, self.d_road = d["z"], d["cls"], d["width"], d["d_road"]
        else:
            if feats is None:
                feats = json.loads(context().paths.features.read_text())
            self._build(feats)
            cache.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(cache, z=self.z, cls=self.cls, width=self.width, d_road=self.d_road)
        self.trample = np.zeros((self.h, self.w), np.float32)
        if feats is None:
            feats = json.loads(context().paths.features.read_text())
        self.roads_xy = self._road_list(feats)         # (coords, width, class) of the carriageways / paths in range

    def _key(self):
        from src.pipeline.graph import _code_hash
        return hashlib.md5(json.dumps([_code_hash(("src/core/ground.py", "src/core/geo.py")), list(detail_region()), RES, self.seed, KERB_M, LAWN_RAISE_M, ALLEE_SINK_M, UNDULATION_M,
                                       _gravel_parks()]).encode()).hexdigest()[:8]

    # ------------------------------------------------------------------ raster helpers
    def _px(self, pts):
        p = (np.asarray(pts, np.float64) - (self.x0, self.y0)) / RES
        return np.round(p).astype(np.int32)

    def _road_list(self, feats):
        out = []
        for f in feats["roads"]:
            t = f["tags"]
            hw = t.get("highway")
            if hw is None or f["type"] != "way" or t.get("bridge") == "yes" or t.get("tunnel") == "yes":
                continue
            wd = ROAD_WIDTH.get(hw)
            if wd is None:
                continue
            c = np.asarray(f["coords"], np.float64)
            if c[:, 0].max() < self.x0 - 40 or c[:, 0].min() > self.x1 + 40 or c[:, 1].max() < self.y0 - 40 or c[:, 1].min() > self.y1 + 40:
                continue
            surf = t.get("surface", "")
            if hw in ("pedestrian", "footway", "path", "track", "cycleway") or surf in GRAVEL_SURFACES or surf in COBBLE_SURFACES:
                out.append((c, wd, CLS_COBBLE if surf in COBBLE_SURFACES else CLS_GRAVEL))
            else:
                out.append((c, wd, CLS_ASPHALT))
        return out

    def _build(self, feats):
        import cv2
        from scipy.ndimage import distance_transform_edt, uniform_filter
        h, w = self.h, self.w
        cls = np.zeros((h, w), np.uint8)
        width = np.zeros((h, w), np.float32)
        road = np.zeros((h, w), np.uint8)
        # ---- land use: parks (gravel base), lawns, pedestrian squares. Parks named in
        # scene.json::ground.gravel_parks (substring match) get a gravel base because their lawns are separate
        # landuse=grass polygons (e.g. the Champ de Mars in the Paris film: central lawns, gravel allees between)
        gravel_parks = _gravel_parks()
        parks, lawns, squares = [], [], []
        for f in feats["land"]:
            t = f["tags"]
            rings = [f["coords"]] if f["type"] == "way" else f.get("outers", [])
            for ring in rings:
                if len(ring) < 3:
                    continue
                pts = self._px(ring)
                if pts[:, 0].max() < 0 or pts[:, 0].min() >= w or pts[:, 1].max() < 0 or pts[:, 1].min() >= h:
                    continue
                if t.get("leisure") == "park" and any(n in t.get("name", "") for n in gravel_parks):
                    parks.append(pts)                      # gravel base, the lawns are separate polygons
                elif t.get("leisure") in ("park", "garden") or t.get("landuse") in ("grass", "cemetery", "meadow"):
                    lawns.append(pts)
                elif t.get("highway") in ("pedestrian", "footway") or t.get("place") == "square":
                    squares.append(pts)
        for pts in parks:
            cv2.fillPoly(cls, [pts], CLS_GRAVEL)
        for pts in lawns:
            cv2.fillPoly(cls, [pts], CLS_LAWN)
        for pts in squares:
            cv2.fillPoly(cls, [pts], CLS_COBBLE)
        # ---- quays: the strip of bank beside the Seine is big stone blocks
        X, Y = np.meshgrid(self.x0 + (np.arange(w) + 0.5) * RES, self.y0 + (np.arange(h) + 0.5) * RES)
        dr = river_distance(X, Y)
        quay = (dr > 0.0) & (dr < 24.0) & (cls == CLS_PAVEMENT)
        cls[quay] = CLS_COBBLE
        # ---- roads: carriageways by highway tag (bridges excluded: they are separate geometry); the
        # surface tag turns paths into gravel allees or setts
        for c, wd, k in self._road_list(feats):
            pts = self._px(c)
            thick = max(1, int(round(wd / RES)))
            if k != CLS_ASPHALT:
                cv2.polylines(cls, [pts], False, int(k), thickness=thick)
                continue
            m = np.zeros((h, w), np.uint8)
            cv2.polylines(m, [pts], False, 1, thickness=thick)
            sel = m > 0
            road[sel] = 1
            width[sel] = np.maximum(width[sel], wd)
        cls[road > 0] = CLS_ASPHALT
        # water: under the Seine (the water cap covers it)
        cls[dr <= 0.0] = CLS_WATER
        # ---- signed distance to the carriageway edge
        d_out = distance_transform_edt(road == 0) * RES
        d_in = distance_transform_edt(road == 1) * RES
        d_road = np.where(road == 1, -d_in, d_out).astype(np.float32)
        d_road = np.clip(d_road, -40.0, 40.0)
        # ---- height: terrain + undulation + beds / allees / carriageways, smoothed over 3 m
        r = rng(self.seed, 91)
        und = (_value_noise((h, w), 80, r) - 0.5) * 2.0 * 0.32 + (_value_noise((h, w), 34, r) - 0.5) * 2.0 * 0.13
        z = np.asarray(terrain_height(X, Y), np.float32)
        land = dr > 0.0
        z = z + und.astype(np.float32) * UNDULATION_M / 0.45 * land
        z = z + LAWN_RAISE_M * (cls == CLS_LAWN) - ALLEE_SINK_M * (cls == CLS_GRAVEL) - KERB_M * (cls == CLS_ASPHALT)
        z = uniform_filter(z, size=3, mode="nearest")
        self.z = z.astype(np.float32)
        self.cls = cls
        self.width = width
        self.d_road = d_road

    # ------------------------------------------------------------------ sampling
    def _bilinear(self, arr, x, y):
        fx = np.clip((np.asarray(x, np.float64) - self.x0) / RES - 0.5, 0, self.w - 1.001)
        fy = np.clip((np.asarray(y, np.float64) - self.y0) / RES - 0.5, 0, self.h - 1.001)
        i0 = np.floor(fx).astype(int); j0 = np.floor(fy).astype(int)
        tx = fx - i0; ty = fy - j0
        a = arr.astype(np.float64)
        return (a[j0, i0] * (1 - tx) * (1 - ty) + a[j0, i0 + 1] * tx * (1 - ty)
                + a[j0 + 1, i0] * (1 - tx) * ty + a[j0 + 1, i0 + 1] * tx * ty)

    def height(self, x, y):
        return self._bilinear(self.z, x, y)

    def nearest(self, arr, x, y):
        i = np.clip(np.floor((np.asarray(x, np.float64) - self.x0) / RES).astype(int), 0, self.w - 1)
        j = np.clip(np.floor((np.asarray(y, np.float64) - self.y0) / RES).astype(int), 0, self.h - 1)
        return arr[j, i]

    def klass(self, x, y):
        return self.nearest(self.cls, x, y)

    def road_distance(self, x, y):
        return self._bilinear(self.d_road, x, y)

    def normal(self):
        """Per-texel upward normal of the height raster (for the mesh vertices)."""
        gy, gx = np.gradient(self.z, RES)
        n = np.stack([-gx, -gy, np.ones_like(gx)], -1)
        return (n / np.linalg.norm(n, axis=-1, keepdims=True)).astype(np.float32)

    def set_trample(self, xy, radius_m=6.0, strength=1.0):
        """Crowd wear: splat the agent / group positions (N,2) into the trample channel."""
        import cv2
        if xy is None or len(xy) == 0:
            return
        m = np.zeros((self.h, self.w), np.float32)
        p = self._px(np.asarray(xy, np.float64)[:, :2])
        ok = (p[:, 0] >= 0) & (p[:, 0] < self.w) & (p[:, 1] >= 0) & (p[:, 1] < self.h)
        np.add.at(m, (p[ok, 1], p[ok, 0]), 1.0)
        m = cv2.GaussianBlur(m, (0, 0), radius_m / RES)
        if m.max() > 0:
            m = m / np.percentile(m[m > 0], 97)
        self.trample = np.clip(m * strength, 0.0, 1.0).astype(np.float32)

    def texture_rgba(self):
        """RGBA float32 (h, w, 4): d_road, class + width/64, z, trample  (uploaded as RGBA16F)."""
        g = self.cls.astype(np.float32) + np.minimum(self.width, 60.0) / 64.0
        return np.ascontiguousarray(np.stack([self.d_road, g, self.z, self.trample], -1).astype(np.float32))

    def rect_uniform(self):
        """(x0, y0, 1/w_m, 1/h_m) so the shader maps world xy to texture uv."""
        return (float(self.x0), float(self.y0), 1.0 / (self.x1 - self.x0), 1.0 / (self.y1 - self.y0))


def ground_map(feats=None, seed=1830) -> GroundMap:
    if "map" not in _CACHE:
        _CACHE["map"] = GroundMap(feats, seed)
    return _CACHE["map"]


def ground_height(x, y, fallback=None):
    """Rendered ground height (m) at world (x, y): the detailed raster inside the detail region, `fallback(x, y)`
    (default terrain_height) elsewhere. Scalar in -> float out; arrays broadcast."""
    x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
    shp = np.broadcast(x, y).shape
    xb = np.broadcast_to(x, shp).ravel(); yb = np.broadcast_to(y, shp).ravel()
    z = np.asarray((fallback or terrain_height)(xb, yb), np.float64).copy()
    m = inside_region(xb, yb)
    if m.any():
        z[m] = ground_map().height(xb[m], yb[m])
    return float(z[0]) if shp == () else z.reshape(shp)


def ground_class(x, y):
    """Ground class code at (x, y) (see CLS_*); -1 outside the detail region."""
    x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
    shp = np.broadcast(x, y).shape
    xb = np.broadcast_to(x, shp).ravel(); yb = np.broadcast_to(y, shp).ravel()
    c = np.full(xb.shape, -1, np.int32)
    m = inside_region(xb, yb)
    if m.any():
        c[m] = ground_map().klass(xb[m], yb[m])
    return int(c[0]) if shp == () else c.reshape(shp)
