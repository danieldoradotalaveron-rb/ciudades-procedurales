"""Silhouette footprints: WHAT SCREEN SHAPE each element of the library can produce.

K1 (key-fit) and K3 (the model trained on engine-made pairs) turn a silhouette blob into a library element. To do that
they need to know, per element, the proportion (height / width), whether it stands on the ground or hangs in the sky,
its size in metres (so its size in art pixels at a distance), and whether it reads as a solid shape, a smoke shape or a
sparse one (lattice, flock). That is a footprint.

Everything geometric is DERIVED, deterministically, from the generators themselves:

    landmark   the preset's Mesh (src.catalog.thumbs builders): bounds, and the fill of its front and side silhouettes
    detail     generator x preset at both LODs: bounds of the mesh / instances, times the scales plane recipes use
    people     a standard region sized from the preset, generated with src.people: figure heights, occupied extent
    event      the recipe's own ``footprint`` and ``place`` blocks (radius, height, distance), plus presets/footprints/events.json
    fx         presets/footprints/fx.json (smoke columns, fire glow, flocks: no mesh, no recipe)

What cannot be derived (tags, anchor, opacity overrides, plausible viewing distances, visual kind of an event) is DATA in
``presets/footprints/*.json``. A new element without a derivation fails tests/keyfit. No place is named here.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "presets" / "footprints"
FAMILIES = ("landmark", "detail", "people", "event", "fx")
ANCHORS = ("ground", "sky", "either")
OPACITIES = ("solid", "smoke", "sparse")
STANDARD_VFOV_DEG = 40.0
STANDARD_FRAME_HW = 1920.0 / 1080.0          # frame height / width of the vertical delivery format
MAX_ASPECT = 60.0


# ---------------------------------------------------------------------------------------------------- data model
@dataclass(frozen=True, eq=False)
class Footprint:
    family: str
    name: str
    preset: str | None
    kind: str
    aspect_range: tuple[float, float]          # height / width, over the viewing angles and the preset's size ranges
    anchor: str                                # ground | sky | either
    height_m_range: tuple[float, float]
    width_m_range: tuple[float, float]
    opacity: str                               # solid | smoke | sparse
    distance_m_range: tuple[float, float] = (10.0, 1000.0)   # plausible camera distance
    fill_range: tuple[float, float] = (0.5, 0.9)             # share of its bounding box that is covered on screen
    tags: tuple[str, ...] = ()
    blob_candidate: bool = True                # False: cannot be a silhouette blob (sound only, full-frame light...)
    source: str = "derived"
    notes: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return "/".join(p for p in (self.family, self.name, self.preset) if p)

    @property
    def typ_height_m(self) -> float:
        return _gmean(self.height_m_range)

    @property
    def typ_width_m(self) -> float:
        return _gmean(self.width_m_range)

    @property
    def typ_aspect(self) -> float:
        return _gmean(self.aspect_range)

    def px_at(self, distance_m: float, vfov_deg: float, out_height_px: float, size: str = "typ") -> tuple[float, float]:
        """(width, height) in art pixels of the element seen at ``distance_m`` with a vertical field of view of
        ``vfov_deg`` in a frame ``out_height_px`` tall. ``size`` picks the typical, smallest or largest size."""
        if distance_m <= 0 or out_height_px <= 0 or not 0 < vfov_deg < 180:
            raise ValueError("distance_m, out_height_px must be > 0 and vfov_deg in (0, 180)")
        px_per_m = out_height_px / (2.0 * distance_m * math.tan(math.radians(vfov_deg) / 2.0))
        pick = {"typ": (self.typ_width_m, self.typ_height_m), "min": (self.width_m_range[0], self.height_m_range[0]),
                "max": (self.width_m_range[1], self.height_m_range[1])}
        if size not in pick:
            raise ValueError(f"size must be one of {sorted(pick)}")
        w, h = pick[size]
        return w * px_per_m, h * px_per_m

    def relative_height_range(self, vfov_deg: float = STANDARD_VFOV_DEG) -> tuple[float, float]:
        """Share of the frame height the element covers at its usual sizes and distances: the central half (in log
        scale) of the size range over the central half of the distance window, so one extreme scale or distance does
        not make every blob feasible."""
        t = 2.0 * math.tan(math.radians(vfov_deg) / 2.0)
        h_lo, h_hi = _core(self.height_m_range)
        d_lo, d_hi = _core(self.distance_m_range)
        return h_lo / (d_hi * t), h_hi / (d_lo * t)

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("aspect_range", "height_m_range", "width_m_range", "distance_m_range", "fill_range", "tags"):
            d[k] = list(d[k])
        d["id"] = self.id
        return d


def _core(r, keep: float = 0.5) -> tuple[float, float]:
    """The central ``keep`` share (in log scale) of a range."""
    lo, hi = max(float(r[0]), 1e-3), max(float(r[1]), 1e-3)
    mid, half = math.sqrt(lo * hi), math.log(hi / lo) / 2.0 * keep
    return mid * math.exp(-half), mid * math.exp(half)


def _gmean(r) -> float:
    lo, hi = max(float(r[0]), 1e-3), max(float(r[1]), 1e-3)
    return math.sqrt(lo * hi)


def _rng2(lo: float, hi: float) -> tuple[float, float]:
    lo, hi = float(lo), float(hi)
    return (round(min(lo, hi), 4), round(max(lo, hi), 4))


def _aspect(h: tuple[float, float], w: tuple[float, float]) -> tuple[float, float]:
    """Aspect (height / width) range from a height range and a width range: smallest = low and wide."""
    lo = h[0] / max(w[1], 1e-3)
    hi = h[1] / max(w[0], 1e-3)
    lo, hi = min(max(lo, 1.0 / MAX_ASPECT), MAX_ASPECT), min(max(hi, 1.0 / MAX_ASPECT), MAX_ASPECT)
    return _rng2(lo, hi)


UNMODELLED_SPREAD = 1.5        # hand-declared sizes: aspect tolerance for shape variation the table cannot say


def _paired_aspect(h: tuple[float, float], w: tuple[float, float]) -> tuple[float, float]:
    """Aspect range when height and width grow together (a bigger plume is taller and wider), widened by
    UNMODELLED_SPREAD on each side. Used for recipes and tables, whose size ranges are not independent."""
    a, b = h[0] / max(w[0], 1e-3), h[1] / max(w[1], 1e-3)
    lo, hi = min(a, b) / UNMODELLED_SPREAD, max(a, b) * UNMODELLED_SPREAD
    return _rng2(min(max(lo, 1.0 / MAX_ASPECT), MAX_ASPECT), min(max(hi, 1.0 / MAX_ASPECT), MAX_ASPECT))


def _shape_tags(aspect: tuple[float, float]) -> tuple[str, ...]:
    a = _gmean(aspect)
    return ("tall_thin",) if a >= 2.5 else ("wide_low",) if a <= 0.6 else ()


@lru_cache(maxsize=None)
def _data(name: str) -> dict:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def _overrides(family: str, name: str) -> dict:
    return dict(_data("overrides").get(family, {}).get(name, {}))


def _distance(family: str) -> tuple[float, float]:
    return _rng2(*_data("overrides")["distance_m"][family])


def _opacity_from_mask(fill: float, solidity: float) -> str:
    r = _data("overrides")["sparse_rule"]
    sparse = solidity < r["solidity"] or (fill < r["fill"] and solidity < r["fill_solidity"])
    return "sparse" if sparse else "solid"


# ---------------------------------------------------------------------------------------------------- landmarks
def _mask_stats(mesh, view: str, size: int = 256) -> tuple[float, float] | None:
    """(bounding-box fill, mean row solidity) of the silhouette seen from ``view``; None without PIL."""
    from src.catalog import thumbs
    img = thumbs.silhouette(mesh, size, view)
    if img is None:
        return None
    dark = np.asarray(img) < 128
    ys, xs = np.nonzero(dark)
    if not len(xs):
        return None
    fill = float(dark.sum() / ((xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1)))
    spans = dark.any(axis=1)
    first = dark.argmax(axis=1)
    last = dark.shape[1] - 1 - dark[:, ::-1].argmax(axis=1)
    span = (last - first + 1)[spans].sum()
    return fill, float(dark.sum() / span)


def _landmark(generator: str, preset: str) -> Footprint:
    path = ROOT / "presets" / "landmarks" / generator / f"{preset}.json"
    return landmark_footprint(generator, preset, json.loads(path.read_text(encoding="utf-8")))


def landmark_footprint(generator: str, preset: str, doc: dict) -> Footprint:
    """Footprint of a landmark preset document (used by the catalog, which already holds the parsed file)."""
    from src.catalog import thumbs
    ov = _overrides("landmark", generator)
    mesh = None
    try:
        mesh = thumbs.landmark_mesh(generator, doc)
    except Exception:                                          # a bad preset must not stop the listing
        mesh = None
    stats: list[tuple[float, float]] = []
    if mesh is not None:
        lo, hi = mesh.bounds
        dx, dy = float(hi[0] - lo[0]), float(hi[1] - lo[1])
        height = float(hi[2])                                   # above the ground plane (foundations are below z = 0)
        source = "mesh"
        stats = [s for s in (_mask_stats(mesh, "front"), _mask_stats(mesh, "side")) if s is not None]
    else:
        exp = doc.get("_expected", {})
        if "height_m" not in exp or "width_m" not in exp:
            raise RuntimeError(f"landmark {generator}/{preset}: no mesh (scikit-image missing?) and no _expected size")
        dx = dy = float(exp["width_m"])
        height = float(exp["height_m"])
        source = "expected"
    wmin, wmax = min(dx, dy), max(dx, dy)
    fills = [s[0] for s in stats]
    fill_mean = float(np.mean(fills)) if fills else 0.6
    solid_mean = float(np.mean([s[1] for s in stats])) if stats else 0.9
    fill_rng = _rng2(min(fills), max(fills)) if fills else (0.4, 0.8)
    h_rng, w_rng = _rng2(height, height), _rng2(wmin, wmax)
    aspect = _aspect(h_rng, w_rng)
    tags = tuple(dict.fromkeys(tuple(ov.get("tags", ())) + _shape_tags(aspect)))
    return Footprint("landmark", generator, preset, generator, aspect, "ground", h_rng, w_rng,
                     ov.get("opacity", _opacity_from_mask(fill_mean, solid_mean)), _distance("landmark"), fill_rng, tags,
                     bool(ov.get("blob_candidate", True)), source,
                     "Bounds and silhouette fill from the preset's mesh; width spans the narrowest and widest view.",
                     {"fill_mean": round(fill_mean, 3), "solidity_mean": round(solid_mean, 3), "size_m": [round(dx, 2), round(dy, 2), round(height, 2)]})


# ---------------------------------------------------------------------------------------------------- details
@lru_cache(maxsize=1)
def _plane_scales() -> dict[str, tuple[float, float]]:
    """Per detail generator, the scale range plane recipes place it at (1, 1 when no recipe scales it)."""
    out: dict[str, list[float]] = {}
    for p in sorted((ROOT / "presets" / "planes").glob("*.json")):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        for e in doc.get("details", []) if isinstance(doc, dict) else []:
            s = e.get("scale") if isinstance(e, dict) else None
            if isinstance(s, (int, float)):
                s = [s, s]
            if isinstance(s, list) and len(s) == 2 and all(isinstance(v, (int, float)) for v in s):
                out.setdefault(e.get("generator", ""), []).extend(float(v) for v in s)
    return {g: (min(v), max(v)) for g, v in out.items()}


def _detail_size(generator: str, preset: str, lod: str, ov: dict) -> tuple[float, float, float]:
    from src import details
    from src.details.base import Instance, output_bounds
    out = details.build(generator, preset, lod=lod)
    lo, hi = output_bounds(out)
    sx, sy, sz = (float(v) for v in (hi - lo))
    first = out[0] if isinstance(out, list) and out else out
    if isinstance(first, Instance):                              # instances: positions only; pad by the item size
        pad = float(ov.get("instance_size_m", 0.8))
        sx, sy = sx + pad, sy + pad
        sz = max(sz, float(ov.get("instance_height_m", 0.5)))
    return sx, sy, sz


def _detail(generator: str, preset: str) -> Footprint:
    ov = _overrides("detail", generator)
    near = _detail_size(generator, preset, "near", ov)
    far = _detail_size(generator, preset, "far", ov)
    smin, smax = _plane_scales().get(generator, (1.0, 1.0))
    smin = min(smin, 1.0)
    h = [near[2], far[2]]
    wlo = [min(near[0], near[1]), min(far[0], far[1])]
    whi = [max(near[0], near[1]), max(far[0], far[1])]
    h_rng = _rng2(min(h) * smin, max(h) * smax)
    w_rng = _rng2(max(min(wlo) * smin, 0.05), max(whi) * smax)
    aspect = _aspect(_rng2(min(h), max(h)), _rng2(max(min(wlo), 0.05), max(whi)))     # scale does not change the shape
    tags = tuple(dict.fromkeys(tuple(ov.get("tags", ())) + _shape_tags(aspect)))
    blob = bool(ov.get("blob_candidate", True)) and h_rng[1] >= 0.3
    return Footprint("detail", generator, preset, generator, aspect, "ground", h_rng, w_rng,
                     ov.get("opacity", "solid"), _distance("detail"), (0.2, 0.8) if ov.get("opacity") == "sparse" else (0.5, 0.9),
                     tags, blob, "mesh",
                     "Bounds of the generator output at both LODs, times the scale range plane recipes use.",
                     {"base_size_m": [round(v, 2) for v in near], "scale_range": [smin, smax]})


# ---------------------------------------------------------------------------------------------------- people
def _standard_region(p, n: int) -> dict:
    """A rectangle sized from the preset's count / groups and spacing, long enough for line-like kinds."""
    sp = max(float(p.spacing_m), 0.5)
    by_count = n * sp * sp * 3.0
    by_groups = p.groups * (2 * p.radius_m + 2.0) ** 2 * 2.0
    area = max(by_count, by_groups, 40.0)
    length = math.sqrt(3.0 * area)
    if p.facing == "path":                                    # line-like kinds (queue, march, patrol) need the length
        length = max(length, n * sp * 1.4)
    width = max(area / length, float(p.width_m) + 2.0, 6.0)
    return {"polygon": [[0, 0], [length, 0], [length, width], [0, width]]}


