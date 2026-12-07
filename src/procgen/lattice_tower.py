"""Generic parametric lattice tower built from capsule bars.

The tower is a set of curved or straight legs joined by horizontal rings and
X or K diagonal bracing, with optional platforms and a top antenna. It is a
library generator: concrete towers are data in
``presets/landmarks/lattice_tower/*.json``.

Width convention: with 4 legs ``base_width_m`` / ``top_width_m`` is the side of
the square through the leg centrelines; with 3 legs it is the circumscribed
diameter of the triangle through the leg centrelines.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

from .mesh import Mesh, make_mesh
from .sdf import capsule

_PATTERNS = ("x", "k")
_MIN_BAR_STEPS = 1.5


@dataclass(frozen=True)
class Platform:
    height_m: float
    side_m: float


@dataclass(frozen=True)
class LatticeTowerParams:
    legs: int
    base_width_m: float
    top_width_m: float
    height_m: float
    curvature: float
    platforms: tuple[Platform, ...]
    pattern: str
    panels: int
    bar_thickness_m: float
    antenna_height_m: float
    antenna_radius_m: float
    material: str = "lattice_steel"

    def __post_init__(self) -> None:
        if self.legs not in (3, 4):
            raise ValueError("legs must be 3 or 4")
        for name in ("base_width_m", "top_width_m", "height_m", "bar_thickness_m"):
            value = getattr(self, name)
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if self.top_width_m > self.base_width_m:
            raise ValueError("top_width_m must not exceed base_width_m")
        if not 0.0 <= self.curvature <= 1.0:
            raise ValueError("curvature must be in [0, 1]")
        if self.pattern not in _PATTERNS:
            raise ValueError(f"pattern must be one of {_PATTERNS}")
        if not isinstance(self.panels, int) or self.panels < 1:
            raise ValueError("panels must be an integer >= 1")
        if self.antenna_height_m < 0 or self.antenna_radius_m < 0:
            raise ValueError("antenna height and radius must be >= 0")
        if self.antenna_height_m > 0 and self.antenna_radius_m <= 0:
            raise ValueError("antenna_radius_m must be positive when there is an antenna")
        body = self.height_m - self.antenna_height_m
        if body <= 2 * self.bar_thickness_m:
            raise ValueError("antenna leaves no room for the tower body")
        previous = 0.0
        for p in self.platforms:
            if p.side_m <= 0 or not math.isfinite(p.side_m):
                raise ValueError("platform side_m must be positive")
            if not previous < p.height_m < body:
                raise ValueError(
                    "platform heights must be increasing and inside the tower body"
                )
            previous = p.height_m
        if not self.material.strip():
            raise ValueError("material must be non-empty")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "LatticeTowerParams":
        if not isinstance(d, Mapping):
            raise ValueError("lattice tower parameters must be a mapping")
        required = (
            "legs", "base_width_m", "top_width_m", "height_m", "bar_thickness_m",
        )
        missing = [k for k in required if k not in d]
        if missing:
            raise ValueError(f"missing lattice tower parameters: {missing}")
        try:
            platforms = tuple(
                Platform(float(p["height_m"]), float(p["side_m"]))
                for p in d.get("platforms", [])
            )
            antenna = d.get("antenna", {}) or {}
            return cls(
                legs=int(d["legs"]),
                base_width_m=float(d["base_width_m"]),
                top_width_m=float(d["top_width_m"]),
                height_m=float(d["height_m"]),
                curvature=float(d.get("curvature", 0.0)),
                platforms=platforms,
                pattern=str(d.get("pattern", "x")),
                panels=int(d.get("panels", 4)),
                bar_thickness_m=float(d["bar_thickness_m"]),
                antenna_height_m=float(antenna.get("height_m", 0.0)),
                antenna_radius_m=float(antenna.get("radius_m", 0.0)),
                material=str(d.get("material", "lattice_steel")),
            )
        except (KeyError, TypeError) as exc:
            raise ValueError(f"invalid lattice tower parameters: {exc!r}") from exc


def _half_width(p: LatticeTowerParams, t: float) -> float:
    """Leg half-width (or circumradius for 3 legs) at body fraction ``t``."""

    s = 1.0 - t
    exponent = 1.0 + 3.0 * p.curvature
    return p.top_width_m / 2 + (p.base_width_m - p.top_width_m) / 2 * s**exponent


def _leg_points(p: LatticeTowerParams, w: float) -> np.ndarray:
    if p.legs == 4:
        return np.array([(w, w), (-w, w), (-w, -w), (w, -w)], dtype=np.float64)
    angles = np.radians([0.0, 120.0, 240.0])
    return np.stack((w * np.cos(angles), w * np.sin(angles)), axis=1)


def _levels(p: LatticeTowerParams, z0: float, z1: float) -> list[float]:
    stops = [z0] + [pl.height_m for pl in p.platforms] + [z1]
    levels = [z0]
    for a, b in zip(stops[:-1], stops[1:]):
        for i in range(1, p.panels + 1):
            levels.append(a + (b - a) * i / p.panels)
    return levels


def _bars(p: LatticeTowerParams) -> list[tuple[np.ndarray, np.ndarray, float]]:
    r = p.bar_thickness_m / 2
    z0 = r
    z1 = p.height_m - p.antenna_height_m
    span = z1 - z0
    levels = _levels(p, z0, z1)
    rings = []
    for z in levels:
        w = _half_width(p, (z - z0) / span)
        rings.append(np.array([(x, y, z) for x, y in _leg_points(p, w)]))
    n = p.legs
    bars: list[tuple[np.ndarray, np.ndarray, float]] = []
    for lo, hi in zip(rings[:-1], rings[1:]):
        for i in range(n):
            bars.append((lo[i], hi[i], r))  # leg segment
    for ring in rings:
        for i in range(n):
            bars.append((ring[i], ring[(i + 1) % n], r))  # horizontal ring
    for lo, hi in zip(rings[:-1], rings[1:]):
        for i in range(n):
            j = (i + 1) % n
            if p.pattern == "x":
                bars.append((lo[i], hi[j], r))
                bars.append((lo[j], hi[i], r))
            else:  # K: mid-point of leg i to both ends of leg j
                mid = (lo[i] + hi[i]) / 2
                bars.append((mid, lo[j], r))
                bars.append((mid, hi[j], r))
    if p.antenna_height_m > 0:
        ra = p.antenna_radius_m
        top = np.array([0.0, 0.0, z1])
        tip = np.array([0.0, 0.0, p.height_m - ra])
        bars.append((top, tip, ra))
    return bars


def _grid_step(p: LatticeTowerParams, grid_size: int) -> tuple[float, float]:
    """Return (step, padding) for ``grid_size`` cells on the longest axis."""

    pad = 2.0 * p.bar_thickness_m
    widest = max([p.base_width_m] + [pl.side_m for pl in p.platforms])
    longest = max(widest, p.height_m) + 2 * pad
    return longest / (grid_size - 1), pad


def min_grid_size(p: LatticeTowerParams) -> int:
    """Smallest ``grid_size`` that resolves the thinnest bar of ``p``."""

    thinnest = p.bar_thickness_m
    if p.antenna_height_m > 0:
        thinnest = min(thinnest, 2 * p.antenna_radius_m)
    pad = 2.0 * p.bar_thickness_m
    widest = max([p.base_width_m] + [pl.side_m for pl in p.platforms])
    longest = max(widest, p.height_m) + 2 * pad
    return int(math.ceil(1 + _MIN_BAR_STEPS * longest / thinnest))


def generate_lattice_tower(params: LatticeTowerParams, grid_size: int = 192) -> Mesh:
    """Extract the lattice tower with marching cubes.

    ``grid_size`` is the number of grid points on the longest axis. Raises
    ``ValueError`` if the thinnest bar is below 1.5 grid steps.
    """

    try:
        from skimage.measure import marching_cubes
    except ImportError as exc:  # pragma: no cover - host dependency
        raise RuntimeError(
            "generate_lattice_tower requires scikit-image; install "
            "src/procgen/REQUIREMENTS.txt"
        ) from exc
    if not isinstance(grid_size, (int, np.integer)) or grid_size < 8:
        raise ValueError("grid_size must be an integer >= 8")
    step, pad = _grid_step(params, int(grid_size))
    minimum = min_grid_size(params)
    if grid_size < minimum:
        raise ValueError(
            f"bars are thinner than {_MIN_BAR_STEPS} grid steps; "
            f"grid_size must be at least {minimum} (got {grid_size})"
        )
    widest = max([params.base_width_m] + [pl.side_m for pl in params.platforms])
    half = widest / 2 + pad
    nxy = int(math.ceil(2 * half / step)) + 1
    nz = int(math.ceil((params.height_m + 2 * pad) / step)) + 1
    origin = np.array([-half, -half, -pad])
    axes = [origin[i] + step * np.arange(n) for i, n in enumerate((nxy, nxy, nz))]
    far = float(step * 4)
    field = np.full((nxy, nxy, nz), far, dtype=np.float32)

    def window(lo: np.ndarray, hi: np.ndarray):
        i0 = np.maximum(np.floor((lo - origin) / step).astype(int) - 2, 0)
        i1 = np.minimum(np.ceil((hi - origin) / step).astype(int) + 3, [nxy, nxy, nz])
        sl = tuple(slice(a, b) for a, b in zip(i0, i1))
        g = np.meshgrid(*(axes[k][sl[k]] for k in range(3)), indexing="ij")
        return sl, np.stack(g, axis=-1)

    for a, b, r in _bars(params):
        sl, pts = window(np.minimum(a, b) - r, np.maximum(a, b) + r)
        field[sl] = np.minimum(field[sl], capsule(pts, a, b, r).astype(np.float32))
    pt = params.bar_thickness_m
    for pl in params.platforms:
        c = np.array([0.0, 0.0, pl.height_m])
        h = np.array([pl.side_m / 2, pl.side_m / 2, pt / 2])
        sl, pts = window(c - h, c + h)
        q = np.abs(pts - c) - h
        d = np.linalg.norm(np.maximum(q, 0.0), axis=-1) + np.minimum(q.max(axis=-1), 0.0)
        field[sl] = np.minimum(field[sl], d.astype(np.float32))

    verts, faces, _, _ = marching_cubes(
        field, level=0.0, spacing=(step, step, step),
        method="lewiner", allow_degenerate=False,
    )
    verts = verts + origin
    # Outward winding <=> positive signed volume.
    v = verts.astype(np.float64)
    tri = faces.astype(np.int64)
    volume = np.einsum(
        "ij,ij->i", v[tri[:, 0]], np.cross(v[tri[:, 1]], v[tri[:, 2]])
    ).sum() / 6.0
    if volume < 0:
        faces = faces[:, (0, 2, 1)]
    verts[:, 2] -= verts[:, 2].min()
    return make_mesh(verts, faces, params.material)
