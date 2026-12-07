"""Building blocks shared by the solid-object detail generators (rubble, facades, vehicles, furniture, barricades).

Private (leading underscore, so ``discover()`` skips it). Numpy only, metres, Z up. Everything is generic geometry:
lumpy boxes, rods between two points, extruded side profiles, rigid transforms and a strict ``Params`` parser.
"""

from __future__ import annotations

import math
from dataclasses import fields
from typing import Any, Mapping, Sequence

import numpy as np

from src.procgen.mesh import Mesh, make_mesh
from . import base


def params_from_dict(cls: type, d: Any, num: Mapping[str, tuple[float, float]] | None = None,
                     choices: Mapping[str, Sequence[str]] | None = None, any_order: Sequence[str] = ()) -> Any:
    """Strict ``Params`` constructor: unknown keys rejected, keys starting with ``_`` ignored, numbers range-checked
    (tuples element by element, lo <= hi), strings checked against ``choices``. Raises ValueError with the key name."""
    if not isinstance(d, Mapping):
        raise ValueError(f"{cls.__name__}: params must be a mapping, got {type(d).__name__}")
    num, choices = num or {}, choices or {}
    clean = {k: v for k, v in d.items() if not str(k).startswith("_")}
    defaults = {f.name: f.default for f in fields(cls)}
    unknown = sorted(set(clean) - set(defaults))
    if unknown:
        raise ValueError(f"{cls.__name__}: unknown parameter(s) {unknown}; valid: {sorted(defaults)}")

    def check_num(key: str, v: Any, default: Any) -> Any:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{cls.__name__}.{key}: expected a finite number, got {v!r}")
        lo, hi = num[key]
        if not lo <= v <= hi:
            raise ValueError(f"{cls.__name__}.{key}: {v} outside [{lo}, {hi}]")
        if isinstance(default, int) and not isinstance(default, bool):
            if float(v) != int(v):
                raise ValueError(f"{cls.__name__}.{key}: expected an integer, got {v!r}")
            return int(v)
        return float(v)

    out: dict[str, Any] = {}
    for k, v in clean.items():
        default = defaults[k]
        if k in choices:
            if v not in choices[k]:
                raise ValueError(f"{cls.__name__}.{k}: {v!r} not in {list(choices[k])}")
            out[k] = v
        elif isinstance(default, tuple):
            if not isinstance(v, (list, tuple)) or len(v) != len(default):
                raise ValueError(f"{cls.__name__}.{k}: expected {len(default)} numbers, got {v!r}")
            vals = tuple(check_num(k, x, default[0]) for x in v)
            if k not in any_order and list(vals) != sorted(vals):
                raise ValueError(f"{cls.__name__}.{k}: must be ascending, got {list(vals)}")
            out[k] = vals
        elif k in num:
            out[k] = check_num(k, v, default)
        elif isinstance(default, bool):
            if not isinstance(v, bool):
                raise ValueError(f"{cls.__name__}.{k}: expected true/false, got {v!r}")
            out[k] = v
        else:
            out[k] = v
    return cls(**out)


# ------------------------------------------------------------------------------------------------ transforms
def rot_matrix(rx: float = 0.0, ry: float = 0.0, rz: float = 0.0) -> np.ndarray:
    """Rotation about X, then Y, then Z (degrees)."""
    def m(a: float, axis: int) -> np.ndarray:
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        r = np.eye(3)
        i, j = [(1, 2), (2, 0), (0, 1)][axis]
        r[i, i], r[i, j], r[j, i], r[j, j] = c, -s, s, c
        return r
    return m(rz, 2) @ m(ry, 1) @ m(rx, 0)


def xform(meshes: Sequence[Mesh], R: np.ndarray, t: Sequence[float] = (0, 0, 0), pivot: Sequence[float] = (0, 0, 0)) -> list[Mesh]:
    """Rigidly rotate (about ``pivot``) then translate every mesh."""
    p0, tt = np.asarray(pivot, dtype=np.float64), np.asarray(t, dtype=np.float64)
    return [make_mesh((m.positions.astype(np.float64) - p0) @ R.T + p0 + tt, m.faces, m.material) for m in meshes]