def _people(kind: str, preset: str) -> Footprint:
    from src import people
    from src.people.base import resolve_ranges, seeded_rng
    spec = people.load_preset(kind, preset)
    seed = int(spec.get("seed", 0))
    mod = people.discover()[kind]
    p = mod.Params.from_dict(resolve_ranges(spec["params"], seeded_rng(seed, kind, preset, "params")))
    n_est = p.count if ("count" in spec["params"] or "groups" not in spec["params"]) else \
        int(p.groups * (p.group_size[0] + p.group_size[1]) / 2)
    insts = people.build(kind, preset, area=_standard_region(p, max(1, n_est)))
    if not insts:
        raise RuntimeError(f"people {kind}/{preset}: empty standard-region generation")
    xy = np.array([[i.x, i.y] for i in insts])
    pad = 0.6
    dx, dy = float(np.ptp(xy[:, 0])) + pad, float(np.ptp(xy[:, 1])) + pad
    heights = [i.figure_height_m for i in insts]
    h_rng = _rng2(min(heights), max(heights))
    w_rng = _rng2(min(dx, dy), max(dx, dy))
    aspect = _aspect(h_rng, w_rng)
    ov = _overrides("people", kind)
    tags = tuple(dict.fromkeys(tuple(ov.get("tags", ())) + _shape_tags(aspect)))
    return Footprint("people", kind, preset, kind, aspect, "ground", h_rng, w_rng, "solid", _distance("people"),
                     (0.3, 0.7), tags, True, "region",
                     "Figure heights and occupied extent of the preset generated in a standard region sized from its count.",
                     {"count": len(insts), "extent_m": [round(dx, 2), round(dy, 2)],
                      "density_per_m2": round(len(insts) / max(dx * dy, 1e-6), 3)})


