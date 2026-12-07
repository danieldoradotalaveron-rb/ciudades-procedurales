"""Kit contract v2: a generator with variants, a deterioration state, sub-pieces, sockets, behaviours and a footprint.

A kit module exposes:
    NAME        "cathedral", ...
    Params      a frozen dataclass with ``from_dict`` (see ``Kit``)
    build(params, seed, state=0.0, lod="near") -> KitResult

and is a superset of the ``src/details`` contract: ``generate(params, seed, lod="near")`` returns ``list[Mesh]``
(``params`` may be the plain dict the instancer hands over; ``state`` is a parameter, default 0). Everything is metres,
Z up, centred on x = y = 0, lowest point z = 0. No place or monument is named here: a concrete building is a preset.

``state`` is the deterioration 0..1: 0 intact, ~0.3 damaged, ~0.6 collapsed, 1 rubble. Parts fail in order of their
structural rank (roofs and spires first, foundations last) and shed debris that conserves the lost volume, which is
what ``ruin_field`` consumes (``KitResult.debris``) so a ruin is coherent with the building it came from.
"""
from __future__ import annotations

import dataclasses
import functools
import importlib
import json
import math
import pkgutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import numpy as np

from src.details.base import resolve_ranges, seeded_rng
from src.procgen.mesh import Mesh

from . import geom

ROOT = Path(__file__).resolve().parents[2]
PRESET_ROOT = ROOT / "presets" / "kits"
LODS = ("near", "far")
STATE_NAMES = ((0.15, "intact"), (0.45, "damaged"), (0.85, "collapsed"), (1.01, "rubble"))
GRACE = 0.08
BEHAVIOUR_KINDS = ("rotate", "emit", "yield", "blink", "sway")


def state_name(s: float) -> str:
    return next(n for t, n in STATE_NAMES if s < t)


# ------------------------------------------------------------------------------------------ result types
@dataclass(frozen=True)
class Socket:
    """Where another generator can hook on: a position, an outward direction and a kind ("walkway", "cable", "pipe",
    "crane_base", "roof", "entry", "smoke", "camera_entry"...). ``accepts`` lists the kinds that fit."""
    id: str
    kind: str
    pos: tuple[float, float, float]
    dir: tuple[float, float, float] = (0.0, 0.0, 1.0)
    size_m: float = 1.0
    accepts: tuple[str, ...] = ()

    def yaw_deg(self) -> float:
        return math.degrees(math.atan2(self.dir[1], self.dir[0]))


@dataclass(frozen=True)
class Behaviour:
    """An animation the kit declares as data, run by the engine (A14) or a plugin layer. ``cycles`` is the integer
    number of periods per 15 s loop (rule 3); a behaviour that is not periodic uses ``cycles = 0`` and an event."""
    id: str
    kind: str
    pos: tuple[float, float, float]
    cycles: int = 1
    params: dict = field(default_factory=dict)
    event: str | None = None            # a "yield" starts at an event; the anchor is chosen by the scene


@dataclass
class KitResult:
    kit: str
    preset: str | None
    seed: int
    state: float
    meshes: list[Mesh]                   # the static geometry
    sockets: list[Socket]
    behaviours: list[Behaviour]
    tags: dict
    debris: dict                         # {"volume_m3", "radius_m", "materials": {name: fraction}}
    lost_volume_m3: float
    parts: dict[str, int]                # part id -> triangle count
    params: dict
    part_meshes: dict[str, list[Mesh]] = field(default_factory=dict)   # parts a behaviour animates (``params["part"]``), pivot in Behaviour.pos

    def all_meshes(self) -> list[Mesh]:
        """Everything at rest: the static meshes plus the animated parts (what a static consumer draws)."""
        return self.meshes + [m for ms in self.part_meshes.values() for m in ms]

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        ms = self.all_meshes()
        return np.min([m.positions.min(axis=0) for m in ms], axis=0), np.max([m.positions.max(axis=0) for m in ms], axis=0)

    def socket(self, sid: str) -> Socket:
        for s in self.sockets:
            if s.id == sid:
                return s
        raise KeyError(f"{self.kit} has no socket {sid!r}; has {[s.id for s in self.sockets]}")

    def footprint(self, res: int = 48) -> dict:
        return footprint(self.all_meshes(), res)

    def tri_count(self) -> int:
        return sum(len(m.faces) for m in self.all_meshes())


