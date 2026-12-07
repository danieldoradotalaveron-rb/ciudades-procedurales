"""Generic parametric dome: body, drum, dome profile, lantern and finial.

The model is a stack along +Z: a square or circular body, an optional
cylindrical drum, a dome shaped by a revolution profile, an optional lantern
and an optional finial. It carries no place-specific knowledge; concrete
buildings live as data in ``presets/landmarks/dome/*.json``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from typing import Any, Mapping, Sequence

import numpy as np
from numpy.typing import NDArray

from .mesh import Mesh, make_mesh, vertex_normals
from .sdf import cylinder_z, rounded_box, union

PROFILES = ("hemisphere", "pointed", "onion")
BASE_SHAPES = ("square", "circular")
_ONION_PEAK = 0.35  # normalized dome height at which an onion is widest


@dataclass(frozen=True, slots=True)
class DomeParameters:
    """Dimensions in metres. ``drum_radius_m`` is also the dome spring radius."""

    base_shape: str = "circular"
    base_size_m: float = 12.0  # side of the square, or radius of the circle
    base_height_m: float = 8.0
    drum_radius_m: float = 6.0
    drum_height_m: float = 4.0  # 0 puts the dome directly on the body
    dome_profile: str = "hemisphere"
    dome_height_m: float = 6.0
    pointed_factor: float = 1.6  # "pointed": > 1, larger is sharper
    onion_bulge: float = 0.3  # "onion": extra relative radius at the belly
    lantern_radius_m: float = 0.0
    lantern_height_m: float = 0.0
    finial_height_m: float = 0.0
    material: str = "dome_stone"

    def __post_init__(self) -> None:
        if self.base_shape not in BASE_SHAPES:
            raise ValueError(f"base_shape must be one of {BASE_SHAPES}")
        if self.dome_profile not in PROFILES:
            raise ValueError(f"dome_profile must be one of {PROFILES}")
        positive = (
            self.base_size_m,
            self.base_height_m,
            self.drum_radius_m,
            self.dome_height_m,
        )
        nonneg = (
            self.drum_height_m,
            self.lantern_radius_m,
            self.lantern_height_m,
            self.finial_height_m,
            self.onion_bulge,
        )
        if not np.isfinite(positive + nonneg + (self.pointed_factor,)).all():
            raise ValueError("dome dimensions must be finite")
        if min(positive) <= 0:
            raise ValueError("base size/height, drum radius and dome height must be > 0")
        if min(nonneg) < 0:
            raise ValueError("drum, lantern, finial heights and bulge must be >= 0")
        base_half = self.base_size_m / 2.0 if self.base_shape == "square" else self.base_size_m
        if self.drum_radius_m > base_half:
            raise ValueError("drum_radius_m must not exceed the body half-extent")
        if self.dome_profile == "pointed" and self.pointed_factor <= 1.0:
            raise ValueError("pointed_factor must be > 1")
        if self.dome_profile == "onion" and self.onion_bulge > 1.0:
            raise ValueError("onion_bulge must be <= 1")
        if (self.lantern_radius_m > 0) != (self.lantern_height_m > 0):
            raise ValueError("lantern radius and height must be both zero or both > 0")
        if self.lantern_radius_m >= self.drum_radius_m:
            raise ValueError("lantern_radius_m must be smaller than drum_radius_m")
        if not self.material.strip():
            raise ValueError("material must be non-empty")

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "DomeParameters":
        """Build from a preset dict; keys starting with ``_`` are metadata."""

        if not isinstance(d, Mapping):
            raise ValueError("dome parameters must be a mapping")
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in d.items() if not str(k).startswith("_")}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"unknown dome parameters: {unknown}")
        try:
            return cls(**data)
        except TypeError as exc:
            raise ValueError(f"invalid dome parameters: {exc}") from exc

    @property
    def dome_base_z(self) -> float:
        return self.base_height_m + self.drum_height_m

    @property
    def apex_z(self) -> float:
        return self.dome_base_z + self.dome_height_m

    @property
    def overall_height_m(self) -> float:
        return self.apex_z + self.lantern_height_m + self.finial_height_m

    @property
    def overall_width_m(self) -> float:
        body = self.base_size_m if self.base_shape == "square" else 2 * self.base_size_m
        belly = 2 * self.drum_radius_m
        if self.dome_profile == "onion":
            belly *= 1.0 + self.onion_bulge
        return max(body, belly)


def dome_radius_at(t: Any, p: DomeParameters) -> NDArray[np.float64]:
    """Dome radius at normalized height ``t`` in [0, 1] (0 spring, 1 apex)."""

    t = np.clip(np.asarray(t, dtype=np.float64), 0.0, 1.0)
    r0 = p.drum_radius_m
    if p.dome_profile == "hemisphere":
        return r0 * np.sqrt(1.0 - t * t)
    if p.dome_profile == "pointed":
        return r0 * (1.0 - t) ** (1.0 / p.pointed_factor)
    peak = _ONION_PEAK
    lower = r0 * (1.0 + p.onion_bulge * np.sin(0.5 * np.pi * np.minimum(t / peak, 1.0)))
    u = np.clip((t - peak) / (1.0 - peak), 0.0, 1.0)
    upper = r0 * (1.0 + p.onion_bulge) * np.cos(0.5 * np.pi * u)
    return np.where(t < peak, lower, upper)


def _lantern_start_z(p: DomeParameters) -> float:
    """Height where the dome narrows to the lantern radius (tie-in point)."""

    if p.lantern_height_m <= 0:
        return p.apex_z
    lo, hi = 0.0 if p.dome_profile != "onion" else _ONION_PEAK, 1.0
    for _ in range(60):  # radius decreases monotonically on this branch
        mid = 0.5 * (lo + hi)
        if float(dome_radius_at(mid, p)) > p.lantern_radius_m:
            lo = mid
        else:
            hi = mid
    return p.dome_base_z + hi * p.dome_height_m


def _revolved(points: NDArray[np.float64], z0: float, z1: float, radius_fn) -> NDArray[np.float64]:
    rho = np.linalg.norm(points[..., :2], axis=-1)
    r = radius_fn(np.clip((points[..., 2] - z0) / (z1 - z0), 0.0, 1.0))
    return np.maximum(np.maximum(rho - r, z0 - points[..., 2]), points[..., 2] - z1)


def dome_sdf(points: NDArray[np.floating], parameters: DomeParameters | None = None) -> NDArray[np.float64]:
    """Signed distance (exact zero set); negative samples are inside."""

    p = parameters or DomeParameters()
    pts = np.asarray(points, dtype=np.float64)
    if pts.shape[-1:] != (3,):
        raise ValueError("points must end in an XYZ axis of length 3")
    fields_: list[NDArray[np.float64]] = []
    bh = p.base_height_m
    if p.base_shape == "square":
        half = p.base_size_m / 2.0
        r = min(0.02 * p.base_size_m, bh / 4.0)
        fields_.append(rounded_box(pts, (0, 0, bh / 2), (half, half, bh / 2), r))
    else:
        fields_.append(cylinder_z(pts, (0, 0, bh / 2), p.base_size_m, bh / 2))
    if p.drum_height_m > 0:
        fields_.append(
            cylinder_z(pts, (0, 0, bh + p.drum_height_m / 2), p.drum_radius_m, p.drum_height_m / 2)
        )
    fields_.append(
        _revolved(pts, p.dome_base_z, p.apex_z, lambda t: dome_radius_at(t, p))
    )
    if p.lantern_height_m > 0:
        top = p.apex_z + p.lantern_height_m
        fields_.append(
            _revolved(pts, _lantern_start_z(p), top, lambda t: np.full_like(t, p.lantern_radius_m))
        )
    if p.finial_height_m > 0:
        base_r = 0.2 * p.lantern_radius_m if p.lantern_height_m > 0 else 0.1 * p.drum_radius_m
        z0 = p.apex_z + p.lantern_height_m
        fields_.append(
            _revolved(
                pts, z0 - 1e-3, z0 + p.finial_height_m,
                lambda t: base_r * (1.0 - 0.5 * t),
            )
        )
    return union(fields_)


def _grid_shape(grid_size: int | Sequence[int], p: DomeParameters) -> tuple[int, int, int]:
    if np.isscalar(grid_size):
        n = int(grid_size)
        nz = max(24, int(round(n * p.overall_height_m / p.overall_width_m)))
        nx = ny = n
    else:
        try:
            nx, ny, nz = (int(v) for v in grid_size)
        except (TypeError, ValueError) as exc:
            raise ValueError("grid_size must be an int or (nx, ny, nz)") from exc
    if min(nx, ny, nz) < 20:
        raise ValueError("each grid dimension must be at least 20")
    return nx, ny, nz


def generate_dome(
    parameters: DomeParameters | None = None,
    *,
    grid_size: int | Sequence[int] = 96,
) -> Mesh:
    """Marching-cubes mesh in metres, Z up, centred on XY, ``min(z) == 0``.

    An int ``grid_size`` sets the XY resolution and derives Z from the aspect
    ratio. Deterministic: no randomness.
    """

    try:
        from skimage.measure import marching_cubes
    except ImportError as exc:  # pragma: no cover - host dependency
        raise RuntimeError("generate_dome requires scikit-image") from exc

    p = parameters or DomeParameters()
    nx, ny, nz = _grid_shape(grid_size, p)
    half = p.overall_width_m / 2.0
    pad = max(0.3, 0.04 * half)
    vpad = max(0.3, 0.02 * p.overall_height_m)
    xs = np.linspace(-half - pad, half + pad, nx)
    ys = np.linspace(-half - pad, half + pad, ny)
    zs = np.linspace(-vpad, p.overall_height_m + vpad, nz)
    z, y, x = np.meshgrid(zs, ys, xs, indexing="ij")
    field = dome_sdf(np.stack((x, y, z), axis=-1), p).astype(np.float32)
    spacing = (zs[1] - zs[0], ys[1] - ys[0], xs[1] - xs[0])
    verts_zyx, faces, _, _ = marching_cubes(
        field, level=0.0, spacing=spacing, method="lewiner", allow_degenerate=False
    )
    vertices = verts_zyx[:, ::-1] + np.array([xs[0], ys[0], zs[0]])
    triangles = faces[:, (0, 2, 1)]
    probe = vertex_normals(vertices, triangles)
    eps = min(spacing) * 0.2
    if np.median(dome_sdf(vertices + eps * probe, p) - dome_sdf(vertices - eps * probe, p)) < 0:
        triangles = triangles[:, (0, 2, 1)]
    vertices[:, 2] -= vertices[:, 2].min()
    return make_mesh(vertices, triangles, p.material)