# ---------------------------------------------------------------------------------------------------- events / fx
def _event(name: str) -> Footprint:
    from src import events_lib
    recipe = events_lib.load(name)
    table = _data("events")
    if name not in table:
        raise KeyError(f"event recipe {name!r} has no entry in presets/footprints/events.json")
    t = table[name]
    fp, place = recipe["footprint"], recipe["place"]
    geo = t.get("geometry", {})
    h = geo.get("height_m") or fp["height_m"]
    r = fp["radius_m"]
    w = geo.get("width_m") or [2.0 * r[0], 2.0 * r[1]]
    h_rng = _rng2(max(h[0], 0.0), max(h[1], 0.0))
    w_rng = _rng2(w[0], w[1])
    if h_rng[1] <= 0 or w_rng[1] <= 0:
        raise ValueError(f"event {name}: no geometry in the recipe footprint; add `geometry` to events.json")
    h_rng = (max(h_rng[0], 0.1), h_rng[1])
    w_rng = (max(w_rng[0], 0.1), w_rng[1])
    dist = place.get("distance_m") or _data("overrides")["distance_m"]["fx"]
    aspect = _rng2(*t["aspect"]) if "aspect" in t else _paired_aspect(h_rng, w_rng)
    tags = tuple(dict.fromkeys(tuple(t.get("tags", ())) + _shape_tags(aspect)))
    return Footprint("event", name, None, t["kind"], aspect, t["anchor"], h_rng, w_rng, t["opacity"],
                     _rng2(*dist), (0.35, 0.85) if t["opacity"] == "smoke" else (0.4, 0.9), tags,
                     bool(t["blob_candidate"]), "recipe",
                     "Height and width (2 x radius) from the recipe's footprint block; kind, anchor and opacity from events.json.",
                     {"screen": fp.get("screen"), "light": fp.get("light"), "band": place.get("band"),
                      "full_frame": bool(t.get("full_frame", False))})


