"""Generic grid city block: optional chamfered corners, optional inner courtyard.

One generator for any gridded block form, chosen only by parameters:

* chamfer 0 and no courtyard: a solid rectangular block cut into lots (a
  street-grid block of a dense downtown);
* chamfer 0 and a courtyard: a closed perimeter block around an open or
  partly infilled patio;
* chamfered corners and a courtyard: the octagonal perimeter block of a
  planned expansion district.

Regional values (block size, chamfer, depth, storeys) are data: build the
parameters with ``GridBlockParameters.from_profile`` from a regional profile in
``presets/regions/`` or pass them directly.

Local frame: metres, Z up, block centre at the XY origin, ground at z = 0.
Storey heights, setbacks and frontages are production conventions unless the
profile that supplies them cites a source.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from typing import Mapping

import numpy as np

from .mesh import Mesh, make_mesh, merge_meshes

_SQRT2 = float(np.sqrt(2.0))


@dataclass(frozen=True, slots=True)
class GridBlockParameters:
    block_size_m: tuple[float, float] = (100.0, 100.0)  # extent in x and y
    chamfer_length_m: float = 0.0  # length of the chamfer edge; 0 = square corner
    buildable_depth_m: float | None = None  # wall depth street -> courtyard; None = solid block
    courtyard_built_fraction: float = 0.0  # share of the courtyard area built over
    courtyard_setback_m: float = 3.0  # gap between the perimeter wall and the infill
    courtyard_height_m: float | None = None  # infill height; None = ground_floor_height_m
    parcels_per_side: int | None = None  # None: derived from parcel_frontage_m
    parcel_frontage_m: tuple[float, float] = (8.0, 20.0)
    floors: tuple[int, int] = (3, 6)  # inclusive, ground floor counted
    ground_floor_height_m: float = 4.0
    floor_height_m: float = 3.2
    parapet_m: float = 1.0
    seed: int = 0
    material: str = "block_facade"

    def __post_init__(self) -> None:
        nums = (*self.block_size_m, self.ground_floor_height_m, self.floor_height_m,
                self.parapet_m, *self.parcel_frontage_m)
        if not np.isfinite(nums).all() or min(nums) <= 0:
            raise ValueError("grid block dimensions must be finite and positive")
        if not np.isfinite(self.chamfer_length_m) or self.chamfer_length_m < 0:
            raise ValueError("chamfer_length_m must be finite and >= 0")
        short = min(self.block_size_m)
        if self.chamfer_length_m / _SQRT2 >= short / 4.0:
            raise ValueError("chamfer is too large for the block")
        if self.buildable_depth_m is not None:
            if not np.isfinite(self.buildable_depth_m) or self.buildable_depth_m <= 0:
                raise ValueError("buildable_depth_m must be positive or None")
            if 2.0 * self.buildable_depth_m >= short - self.chamfer_length_m:
                raise ValueError("buildable_depth_m leaves no courtyard")
        elif self.courtyard_built_fraction:
            raise ValueError("courtyard_built_fraction needs buildable_depth_m")
        if not 0.0 <= self.courtyard_built_fraction <= 1.0:
            raise ValueError("courtyard_built_fraction must be in [0, 1]")
        if not np.isfinite(self.courtyard_setback_m) or self.courtyard_setback_m < 0:
            raise ValueError("courtyard_setback_m must be finite and >= 0")
        if self.courtyard_height_m is not None and not self.courtyard_height_m > 0:
            raise ValueError("courtyard_height_m must be positive or None")
        if self.parcels_per_side is not None and self.parcels_per_side < 1:
            raise ValueError("parcels_per_side must be >= 1")
        if not 1 <= self.floors[0] <= self.floors[1]:
            raise ValueError("floors must be an ascending pair >= 1")
        if self.parcel_frontage_m[0] > self.parcel_frontage_m[1]:
            raise ValueError("parcel_frontage_m must be (min, max)")
        if not self.material.strip():
            raise ValueError("material must be non-empty")
        if self.has_courtyard and self.courtyard_built_fraction:
            if self.courtyard_setback_m * 2.0 >= self._court_short() - 1e-9:
                raise ValueError("courtyard_setback_m leaves no room for infill")

    @property
    def has_courtyard(self) -> bool:
        return self.buildable_depth_m is not None

    def _court_short(self) -> float:
        return min(self.block_size_m) - 2.0 * (self.buildable_depth_m or 0.0)

    @classmethod
    def from_profile(cls, profile: Mapping, *, seed: int = 0) -> "GridBlockParameters":
        """Build parameters from a regional profile that has ``block_geometry``.

        The profile's ``courtyard.built_fraction_ground`` is the built share of
        the whole block footprint; it is converted to the share of the courtyard
        that the infill must cover on top of the perimeter wall.
        """

        arch = profile["architecture"]
        geo = arch["block_geometry"]
        floors = geo["floors"]
        side = float(geo["block_side_m"])
        court = geo.get("courtyard")
        kwargs: dict = {}
        if court is not None:
            kwargs["buildable_depth_m"] = court["inset_m"]
            ring = _outline(side / 2, side / 2, geo["chamfer_length_m"] / _SQRT2)
            inner = _inset(side / 2, side / 2, geo["chamfer_length_m"] / _SQRT2,
                           court["inset_m"])
            ring_area = _area(ring) - _area(inner)
            court_area = _area(inner)
            target = float(court["built_fraction_ground"]) * _area(ring)
            kwargs["courtyard_built_fraction"] = float(
                np.clip((target - ring_area) / court_area, 0.0, 1.0)
            )
        materials = arch.get("facade_materials")
        if materials:
            kwargs["material"] = materials[0]
        return cls(
            block_size_m=(side, side),
            chamfer_length_m=geo["chamfer_length_m"],
            parcel_frontage_m=tuple(geo.get("parcel_frontage_m", (8.0, 20.0))),
            floors=(floors["min"], floors["max"]),
            ground_floor_height_m=floors["ground_floor_height_m"],
            floor_height_m=arch["floor_height_m"],
            seed=seed,
            **kwargs,
        )


@dataclass(frozen=True, slots=True)
class Parcel:
    footprint: np.ndarray  # float64[n, 2], counter-clockwise, convex
    floors: int
    height_m: float  # including parapet


def _unit(key: str, seed: int, channel: str) -> float:
    payload = f"pac-procgen:grid_block:{key}:{int(seed)}:{channel}".encode()
    value = int.from_bytes(hashlib.blake2b(payload, digest_size=8).digest(), "big")
    return value / float(1 << 64)


def _outline(hx: float, hy: float, leg: float) -> np.ndarray:
    """CCW rectangle of half-extents (hx, hy); corners cut by ``leg`` if > 0."""

    if leg <= 0:
        return np.array([(hx, -hy), (hx, hy), (-hx, hy), (-hx, -hy)], dtype=np.float64)
    return np.array(
        [(hx - leg, -hy), (hx, -hy + leg), (hx, hy - leg), (hx - leg, hy),
         (-hx + leg, hy), (-hx, hy - leg), (-hx, -hy + leg), (-hx + leg, -hy)],
        dtype=np.float64,
    )


def _inset(hx: float, hy: float, leg: float, d: float) -> np.ndarray:
    """Outline moved inwards by ``d`` on every side, keeping 45 degree chamfers."""

    inner_leg = max(leg - d * (2.0 - _SQRT2), 0.5) if leg > 0 else 0.0
    return _outline(hx - d, hy - d, inner_leg)


def _area(poly: np.ndarray) -> float:
    x, y = poly.T
    return float(0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _clip(poly: np.ndarray, axis: int, bound: float, keep_below: bool) -> np.ndarray:
    """Sutherland-Hodgman clip of a convex polygon against ``coord <= bound``."""

    sign = 1.0 if keep_below else -1.0
    out: list[np.ndarray] = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        da, db = sign * (a[axis] - bound), sign * (b[axis] - bound)
        if da <= 0:
            out.append(a)
        if (da < 0 < db) or (db < 0 < da):
            out.append(a + (b - a) * (da / (da - db)))
    if not out:
        return np.empty((0, 2))
    pts = [out[0]]
    for q in out[1:]:
        if np.linalg.norm(q - pts[-1]) > 1e-9:
            pts.append(q)
    if len(pts) > 1 and np.linalg.norm(pts[0] - pts[-1]) <= 1e-9:
        pts.pop()
    return np.array(pts)


def _cuts(count: int, seed: int, key: str) -> np.ndarray:
    weights = np.array([0.7 + 0.6 * _unit(key, seed, str(k)) for k in range(count)])
    return np.concatenate(([0.0], np.cumsum(weights) / weights.sum()))


def _count(length: float, p: GridBlockParameters) -> int:
    if p.parcels_per_side is not None:
        return p.parcels_per_side
    return max(1, int(round(length / (sum(p.parcel_frontage_m) / 2.0))))


def _make_parcel(p: GridBlockParameters, quad: np.ndarray, key: str, k: int) -> Parcel:
    span = p.floors[1] - p.floors[0] + 1
    floors = p.floors[0] + int(_unit(key, p.seed, f"f{k}") * span) % span
    height = p.ground_floor_height_m + (floors - 1) * p.floor_height_m
    return Parcel(quad, floors, height + p.parapet_m)


def _ring_parcels(p: GridBlockParameters) -> list[Parcel]:
    hx, hy = p.block_size_m[0] / 2.0, p.block_size_m[1] / 2.0
    leg = p.chamfer_length_m / _SQRT2
    outer = _outline(hx, hy, leg)
    inner = _inset(hx, hy, leg, p.buildable_depth_m)
    n = len(outer)
    parcels: list[Parcel] = []
    for i in range(n):
        a0, a1 = outer[i], outer[(i + 1) % n]
        b0, b1 = inner[i], inner[(i + 1) % n]
        chamfer = leg > 0 and i % 2 == 0
        length = float(np.linalg.norm(a1 - a0))
        count = 1 if chamfer else _count(length, p)
        cuts = _cuts(count, p.seed, f"w{i}")
        for k in range(count):
            t0, t1 = cuts[k], cuts[k + 1]
            quad = np.array([a0 + (a1 - a0) * t0, a0 + (a1 - a0) * t1,
                             b0 + (b1 - b0) * t1, b0 + (b1 - b0) * t0])
            parcels.append(_make_parcel(p, quad, f"s{i}", k))
    return parcels


def _solid_parcels(p: GridBlockParameters) -> list[Parcel]:
    hx, hy = p.block_size_m[0] / 2.0, p.block_size_m[1] / 2.0
    outline = _outline(hx, hy, p.chamfer_length_m / _SQRT2)
    long_axis = 0 if hx >= hy else 1
    half_long = (hx, hy)[long_axis]
    count = _count(2.0 * half_long, p)
    cuts = _cuts(count, p.seed, "slice") * (2.0 * half_long) - half_long
    parcels: list[Parcel] = []
    for row, (lo, hi) in enumerate(((-np.inf, 0.0), (0.0, np.inf))):
        for k in range(count):
            poly = _clip(outline, long_axis, cuts[k + 1], True)
            if len(poly):
                poly = _clip(poly, long_axis, cuts[k], False)
            other = 1 - long_axis
            if len(poly) and np.isfinite(hi):
                poly = _clip(poly, other, hi, True)
            if len(poly) and np.isfinite(lo):
                poly = _clip(poly, other, lo, False)
            if len(poly) >= 3 and abs(_area(poly)) > 1e-6:
                if _area(poly) < 0:
                    poly = poly[::-1]
                parcels.append(_make_parcel(p, poly, f"r{row}", k))
    return parcels


def _courtyard_infill(p: GridBlockParameters) -> np.ndarray | None:
    if not (p.has_courtyard and p.courtyard_built_fraction > 0):
        return None
    hx, hy = p.block_size_m[0] / 2.0, p.block_size_m[1] / 2.0
    leg = p.chamfer_length_m / _SQRT2
    court = _inset(hx, hy, leg, p.buildable_depth_m)
    region = _inset(hx, hy, leg, p.buildable_depth_m + p.courtyard_setback_m)
    scale = np.sqrt(min(1.0, p.courtyard_built_fraction * _area(court) / _area(region)))
    return region * scale


def grid_block_parcels(params: GridBlockParameters | None = None) -> tuple[Parcel, ...]:
    """Perimeter (or lot) parcels; the courtyard infill is not a parcel."""

    p = params or GridBlockParameters()
    return tuple(_ring_parcels(p) if p.has_courtyard else _solid_parcels(p))


def _prism(footprint: np.ndarray, height: float, material: str) -> Mesh:
    n = len(footprint)
    bottom = np.column_stack((footprint, np.zeros(n)))
    top = np.column_stack((footprint, np.full(n, height)))
    vertices = np.vstack((bottom, top))
    faces: list[tuple[int, int, int]] = []
    for k in range(1, n - 1):  # footprint is convex
        faces.append((n, n + k, n + k + 1))  # top, up
        faces.append((0, k + 1, k))  # bottom, down
    for k in range(n):
        j = (k + 1) % n
        faces.append((k, j, n + j))
        faces.append((k, n + j, n + k))
    return make_mesh(vertices, np.array(faces, dtype=np.int32), material)


def grid_block(params: GridBlockParameters | None = None) -> Mesh:
    """Block of per-parcel prisms with optional chamfers and courtyard infill."""

    p = params or GridBlockParameters()
    meshes = [_prism(par.footprint, par.height_m, p.material) for par in grid_block_parcels(p)]
    infill = _courtyard_infill(p)
    if infill is not None:
        height = p.courtyard_height_m or p.ground_floor_height_m
        meshes.append(_prism(infill, height, p.material))
    return merge_meshes(meshes, p.material)