# ------------------------------------------------------------------------------------------ params
class Kit:
    """Mixin giving frozen-dataclass Params a strict ``from_dict`` (unknown keys are errors, lists become tuples)."""

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]):
        names = {f.name for f in dataclasses.fields(cls)}
        bad = set(d) - names
        if bad:
            raise ValueError(f"{cls.__module__}: unknown parameter(s) {sorted(bad)}; known: {sorted(names)}")
        return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items()})


def params_from_mapping(cls, raw: Mapping[str, Any], seed: int, name: str) -> tuple[Any, dict]:
    """The instancer hands over the preset file minus ``_`` keys (nested ``params``) plus the group's overrides. Returns
    (Params, extras) where extras are the non-parameter keys the kit reads itself: ``state``."""
    d = {k: v for k, v in dict(raw).items() if not str(k).startswith("_")}
    nested = d.pop("params", {}) or {}
    d.pop("seed", None)
    merged = resolve_ranges({**nested, **d}, seeded_rng(int(seed), name, "params"))
    extras = {k: merged.pop(k) for k in ("state",) if k in merged}
    return cls.from_dict(merged), extras


# ------------------------------------------------------------------------------------------ presets and registry
def list_presets(kit: str) -> list[str]:
    d = PRESET_ROOT / kit
    return sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []


def load_preset(kit: str, preset: str) -> dict:
    p = PRESET_ROOT / kit / f"{preset}.json"
    if not p.is_file():
        raise ValueError(f"unknown preset {kit}/{preset}; have {list_presets(kit)}")
    return json.loads(p.read_text(encoding="utf-8"))


@functools.lru_cache(maxsize=1)
def discover() -> dict[str, Any]:
    from src import kits
    found = {}
    for info in pkgutil.iter_modules(kits.__path__):
        if info.name.startswith("_") or info.name in ("base", "geom", "parts", "adapter", "preview"):
            continue
        mod = importlib.import_module(f"src.kits.{info.name}")
        if hasattr(mod, "NAME") and hasattr(mod, "build"):
            found[mod.NAME] = mod
    return dict(sorted(found.items()))


def build(kit: str, preset: str | None = None, seed: int = 1, state: float | None = None, lod: str = "near",
          overrides: Mapping[str, Any] | None = None) -> KitResult:
    """Build a kit from a preset (and optional parameter overrides) at a deterioration state."""
    mod = discover()[kit]
    raw: dict = {}
    if preset:
        raw = dict(load_preset(kit, preset))
    raw = {**raw, **(overrides or {})}
    params, extras = params_from_mapping(mod.Params, raw, seed, kit)
    s = float(state if state is not None else extras.get("state", raw.get("state", 0.0)))
    res = mod.build(params, seed, s, lod)
    res.preset = preset
    return res


# ------------------------------------------------------------------------------------------ deterioration helpers
def integrity(state: float, rank: float, window: float = 0.4) -> float:
    """1 while intact, 0 when gone. ``rank`` 0..1: how late the part fails (0 = first to go, 1 = last)."""
    eff = float(np.clip((state - GRACE) / (1.0 - GRACE), 0.0, 1.0))      # below GRACE everything is intact
    return float(np.clip(1.0 - (eff - rank * (1.0 - window)) / window, 0.0, 1.0))


def ragged_heights(shape: tuple[int, int], h: float, integ: float, rng, rough: float = 0.6, stub: float = 0.0) -> np.ndarray:
    """Per-cell heights of a broken solid of full height ``h``: all h at integ 1, a jagged stump in between."""
    amp = rough * 2.0 * min(integ, 1.0 - integ)
    cells = h * np.clip(integ + amp * rng.uniform(-1, 1, shape), 0.0, 1.0)
    return np.maximum(cells, h * stub * (1.0 - integ)) if stub else cells


def ragged_slab(b: geom.Builder, material: str, part: str, cx, cy, z0, w, d, h, integ, rng, cell_m=2.0,
                rough=0.6, stub=0.04, yaw=0.0, lod="near") -> float:
    """A box that breaks into a ragged stump. Intact -> one box. Returns the lost volume in m3."""
    if integ >= 0.999:
        b.add(material, geom.box(cx, cy, z0, w, d, h, yaw), part)
        return 0.0
    cm = cell_m * (2.0 if lod == "far" else 1.0)
    nx, ny = max(1, int(round(w / cm))), max(1, int(round(d / cm)))
    hs = ragged_heights((ny, nx), h, integ, rng, rough, stub)
    b.add(material, geom.column_grid(cx, cy, z0, w, d, hs, yaw), part)
    return float((h - hs).sum() * (w / nx) * (d / ny))