def _fx(name: str) -> Footprint:
    t = _data("fx")[name]
    h_rng, w_rng = _rng2(*t["height_m"]), _rng2(*t["width_m"])
    aspect = _rng2(*t["aspect"]) if "aspect" in t else _paired_aspect(h_rng, w_rng)
    tags = tuple(dict.fromkeys(tuple(t.get("tags", ())) + _shape_tags(aspect)))
    return Footprint("fx", name, None, t["kind"], aspect, t["anchor"], h_rng, w_rng, t["opacity"],
                     _rng2(*t["distance_m"]), _rng2(*t["fill"]), tags, True, "table",
                     "Hand-declared in presets/footprints/fx.json (no mesh, no recipe).")


# ---------------------------------------------------------------------------------------------------- registry
def list_elements(family: str | None = None) -> list[tuple[str, str, str | None]]:
    """Every element the library offers as (family, name, preset), sorted. This is what coverage tests walk."""
    if family is not None and family not in FAMILIES:
        raise ValueError(f"family must be one of {FAMILIES}")
    out: list[tuple[str, str, str | None]] = []
    if family in (None, "landmark"):
        for p in sorted((ROOT / "presets" / "landmarks").glob("*/*.json")):
            out.append(("landmark", p.parent.name, p.stem))
    if family in (None, "detail"):
        from src import details
        for g in details.discover():
            out += [("detail", g, pr) for pr in details.list_presets(g)]
    if family in (None, "people"):
        from src import people
        for k in people.discover():
            out += [("people", k, pr) for pr in people.list_presets(k)]
    if family in (None, "event"):
        from src import events_lib
        out += [("event", n, None) for n in events_lib.names()]
    if family in (None, "fx"):
        out += [("fx", n, None) for n in sorted(k for k in _data("fx") if not k.startswith("_"))]
    return out


