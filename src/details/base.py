"""Shared pieces of the detail-generator library: instances, seeded randomness, ranges, presets and mesh helpers.

A *detail generator* is a pure, deterministic module (no GL, no engine imports) that turns parameters and a seed into
geometry for one kind of world detail: a rubble heap, a wrecked vehicle, a fallen cable... See ``src/details/__init__``
for the module contract. Everything here is generic: places, monuments and streets are data, never code.
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from src.procgen.mesh import Mesh, make_mesh, merge_meshes

ROOT = Path(__file__).resolve().parents[2]
PRESET_ROOT = ROOT / "presets" / "details"
LODS = ("near", "far")


@dataclass(frozen=True, slots=True)
class Instance:
    """One placed copy of a shared variant: x, y, z in metres, yaw in degrees, uniform scale, a variant index and a
    material name (resolved to an engine id by the instancer, not here)."""

    x: float
    y: float
    z: float
    yaw_deg: float
    scale: float
    variant: int
    material: str


def seeded_rng(seed: int, *salt: Any) -> np.random.Generator:
    """numpy Generator derived from ``seed`` and any hashable-by-repr salt. Stable across processes and versions."""
    h = hashlib.blake2b(repr((int(seed),) + tuple(salt)).encode(), digest_size=8).digest()
    return np.random.default_rng(int.from_bytes(h, "little"))


def resolve_ranges(obj: Any, rng: np.random.Generator) -> Any:
    """Replace every ``{"range": [lo, hi]}`` leaf by a seeded uniform draw (``{"range": [lo, hi], "int": true}`` by an
    integer draw) and every ``{"choice": [...]}`` by a seeded pick; recurse through dicts and lists in key order."""
    if isinstance(obj, Mapping):
        if set(obj) >= {"range"} and set(obj) <= {"range", "int"}:
            lo, hi = obj["range"]
            return int(rng.integers(int(lo), int(hi) + 1)) if obj.get("int") else float(rng.uniform(lo, hi))
        if set(obj) == {"choice"}:
            options = obj["choice"]
            return resolve_ranges(options[int(rng.integers(len(options)))], rng)
        return {k: resolve_ranges(obj[k], rng) for k in obj}
    if isinstance(obj, (list, tuple)):
        return [resolve_ranges(v, rng) for v in obj]
    return obj


def preset_path(generator: str, preset: str) -> Path:
    return PRESET_ROOT / generator / f"{preset}.json"


def list_presets(generator: str) -> list[str]:
    d = PRESET_ROOT / generator
    return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []


def load_preset(generator: str, preset: str) -> dict:
    """Preset file: ``{"_sources": [...], "_notes": "...", "_expected": {...}, "seed": int?, "params": {...}}``."""
    p = preset_path(generator, preset)
    if not p.is_file():
        raise ValueError(f"unknown preset {generator}/{preset}; have {list_presets(generator)}")
    return json.loads(p.read_text(encoding="utf-8"))


# ------------------------------------------------------------------- mesh helpers (numpy only, metres, Z up)
def _rot_z(points: np.ndarray, yaw_deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    out = points.copy()
    out[:, 0] = points[:, 0] * c - points[:, 1] * s
    out[:, 1] = points[:, 0] * s + points[:, 1] * c
    return out


def box(center: Sequence[float], size: Sequence[float], yaw_deg: float = 0.0, material: str = "stone",
        tilt_deg: tuple[float, float] = (0.0, 0.0)) -> Mesh:
    """Axis-aligned box (sx, sy, sz) at ``center``, optionally tilted about X/Y then yawed about Z."""
    sx, sy, sz = (float(v) / 2 for v in size)
    v = np.array([[-sx, -sy, -sz], [sx, -sy, -sz], [sx, sy, -sz], [-sx, sy, -sz],
                  [-sx, -sy, sz], [sx, -sy, sz], [sx, sy, sz], [-sx, sy, sz]], dtype=np.float64)
    v = _tilt(v, *tilt_deg)
    v = _rot_z(v, yaw_deg) + np.asarray(center, dtype=np.float64)
    f = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4],
                  [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]], dtype=np.int32)
    return make_mesh(v, f, material)


def _tilt(v: np.ndarray, tilt_x_deg: float, tilt_y_deg: float) -> np.ndarray:
    if tilt_x_deg:
        c, s = math.cos(math.radians(tilt_x_deg)), math.sin(math.radians(tilt_x_deg))
        v = np.stack([v[:, 0], v[:, 1] * c - v[:, 2] * s, v[:, 1] * s + v[:, 2] * c], axis=1)
    if tilt_y_deg:
        c, s = math.cos(math.radians(tilt_y_deg)), math.sin(math.radians(tilt_y_deg))
        v = np.stack([v[:, 0] * c + v[:, 2] * s, v[:, 1], -v[:, 0] * s + v[:, 2] * c], axis=1)
    return v


def cylinder(base_center: Sequence[float], radius: float, height: float, sides: int = 12, material: str = "metal",
             axis: str = "z", yaw_deg: float = 0.0, radius_top: float | None = None) -> Mesh:
    """Prism/cone frustum along Z (``axis="z"``) or lying along X (``axis="x"``, then yawed). ``base_center`` is the
    centre of the bottom cap (of the end cap at x=0 for ``axis="x"``)."""
    n = max(3, int(sides))
    a = np.linspace(0.0, 2 * math.pi, n, endpoint=False)
    rt = radius if radius_top is None else radius_top
    ring_b = np.stack([radius * np.cos(a), radius * np.sin(a), np.zeros(n)], axis=1)
    ring_t = np.stack([rt * np.cos(a), rt * np.sin(a), np.full(n, height)], axis=1)
    v = np.concatenate([ring_b, ring_t, [[0, 0, 0], [0, 0, height]]])
    if axis == "x":
        v = np.stack([v[:, 2], v[:, 1], v[:, 0]], axis=1)
    v = _rot_z(v, yaw_deg) + np.asarray(base_center, dtype=np.float64)
    f = []
    for i in range(n):
        j = (i + 1) % n
        f += [[i, j, n + j], [i, n + j, n + i], [2 * n, j, i], [2 * n + 1, n + i, n + j]]
    return make_mesh(v, np.asarray(f, dtype=np.int32), material)


def prism(footprint: Sequence[Sequence[float]], z0: float, z1: float, material: str = "stone") -> Mesh:
    """Extrude a convex-ish polygon (x, y points, counter-clockwise) between z0 and z1 (fan-triangulated caps)."""
    p = np.asarray(footprint, dtype=np.float64)
    n = len(p)
    if n < 3:
        raise ValueError("prism needs at least 3 footprint points")
    v = np.concatenate([np.c_[p, np.full(n, z0)], np.c_[p, np.full(n, z1)]])
    f = []
    for i in range(1, n - 1):
        f += [[0, i + 1, i], [n, n + i, n + i + 1]]
    for i in range(n):
        j = (i + 1) % n
        f += [[i, j, n + j], [i, n + j, n + i]]
    return make_mesh(v, np.asarray(f, dtype=np.int32), material)


def merge(meshes: Iterable[Mesh], material: str | None = None) -> Mesh:
    return merge_meshes(list(meshes), material)


def group_by_material(meshes: Iterable[Mesh]) -> list[Mesh]:
    """One merged Mesh per material, in order of first appearance (the multi-material output of a generator)."""
    order: list[str] = []
    groups: dict[str, list[Mesh]] = {}
    for m in meshes:
        if m.material not in groups:
            order.append(m.material)
            groups[m.material] = []
        groups[m.material].append(m)
    return [merge_meshes(groups[k]) for k in order]


def ground_at_zero(meshes: Sequence[Mesh]) -> list[Mesh]:
    """Shift a group of meshes together so the lowest point of the whole group is z = 0."""
    zmin = min(float(m.positions[:, 2].min()) for m in meshes)
    out = []
    for m in meshes:
        p = m.positions.copy()
        p[:, 2] -= zmin
        out.append(make_mesh(p, m.faces, m.material))
    return out


def output_bounds(out: Any) -> tuple[np.ndarray, np.ndarray]:
    """(min xyz, max xyz) of a generator output (Mesh, list of Mesh, or list of Instance)."""
    if isinstance(out, Mesh):
        return out.bounds
    items = list(out)
    if items and isinstance(items[0], Mesh):
        lo = np.min([m.positions.min(axis=0) for m in items], axis=0)
        hi = np.max([m.positions.max(axis=0) for m in items], axis=0)
        return lo, hi
    if items and isinstance(items[0], Instance):
        pts = np.array([[i.x, i.y, i.z] for i in items], dtype=np.float64)
        return pts.min(axis=0), pts.max(axis=0)
    raise ValueError("a generator must return a Mesh, a non-empty list of Mesh or a non-empty list of Instance")


# ------------------------------------------------------------------- engine-facing adapter
def params_from_mapping(params_cls: Any, raw: Mapping[str, Any], seed: int, name: str = "") -> Any:
    """Build a ``Params`` from a plain mapping, as the engine's instancer hands it over.

    The instancer reads a preset file, drops the ``_`` keys and merges the group's own ``params`` on top, so the
    mapping it passes is ``{"params": {...}, "seed": n, **overrides}``: the nested ``params`` of the preset plus any
    flat overrides. A plain parameter dict (no ``params`` key) is accepted too. Ranges and choices are resolved with
    ``seed``; the preset's own ``seed`` is not used (the caller's seed rules, so each placement can differ)."""
    d = {k: v for k, v in dict(raw).items() if not str(k).startswith("_")}
    nested = d.pop("params", {}) or {}
    d.pop("seed", None)
    merged = {**nested, **d}
    return params_cls.from_dict(resolve_ranges(merged, seeded_rng(int(seed), name or params_cls.__name__, "params")))


def accepting_dicts(params_cls: Any, name: str = ""):
    """Decorator for a generator's ``generate``: also accept the plain-dict form of the engine's instancer, without
    changing what a ``Params`` call does."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(params, seed=0, lod="near"):
            if isinstance(params, Mapping):
                params = params_from_mapping(params_cls, params, seed, name or fn.__module__.rsplit(".", 1)[-1])
            return fn(params, seed, lod)
        return wrapper
    return deco