class DebrisLedger:
    """Collects lost volume per material and spills it as lumps around a centre when the kit is finished."""

    def __init__(self) -> None:
        self.vol: dict[str, float] = {}

    def lose(self, material: str, m3: float) -> None:
        if m3 > 0:
            self.vol[material] = self.vol.get(material, 0.0) + m3

    @property
    def total(self) -> float:
        return float(sum(self.vol.values()))

    def spec(self, radius_m: float, centre=(0.0, 0.0), extent=None) -> dict:
        t = self.total
        return {"volume_m3": round(t, 3), "radius_m": round(radius_m, 3), "centre": [float(centre[0]), float(centre[1])],
                "extent": [round(float(extent[0]), 3), round(float(extent[1]), 3)] if extent else None,
                "materials": {k: round(v / t, 4) for k, v in sorted(self.vol.items())} if t > 0 else {}}


def spill_debris(b: geom.Builder, rng, spec: dict, fill: float = 0.6, lod: str = "near", part: str = "debris",
                 max_lumps: int | None = None) -> None:
    """Heap ``fill`` x the lost volume as an elliptic mound (a faceted cone: volume = pi rx ry H / 3, so the lost volume is
    conserved) over ``spec['extent']`` = (rx, ry) metres, or a circle of ``spec['radius_m']``, widened if it would be steeper
    than rubble can stand; then sprinkle lumps of its materials over the slopes for texture."""
    vol = spec["volume_m3"] * fill
    if vol <= 0.05:
        return
    rx, ry = spec.get("extent") or (spec["radius_m"], spec["radius_m"])
    rx, ry = max(1.0, float(rx)), max(1.0, float(ry))
    hcap = 0.35 * min(rx, ry)
    f = max(1.0, (3.0 * vol / (math.pi * rx * ry * hcap)) ** (1.0 / 3.0))
    rx, ry = rx * f, ry * f
    H = 3.0 * vol / (math.pi * rx * ry)
    cx, cy = spec.get("centre", (0.0, 0.0))
    mats = list(spec["materials"].items()) or [("concrete_broken", 1.0)]
    probs = np.array([q for _, q in mats])
    probs = probs / probs.sum()
    main = mats[int(np.argmax(probs))][0]
    n = 14 if lod == "near" else 9
    ang = np.arange(n + 1) * 2 * math.pi / n
    rad = rng.uniform(0.8, 1.15, n)
    rad = np.append(rad, rad[0])
    ring = np.c_[cx + rx * rad * np.cos(ang), cy + ry * rad * np.sin(ang), np.zeros(n + 1)]
    apex = np.array([cx + rng.uniform(-0.12, 0.12) * rx, cy + rng.uniform(-0.12, 0.12) * ry, H * 1.0])
    tris = np.array([[apex, ring[i], ring[i + 1]] for i in range(n)])
    b.add(main, tris, part)
    # a normalising factor: the faceted cone is slightly smaller than the smooth one (radius noise averages ~0.97)
    count = min(max_lumps or (180 if lod == "near" else 60), int(20 + 4 * math.sqrt(vol)))
    size = float(np.clip(0.55 * H ** 0.5, 0.5, 2.4))
    for _ in range(count):
        r = math.sqrt(rng.uniform(0.0, 0.95))
        a = rng.uniform(0, 2 * math.pi)
        z = max(0.0, H * (1.0 - r)) * 0.92 - 0.25 * size
        mat = mats[int(rng.choice(len(mats), p=probs))][0]
        b.add(mat, geom.lump(cx + rx * r * math.cos(a), cy + ry * r * math.sin(a), max(0.0, z), size * rng.uniform(0.5, 1.3), rng), part)


# ------------------------------------------------------------------------------------------ footprint (silhouette)
def sample_surface(meshes: list[Mesh], n: int = 40000) -> np.ndarray:
    """Deterministic area-weighted surface samples (fixed internal seed): the basis of every silhouette."""
    rng = np.random.default_rng(12345)
    tris, areas = [], []
    for m in meshes:
        t = m.positions[m.faces]
        a = 0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1)
        tris.append(t)
        areas.append(a)
    t = np.concatenate(tris)
    a = np.concatenate(areas)
    idx = rng.choice(len(t), size=n, p=a / a.sum())
    u, v = rng.random(n), rng.random(n)
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    tt = t[idx]
    return tt[:, 0] + u[:, None] * (tt[:, 1] - tt[:, 0]) + v[:, None] * (tt[:, 2] - tt[:, 0])