@lru_cache(maxsize=None)
def _footprint(family: str, name: str, preset: str | None) -> Footprint:
    if family == "landmark":
        return _landmark(name, preset)
    if family == "detail":
        return _detail(name, preset)
    if family == "people":
        return _people(name, preset)
    if family == "event":
        return _event(name)
    if family == "fx":
        return _fx(name)
    raise ValueError(f"family must be one of {FAMILIES}")


def footprint_of(family: str, name: str, preset: str | None = None) -> Footprint:
    """Footprint of one element. ``name`` may be ``generator/preset`` for the preset-based families. With no preset on
    a preset-based family the footprint is the union over its presets (aspect, sizes) of that generator."""
    if family not in FAMILIES:
        raise ValueError(f"family must be one of {FAMILIES}")
    if preset is None and "/" in name:
        name, preset = name.split("/", 1)
    known = list_elements(family)
    if not any(k[1] == name for k in known):
        raise ValueError(f"unknown {family} element {name!r}; have {sorted({k[1] for k in known})}")
    if family in ("landmark", "detail", "people") and preset is None:
        return _union([_footprint(family, name, pr) for f, n, pr in known if n == name])
    if family in ("landmark", "detail", "people") and (family, name, preset) not in known:
        raise ValueError(f"unknown preset {preset!r} of {family}/{name}")
    return _footprint(family, name, None if family in ("event", "fx") else preset)