def scale_z(meshes: Sequence[Mesh], factor: float, about_z: float) -> list[Mesh]:
    out = []
    for m in meshes:
        p = m.positions.astype(np.float64)
        p[:, 2] = about_z + (p[:, 2] - about_z) * factor
        out.append(make_mesh(p, m.faces, m.material))
    return out


# ----------------------------------------------------------------------------------------------- primitives
def lump(rng: np.random.Generator, center: Sequence[float], size: Sequence[float], material: str, yaw_deg: float = 0.0,
         tilt_deg: tuple[float, float] = (0.0, 0.0), jitter: float = 0.22) -> Mesh:
    """Irregular broken chunk: a box whose 8 corners are displaced by up to ``jitter`` of its size (12 triangles)."""
    b = base.box((0, 0, 0), size, 0.0, material)
    sz = np.asarray(size, dtype=np.float64)
    p = b.positions.astype(np.float64) + rng.uniform(-jitter, jitter, b.positions.shape) * sz
    m = make_mesh(p, b.faces, material)
    R = rot_matrix(tilt_deg[0], tilt_deg[1], yaw_deg)
    return xform([m], R, center)[0]


def rod(p0: Sequence[float], p1: Sequence[float], radius: float, material: str, sides: int = 6,
        radius_end: float | None = None) -> Mesh:
    """Cylinder/frustum from ``p0`` to ``p1`` (any direction)."""
    a, b = np.asarray(p0, dtype=np.float64), np.asarray(p1, dtype=np.float64)
    d = b - a
    length = float(np.linalg.norm(d))
    if length < 1e-6:
        raise ValueError("rod endpoints coincide")
    cyl = base.cylinder((0, 0, 0), radius, length, sides, material, radius_top=radius_end)
    u = d / length
    z = np.array([0.0, 0.0, 1.0])
    v = np.cross(z, u)
    c = float(z @ u)
    if np.linalg.norm(v) < 1e-9:
        R = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    else:
        vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
        R = np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))
    return xform([cyl], R, a)[0]


def side_prism(profile_xz: Sequence[Sequence[float]], y0: float, y1: float, material: str) -> Mesh:
    """Extrude a counter-clockwise (x, z) side profile across y in [y0, y1]."""
    pr = base.prism(profile_xz, y0, y1, material)
    p = pr.positions[:, [0, 2, 1]]
    return make_mesh(p, pr.faces[:, [0, 2, 1]], material)


def disc_polygon(rng: np.random.Generator, radius: float, n: int, irregular: float = 0.18) -> list[tuple[float, float]]:
    a = np.linspace(0, 2 * math.pi, n, endpoint=False)
    r = radius * (1.0 + rng.uniform(-irregular, irregular, n))
    return [(float(rr * math.cos(t)), float(rr * math.sin(t))) for rr, t in zip(r, a)]


def finish(meshes: Sequence[Mesh]) -> list[Mesh]:
    """Ground the whole group at z = 0 and return one Mesh per material (the generator output)."""
    return base.group_by_material(base.ground_at_zero(list(meshes)))


def centre_xy(meshes: Sequence[Mesh]) -> list[Mesh]:
    """Shift so the centre of the footprint bounding box is at x = y = 0."""
    lo = np.min([m.positions.min(axis=0) for m in meshes], axis=0)
    hi = np.max([m.positions.max(axis=0) for m in meshes], axis=0)
    c = (lo + hi) / 2
    return [make_mesh(m.positions.astype(np.float64) - [c[0], c[1], 0], m.faces, m.material) for m in meshes]


def check_lod(lod: str) -> None:
    if lod not in base.LODS:
        raise ValueError(f"lod must be one of {base.LODS}, got {lod!r}")