def footprint(meshes: list[Mesh], res: int = 48) -> dict:
    """Silhouette masks from three orthographic views (front = XZ, side = YZ, plan = XY), each ``res`` cells on its
    longest side, plus bounds in metres. Derived from the geometry, so it never drifts from the mesh."""
    pts = sample_surface(meshes)
    lo = np.min([m.positions.min(axis=0) for m in meshes], axis=0)
    hi = np.max([m.positions.max(axis=0) for m in meshes], axis=0)
    out: dict[str, Any] = {"bounds_m": [lo.round(3).tolist(), hi.round(3).tolist()], "res": res}
    for name, (a, b) in {"front": (0, 2), "side": (1, 2), "plan": (0, 1)}.items():
        span = np.array([hi[a] - lo[a], hi[b] - lo[b]])
        scale = (res - 1) / max(span.max(), 1e-6)
        ij = np.floor((pts[:, [a, b]] - lo[[a, b]]) * scale).astype(int)
        w, h = (np.floor(span * scale).astype(int) + 1)
        mask = np.zeros((h, w), dtype=bool)
        mask[ij[:, 1].clip(0, h - 1), ij[:, 0].clip(0, w - 1)] = True
        # close single-cell gaps left by sampling
        pad = np.pad(mask, 1)
        grown = pad[1:-1, 1:-1] | (pad[:-2, 1:-1] & pad[2:, 1:-1]) | (pad[1:-1, :-2] & pad[1:-1, 2:])
        out[name] = grown[::-1]            # row 0 = top
        out[name + "_m_per_cell"] = float(1.0 / scale)
    out["height_m"] = float(hi[2] - lo[2])
    out["width_m"] = float(max(hi[0] - lo[0], hi[1] - lo[1]))
    return out


def mask_iou(a: np.ndarray, b: np.ndarray) -> float:
    """IoU of two masks after centring them on a common canvas (bottom-aligned, horizontally centred)."""
    h, w = max(a.shape[0], b.shape[0]), max(a.shape[1], b.shape[1])

    def put(m):
        c = np.zeros((h, w), bool)
        x0 = (w - m.shape[1]) // 2
        c[h - m.shape[0]:, x0:x0 + m.shape[1]] = m
        return c

    pa, pb = put(a), put(b)
    u = (pa | pb).sum()
    return float((pa & pb).sum() / u) if u else 1.0


# ------------------------------------------------------------------------------------------ composition (sockets)
def transform_meshes(meshes: list[Mesh], yaw_deg: float = 0.0, offset=(0.0, 0.0, 0.0)) -> list[Mesh]:
    c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)
    off = np.asarray(offset, dtype=np.float64)
    return [Mesh((m.positions @ R.T + off).astype(np.float32), (m.normals @ R.T).astype(np.float32), m.faces, m.material)
            for m in meshes]


def attach(parent: KitResult, child: KitResult, socket_id: str, child_socket: str | None = None,
           yaw_extra_deg: float = 0.0) -> KitResult:
    """Hook ``child`` onto ``parent``'s socket: the child's origin (or its ``child_socket``) lands on the socket and its
    +X axis points along the socket direction. Returns a new result; sockets of the child are prefixed ``socket_id/``."""
    sk = parent.socket(socket_id)
    if sk.accepts and child.kit not in sk.accepts and not (child_socket and child.socket(child_socket).kind in sk.accepts):
        raise ValueError(f"socket {socket_id} ({sk.kind}) accepts {sk.accepts}, not {child.kit}"
                         + ("" if child_socket else "; pass child_socket= a socket of a compatible kind"))
    yaw = sk.yaw_deg() + yaw_extra_deg
    anchor = np.zeros(3) if child_socket is None else np.array(child.socket(child_socket).pos)
    c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    Rm = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    rot_anchor = Rm @ anchor
    off = np.array(sk.pos) - rot_anchor
    kids = transform_meshes(child.meshes, yaw, off)
    kid_parts = {f"{socket_id}/{k}": transform_meshes(v, yaw, off) for k, v in child.part_meshes.items()}

    def place(p):
        return tuple(float(x) for x in (Rm @ np.array(p) + off))

    def rotd(d):
        return tuple(float(x) for x in Rm @ np.array(d))

    socks = [dataclasses.replace(x, id=f"{socket_id}/{x.id}", pos=place(x.pos), dir=rotd(x.dir)) for x in child.sockets]
    behs = [dataclasses.replace(x, id=f"{socket_id}/{x.id}", pos=place(x.pos),
                                params={**x.params, **({"part": f"{socket_id}/{x.params['part']}"} if "part" in x.params else {})})
            for x in child.behaviours]
    keep = [x for x in parent.sockets if x.id != socket_id]
    lost = parent.lost_volume_m3 + child.lost_volume_m3
    return dataclasses.replace(parent, meshes=parent.meshes + kids, part_meshes={**parent.part_meshes, **kid_parts}, sockets=keep + socks, behaviours=parent.behaviours + behs,
                               parts={**parent.parts, **{f"{socket_id}/{k}": v for k, v in child.parts.items()}},
                               lost_volume_m3=lost,
                               debris={**parent.debris, "volume_m3": round(parent.debris.get("volume_m3", 0) + child.debris.get("volume_m3", 0), 3)})