def _union(fps: list[Footprint]) -> Footprint:
    first = fps[0]
    lo = lambda attr, i: min(getattr(f, attr)[i] for f in fps)       # noqa: E731
    hi = lambda attr, i: max(getattr(f, attr)[i] for f in fps)       # noqa: E731
    ops = {f.opacity for f in fps}
    tags = tuple(dict.fromkeys(t for f in fps for t in f.tags))
    return Footprint(first.family, first.name, None, first.kind,
                     (lo("aspect_range", 0), hi("aspect_range", 1)), first.anchor,
                     (lo("height_m_range", 0), hi("height_m_range", 1)), (lo("width_m_range", 0), hi("width_m_range", 1)),
                     first.opacity if len(ops) == 1 else "solid", first.distance_m_range,
                     (lo("fill_range", 0), hi("fill_range", 1)), tags, any(f.blob_candidate for f in fps),
                     first.source, f"Union over {len(fps)} presets.", {"presets": [f.preset for f in fps]})


def catalog(family: str | None = None) -> list[dict]:
    """Every element with its footprint, as the key-fit candidate list (sorted by id; plain JSON-able dicts)."""
    rows = [_footprint(f, n, p).to_dict() for f, n, p in list_elements(family)]
    return sorted(rows, key=lambda r: r["id"])


# ---------------------------------------------------------------------------------------------------- ranking
WEIGHTS = {"aspect": 0.30, "height": 0.15, "anchor": 0.15, "opacity": 0.20, "fill": 0.10, "horizon": 0.10}
_ANCHOR_SCORE = {(True, "ground"): 1.0, (True, "either"): 0.8, (True, "sky"): 0.1,
                 (False, "sky"): 1.0, (False, "either"): 0.8, (False, "ground"): 0.1}
_OPACITY_SCORE = {("solid", "solid"): 1.0, ("smoke", "smoke"): 1.0, ("sparse", "sparse"): 1.0,
                  ("solid", "smoke"): 0.4, ("smoke", "solid"): 0.4, ("smoke", "sparse"): 0.5, ("sparse", "smoke"): 0.5,
                  ("solid", "sparse"): 0.3, ("sparse", "solid"): 0.3}
NEAR_FAR_M = 1500.0


def _interval_score(x: float, lo: float, hi: float, typ: float | None = None, tol: float = 0.5) -> float:
    """1 (0.8..1 inside, nearer to ``typ`` is better) when x is in [lo, hi]; decays with the log distance outside."""
    x, lo, hi = max(x, 1e-4), max(lo, 1e-4), max(hi, 1e-4)
    if lo <= x <= hi:
        if typ is None or hi <= lo * 1.0001:
            return 1.0
        spread = max(math.log(hi / lo) / 2.0, 0.3)
        return 1.0 - 0.2 * min(1.0, abs(math.log(x / typ)) / spread)
    d = math.log(lo / x) if x < lo else math.log(x / hi)
    return 0.8 * math.exp(-d / tol)


