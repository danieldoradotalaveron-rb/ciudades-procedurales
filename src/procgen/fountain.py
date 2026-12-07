"""Generic fountain and sculptural-group generator driven by data presets.

A fountain is a circular basin, an optional stack of bowls (tiers) and a list
of SDF bodies (the sculpture). Concrete monuments live in
``presets/landmarks/fountain/*.json``; nothing here is specific to one place.
Bodies are authored in a *reference frame* (``reference_size_m``) that is
stretched to ``sculpture_size_m``, so a preset can be re-dimensioned without
re-authoring. Front of a sculpture is +Y by convention.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from numpy.typing import NDArray

from .mesh import Mesh, make_mesh, vertex_normals
from .sdf import (
    capsule,
    cylinder_z,
    ellipsoid,
    rounded_box,
    sphere,
    torus_x,
    torus_z,
    union,
)

PRESET_DIR = Path(__file__).resolve().parents[2] / "presets" / "landmarks" / "fountain"

# shape -> number of values expected in "size"
SHAPES: dict[str, int] = {
    "ellipsoid": 3,
    "sphere": 1,
    "rounded_box": 3,
    "cylinder_z": 2,
    "capsule": 1,
    "torus_z": 2,
    "torus_x": 2,
}


def _finite_positive(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return number


def _vec(value: Any, n: int, name: str) -> tuple[float, ...]:
    try:
        items = tuple(float(v) for v in value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a list of {n} numbers") from exc
    if len(items) != n or not all(math.isfinite(v) for v in items):
        raise ValueError(f"{name} must be a list of {n} finite numbers")
    return items


@dataclass(frozen=True)
class Body:
    """One SDF primitive. ``position`` is the yaw pivot; capsules use ``start``/``end``
    as offsets from it. ``mirror_x`` adds a copy mirrored across x = 0."""

    shape: str
    size: tuple[float, ...]
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    yaw_deg: float = 0.0
    start: tuple[float, float, float] = (0.0, 0.0, 0.0)
    end: tuple[float, float, float] = (0.0, 0.0, 1.0)
    round_m: float = 0.0
    mirror_x: bool = False

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Body":
        if not isinstance(d, Mapping):
            raise ValueError("each body must be an object")
        shape = d.get("shape")
        if shape not in SHAPES:
            raise ValueError(f"unknown body shape {shape!r}; use one of {sorted(SHAPES)}")
        size = _vec(d.get("size"), SHAPES[shape], f"{shape} size")
        if min(size) <= 0:
            raise ValueError(f"{shape} size values must be positive")
        yaw = float(d.get("yaw_deg", 0.0))
        if not math.isfinite(yaw):
            raise ValueError("yaw_deg must be finite")
        round_m = float(d.get("round_m", 0.0))
        if not math.isfinite(round_m) or round_m < 0:
            raise ValueError("round_m must be finite and non-negative")
        return cls(
            shape=shape,
            size=size,
            position=_vec(d.get("position", (0, 0, 0)), 3, "position"),  # type: ignore[arg-type]
            yaw_deg=yaw,
            start=_vec(d.get("start", (0, 0, 0)), 3, "start"),  # type: ignore[arg-type]
            end=_vec(d.get("end", (0, 0, 1)), 3, "end"),  # type: ignore[arg-type]
            round_m=round_m,
            mirror_x=bool(d.get("mirror_x", False)),
        )

    def bound(self) -> tuple[float, float]:
        """Conservative (horizontal radius from the origin, top z) in the local frame."""
        px, py, pz = self.position
        if self.shape == "capsule":
            r = self.size[0]
            pts = np.array([self.start, self.end], dtype=float) + [px, py, pz]
            horiz = float(np.max(np.hypot(pts[:, 0], pts[:, 1]))) + r
            return horiz, float(pts[:, 2].max()) + r
        if self.shape in ("torus_z", "torus_x"):
            ext = self.size[0] + self.size[1]
            return math.hypot(px, py) + ext, pz + (self.size[1] if self.shape == "torus_z" else ext)
        if self.shape == "cylinder_z":
            return math.hypot(px, py) + self.size[0], pz + self.size[1]
        extent = float(np.max(self.size))
        top = self.size[0] if self.shape == "sphere" else self.size[2]
        return math.hypot(px, py) + extent * math.sqrt(2.0), pz + top


@dataclass(frozen=True)
class Basin:
    diameter_m: float = 21.0
    height_m: float = 0.65
    rim_m: float = 0.35
    floor_thickness_m: float = 0.16
    pedestal_diameter_m: float = 0.0

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Basin":
        if not isinstance(d, Mapping):
            raise ValueError("basin must be an object")
        base = cls()
        b = cls(
            diameter_m=_finite_positive(d.get("diameter_m", base.diameter_m), "basin.diameter_m"),
            height_m=_finite_positive(d.get("height_m", base.height_m), "basin.height_m"),
            rim_m=_finite_positive(d.get("rim_m", base.rim_m), "basin.rim_m"),
            floor_thickness_m=_finite_positive(
                d.get("floor_thickness_m", base.floor_thickness_m), "basin.floor_thickness_m"
            ),
            pedestal_diameter_m=float(d.get("pedestal_diameter_m", base.pedestal_diameter_m)),
        )
        if not math.isfinite(b.pedestal_diameter_m) or b.pedestal_diameter_m < 0:
            raise ValueError("basin.pedestal_diameter_m must be finite and >= 0")
        if b.rim_m * 2 >= b.diameter_m:
            raise ValueError("basin.rim_m must be smaller than the basin radius")
        if b.pedestal_diameter_m >= b.diameter_m:
            raise ValueError("basin.pedestal_diameter_m must be smaller than the diameter")
        return b


@dataclass(frozen=True)
class Tier:
    """A bowl stacked on the previous one: a stem of ``height_m`` topped by a bowl."""

    radius_m: float
    height_m: float
    stem_radius_m: float = 0.0  # 0 -> 15 % of the bowl radius

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "Tier":
        if not isinstance(d, Mapping):
            raise ValueError("each tier must be an object")
        r = _finite_positive(d.get("radius_m"), "tier.radius_m")
        h = _finite_positive(d.get("height_m"), "tier.height_m")
        s = float(d.get("stem_radius_m", 0.0))
        if not math.isfinite(s) or s < 0 or s >= r:
            raise ValueError("tier.stem_radius_m must be in [0, radius_m)")
        return cls(r, h, s)


@dataclass(frozen=True)
class FountainParams:
    basin: Basin = Basin()
    bodies: tuple[Body, ...] = ()
    tiers: tuple[Tier, ...] = ()
    reference_size_m: tuple[float, float, float] = (1.0, 1.0, 1.0)
    sculpture_size_m: tuple[float, float, float] = (1.0, 1.0, 1.0)
    scale: float = 1.0
    material: str = "stone"

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "FountainParams":
        if not isinstance(d, Mapping):
            raise ValueError("fountain params must be an object")
        ref = _vec(d.get("reference_size_m", (1, 1, 1)), 3, "reference_size_m")
        size = _vec(d.get("sculpture_size_m", ref), 3, "sculpture_size_m")
        if min(ref) <= 0 or min(size) <= 0:
            raise ValueError("reference_size_m and sculpture_size_m must be positive")
        material = d.get("material", "stone")
        if not isinstance(material, str) or not material.strip():
            raise ValueError("material must be a non-empty string")
        bodies = tuple(Body.from_dict(b) for b in d.get("bodies", ()))
        tiers = tuple(Tier.from_dict(t) for t in d.get("tiers", ()))
        if not bodies and not tiers:
            raise ValueError("a fountain needs at least one body or tier")
        return cls(
            basin=Basin.from_dict(d.get("basin", {})),
            bodies=bodies,
            tiers=tiers,
            reference_size_m=ref,  # type: ignore[arg-type]
            sculpture_size_m=size,  # type: ignore[arg-type]
            scale=_finite_positive(d.get("scale", 1.0), "scale"),
            material=material,
        )


def list_presets() -> tuple[str, ...]:
    return tuple(sorted(p.stem for p in PRESET_DIR.glob("*.json")))


def load_preset(name: str) -> FountainParams:
    path = PRESET_DIR / f"{name}.json"
    if not path.is_file():
        raise ValueError(f"unknown fountain preset {name!r}; available: {list_presets()}")
    return FountainParams.from_dict(json.loads(path.read_text(encoding="utf-8")))


def _rotate_yaw(p: NDArray[np.float64], pivot, yaw_deg: float) -> NDArray[np.float64]:
    """Points expressed in the frame of a body rotated by ``yaw_deg`` about ``pivot``."""
    if yaw_deg == 0.0:
        return p
    a = math.radians(yaw_deg)
    c, s = math.cos(a), math.sin(a)
    q = p - np.asarray(pivot, dtype=np.float64)
    out = q.copy()
    out[..., 0] = c * q[..., 0] + s * q[..., 1]
    out[..., 1] = -s * q[..., 0] + c * q[..., 1]
    return out + np.asarray(pivot, dtype=np.float64)


def _body_field(p: NDArray[np.float64], b: Body) -> NDArray[np.float64]:
    q = _rotate_yaw(p, b.position, b.yaw_deg)
    pos = np.asarray(b.position, dtype=np.float64)
    if b.shape == "ellipsoid":
        return ellipsoid(q, pos, b.size)
    if b.shape == "sphere":
        return sphere(q, pos, b.size[0])
    if b.shape == "rounded_box":
        return rounded_box(q, pos, b.size, b.round_m)
    if b.shape == "cylinder_z":
        return cylinder_z(q, pos, b.size[0], b.size[1])
    if b.shape == "capsule":
        return capsule(q, pos + b.start, pos + b.end, b.size[0])
    if b.shape == "torus_z":
        return torus_z(q, pos, b.size[0], b.size[1])
    return torus_x(q, pos, b.size[0], b.size[1])


def _sculpture_sdf(p: NDArray[np.float64], params: FountainParams) -> NDArray[np.float64]:
    if not params.bodies:
        return np.full(p.shape[:-1], np.inf)
    k = np.asarray(params.sculpture_size_m, dtype=np.float64) / np.asarray(
        params.reference_size_m, dtype=np.float64
    )
    k = k * params.scale
    local = p / k
    fields = []
    for b in params.bodies:
        fields.append(_body_field(local, b))
        if b.mirror_x:
            fields.append(_body_field(local * np.array([-1.0, 1.0, 1.0]), b))
    return union(fields) * float(k.min())


def _basin_and_tiers_sdf(p: NDArray[np.float64], params: FountainParams) -> NDArray[np.float64]:
    s = params.scale
    b = params.basin
    radius = b.diameter_m / 2.0 * s
    h = b.height_m * s
    fields = [
        cylinder_z(p, (0.0, 0.0, b.floor_thickness_m * s / 2.0), radius, b.floor_thickness_m * s / 2.0),
        torus_z(p, (0.0, 0.0, h * 0.65), radius - b.rim_m * s, b.rim_m * s),
    ]
    if b.pedestal_diameter_m > 0:
        fields.append(cylinder_z(p, (0.0, 0.0, h * 0.32), b.pedestal_diameter_m / 2.0 * s, h * 0.32))
    z = h if b.pedestal_diameter_m > 0 else b.floor_thickness_m * s
    for t in params.tiers:
        th, tr = t.height_m * s, t.radius_m * s
        stem = (t.stem_radius_m or 0.15 * t.radius_m) * s
        fields.append(cylinder_z(p, (0.0, 0.0, z + th / 2.0 - 0.01 * s), stem, th / 2.0 + 0.01 * s))
        lip = min(0.35 * th, 0.6 * s) 
        fields.append(cylinder_z(p, (0.0, 0.0, z + th - lip / 2.0), tr, lip / 2.0))
        z += th
    return union(fields)


def fountain_sdf(
    points: NDArray[np.floating], params: FountainParams
) -> NDArray[np.float64]:
    """Evaluate the complete fountain SDF; negative samples are inside stone."""
    p = np.asarray(points, dtype=np.float64)
    if p.shape[-1:] != (3,):
        raise ValueError("points must end in an XYZ axis of length 3")
    return np.minimum(_basin_and_tiers_sdf(p, params), _sculpture_sdf(p, params))


def _grid_shape(grid_size: int | Sequence[int]) -> tuple[int, int, int]:
    if np.isscalar(grid_size):
        nx = ny = int(grid_size)
        nz = max(24, int(round(int(grid_size) * 0.55)))
    else:
        try:
            nx, ny, nz = (int(v) for v in grid_size)
        except (TypeError, ValueError) as exc:
            raise ValueError("grid_size must be an int or (nx, ny, nz)") from exc
    if min(nx, ny, nz) < 20:
        raise ValueError("each grid dimension must be at least 20")
    return nx, ny, nz


def _extent(params: FountainParams) -> tuple[float, float]:
    """Conservative (horizontal radius, top z) of everything, in metres."""
    s = params.scale
    k = np.asarray(params.sculpture_size_m) / np.asarray(params.reference_size_m) * s
    radius = params.basin.diameter_m / 2.0 * s
    top = params.basin.height_m * s
    z = params.basin.height_m * s if params.basin.pedestal_diameter_m > 0 else params.basin.floor_thickness_m * s
    for t in params.tiers:
        radius = max(radius, t.radius_m * s)
        z += t.height_m * s
        top = max(top, z)
    for b in params.bodies:
        h, t = b.bound()
        radius = max(radius, h * float(max(k[0], k[1])))
        top = max(top, t * float(k[2]))
    return radius, top


def generate_fountain(
    params: FountainParams, grid_size: int | Sequence[int] = (112, 112, 64)
) -> Mesh:
    """Extract the fountain SDF with Lewiner marching cubes.

    Metres, Z-up, lowest vertex at ``z=0``; deterministic.
    """
    try:
        from skimage.measure import marching_cubes
    except ImportError as exc:  # pragma: no cover - host dependency
        raise RuntimeError(
            "generate_fountain requires scikit-image; install src/procgen/REQUIREMENTS.txt"
        ) from exc

    nx, ny, nz = _grid_shape(grid_size)
    radius, height = _extent(params)
    pad_h = max(0.35, radius * 0.04)
    pad_v = max(0.25, height * 0.07)
    xs = np.linspace(-radius - pad_h, radius + pad_h, nx)
    ys = np.linspace(-radius - pad_h, radius + pad_h, ny)
    zs = np.linspace(-pad_v, height + pad_v, nz)
    z, y, x = np.meshgrid(zs, ys, xs, indexing="ij")
    field = fountain_sdf(np.stack((x, y, z), axis=-1), params).astype(np.float32)
    spacing = (zs[1] - zs[0], ys[1] - ys[0], xs[1] - xs[0])
    verts_zyx, faces, _, _ = marching_cubes(
        field, level=0.0, spacing=spacing, method="lewiner", allow_degenerate=False
    )
    vertices = verts_zyx[:, ::-1]
    vertices += np.array([xs[0], ys[0], zs[0]], dtype=np.float64)
    # Reversing ZYX to XYZ changes handedness; restore outward face winding.
    triangles = faces[:, (0, 2, 1)]
    normals = vertex_normals(vertices, triangles)
    eps = min(spacing) * 0.2
    outside = fountain_sdf(vertices + eps * normals, params)
    inside = fountain_sdf(vertices - eps * normals, params)
    if np.median(outside - inside) < 0:
        triangles = triangles[:, (0, 2, 1)]
    vertices[:, 2] -= vertices[:, 2].min()
    return make_mesh(vertices, triangles, params.material)


__all__ = [
    "Basin",
    "Body",
    "FountainParams",
    "Tier",
    "fountain_sdf",
    "generate_fountain",
    "list_presets",
    "load_preset",
]