def finish(kit: str, seed: int, state: float, b: geom.Builder, sockets, behaviours, tags, ledger: DebrisLedger,
           radius_m: float, params: Any, lod: str, rng, spill: bool = True, centre=(0.0, 0.0), extent=None) -> KitResult:
    """Common tail of every kit: spill the debris, ground the geometry at z = 0, assemble the result."""
    spec = ledger.spec(radius_m, centre, extent)
    if spill:
        spill_debris(b, rng, spec, lod=lod)
    animated = {x.params["part"] for x in behaviours if isinstance(x.params.get("part"), str)}
    meshes = b.meshes(exclude=animated)
    part_meshes = {pt: b.meshes(only={pt}) for pt in sorted(animated)}
    part_meshes = {pt: ms for pt, ms in part_meshes.items() if ms}

    def clamp(ms):                      # anything a falling part pushed below the plinth line (-0.5 m) is clamped to it
        return [Mesh(np.maximum(m.positions, np.array([-1e9, -1e9, -0.5], np.float32)), m.normals, m.faces, m.material)
                if float(m.positions[:, 2].min()) < -0.5 - 1e-4 else m for m in ms]

    meshes, part_meshes = clamp(meshes), {k: clamp(v) for k, v in part_meshes.items()}
    everything = meshes + [m for ms in part_meshes.values() for m in ms]
    if not everything:
        raise ValueError(f"{kit}: empty geometry")
    z0 = min(float(m.positions[:, 2].min()) for m in everything)
    if abs(z0) > 1e-6:
        meshes = transform_meshes(meshes, 0.0, (0, 0, -z0))
        part_meshes = {k: transform_meshes(v, 0.0, (0, 0, -z0)) for k, v in part_meshes.items()}
        sockets = [dataclasses.replace(s, pos=(s.pos[0], s.pos[1], s.pos[2] - z0)) for s in sockets]
        behaviours = [dataclasses.replace(x, pos=(x.pos[0], x.pos[1], x.pos[2] - z0)) for x in behaviours]
        everything = meshes + [m for ms in part_meshes.values() for m in ms]
    lo = np.min([m.positions.min(axis=0) for m in everything], axis=0)
    hi = np.max([m.positions.max(axis=0) for m in everything], axis=0)
    tags = {**tags, "state_name": state_name(state), "height_m": round(float(hi[2]), 2),
            "scale_m": round(float(max(hi[0] - lo[0], hi[1] - lo[1])), 2)}
    return KitResult(kit=kit, preset=None, seed=int(seed), state=float(state), meshes=meshes, sockets=list(sockets),
                     behaviours=list(behaviours), tags=tags, debris=spec, lost_volume_m3=ledger.total,
                     parts=dict(b.part_tris), params=dataclasses.asdict(params), part_meshes=part_meshes)


def make_generate(mod_name: str, params_cls, build_fn):
    """The details-compatible ``generate(params, seed, lod)`` of a kit module."""
    def generate(params, seed: int = 0, lod: str = "near"):
        state = 0.0
        if isinstance(params, Mapping):
            params, extras = params_from_mapping(params_cls, params, seed, mod_name)
            state = float(extras.get("state", 0.0))
        return build_fn(params, int(seed), state, lod).all_meshes()
    return generate


def rng_for(seed: int, kit: str, *salt) -> np.random.Generator:
    return seeded_rng(int(seed), "kit", kit, *salt)