def _score(fp: Footprint, b: dict) -> tuple[float, dict, list[str]]:
    vfov = float(b.get("vfov_deg", STANDARD_VFOV_DEG))
    frame_hw = float(b.get("frame_hw", STANDARD_FRAME_HW))
    parts: dict[str, float] = {}
    why: list[str] = []
    a = float(b["aspect"])
    parts["aspect"] = _interval_score(a, *fp.aspect_range, typ=fp.typ_aspect)
    why.append(f"aspect {a:g} vs {fp.aspect_range[0]:g}..{fp.aspect_range[1]:g}")

    h = b.get("relative_height")
    if h is None:
        parts["height"] = 0.7
    else:
        rlo, rhi = fp.relative_height_range(vfov)
        parts["height"] = _interval_score(float(h), min(rlo, 1.0), max(min(rhi, 1.5), min(rlo, 1.0)), tol=0.7)
        why.append(f"relative height {float(h):g} vs {rlo:.3g}..{min(rhi, 1.5):.3g}")

    anchored = b.get("anchored_to_ground")
    parts["anchor"] = 0.6 if anchored is None else _ANCHOR_SCORE[(bool(anchored), fp.anchor)]
    why.append(f"anchor {fp.anchor} vs {'ground' if anchored else 'sky' if anchored is not None else 'unknown'}")

    hint = b.get("opacity_hint")
    parts["opacity"] = 0.7 if hint is None else _OPACITY_SCORE.get((hint, fp.opacity), 0.3)

    area, rel_h = b.get("relative_area"), b.get("relative_height")
    if area is None or rel_h is None:
        parts["fill"] = 0.7
    else:
        bbox_area = float(rel_h) * (float(rel_h) / max(a, 1e-3)) / frame_hw
        est = min(1.0, float(area) / max(bbox_area, 1e-9))
        parts["fill"] = _interval_score(max(est, 0.02), *fp.fill_range, tol=0.4)
        why.append(f"fill ~{est:.2f} vs {fp.fill_range[0]:g}..{fp.fill_range[1]:g}")

    nh = b.get("near_horizon")
    far_ok, near_ok = fp.distance_m_range[1] >= NEAR_FAR_M, fp.distance_m_range[0] < NEAR_FAR_M / 3
    parts["horizon"] = 0.7 if nh is None else (1.0 if far_ok else 0.4) if nh else (1.0 if near_ok else 0.5)

    score = sum(WEIGHTS[k] * parts[k] for k in WEIGHTS)
    return round(score, 4), {k: round(v, 3) for k, v in parts.items()}, why


def candidates_for_blob(blob_features: dict, top: int = 10, group: bool = True, families: tuple[str, ...] | None = None) -> list[dict]:
    """Library elements ranked by how well their footprint explains a silhouette blob.

    ``blob_features``: ``aspect`` (height / width, required), ``relative_height`` (share of the frame height),
    ``anchored_to_ground`` (bool), ``relative_area`` (share of the frame area), ``near_horizon`` (bool),
    ``opacity_hint`` (solid | smoke | sparse), optional ``vfov_deg`` and ``frame_hw``. Missing features score neutral.
    Score = weighted sum of aspect, height, anchor, opacity, fill and horizon fit (WEIGHTS), each in 0..1, with the
    parts and the reasons returned. Deterministic: ties break on family, name, preset. With ``group`` only the best
    preset of each (family, name) is kept."""
    if "aspect" not in blob_features or not float(blob_features["aspect"]) > 0:
        raise ValueError("blob_features needs a positive 'aspect' (height / width)")
    hint = blob_features.get("opacity_hint")
    if hint is not None and hint not in OPACITIES:
        raise ValueError(f"opacity_hint must be one of {OPACITIES}")
    rows = []
    for fam, name, preset in list_elements():
        if families and fam not in families:
            continue
        fp = _footprint(fam, name, preset)
        if not fp.blob_candidate:
            continue
        s, parts, why = _score(fp, blob_features)
        rows.append({"id": fp.id, "family": fam, "name": name, "preset": preset, "kind": fp.kind, "score": s,
                     "parts": parts, "why": why})
    rows.sort(key=lambda r: (-r["score"], r["family"], r["name"], r["preset"] or ""))
    if group:
        seen, kept = set(), []
        for r in rows:
            key = (r["family"], r["name"])
            if key not in seen:
                seen.add(key)
                kept.append(r)
        rows = kept
    return rows[:top]
