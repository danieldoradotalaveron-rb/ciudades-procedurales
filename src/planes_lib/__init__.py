"""Plane recipes: ``presets/planes/<name>.json`` expanded to concrete detail groups, people, events and layers.

No GL and no engine imports (numpy + the sibling libraries only). See ``presets/planes/README.md`` for the format.

    list_recipes(plane=None) -> list[dict]          name, plane, description (catalog rows)
    load_recipe(name) -> dict                       the raw recipe file
    validate_recipe(name_or_dict) -> list[str]      problems (empty = valid); cross-checks every registry
    expand_recipe(name, seed, density=1.0, depth_m=None, duration_s=None) -> dict
        {"name", "plane", "depth_m", "seed", "density",
         "details": {"groups": [...]},      # what the A10 instancer consumes today (scene.json::details.groups)
         "people": [...], "events": [...],  # pending: placement by A11, timeline types by A14
         "pair_atmosphere": str | None, "pair_look": str | None, "layers": {...}, "pending": [...]}

Ranges are resolved per seed (``{"range": [lo, hi]}``, ``{"choice": [...]}`` leaves and ``count: [lo, hi]``); the
density knob (0..1) only scales counts, so for one seed more density never means fewer of anything.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from src import details as _details
from src import events_lib as _events
from src import people as _people
from src.details.base import resolve_ranges, seeded_rng

ROOT = Path(__file__).resolve().parents[2]
PLANES_DIR = ROOT / "presets" / "planes"
ATMOSPHERES_DIR = ROOT / "presets" / "atmospheres"
LOOKS_DIR = ROOT / "presets" / "looks"

# short plane id -> name used by scene.json::planes (A11) and default depth band in metres from the camera
PLANES = {"xfg": "extreme_foreground", "fg": "foreground", "mid": "midground", "bg": "background", "far": "far"}
PLANE_DEPTHS = {"xfg": (2.0, 40.0), "fg": (40.0, 250.0), "mid": (250.0, 900.0), "bg": (900.0, 3000.0),
                "far": (3000.0, 14000.0)}
ON_VALUES = ("any", "road", "open", "lawn")
YAW_VALUES = ("random", "face_camera")
TOP_KEYS = {"details", "people", "events", "layers", "pair_atmosphere", "pair_look"}
DETAIL_KEYS = {"generator", "preset", "params", "count", "on", "scale", "material", "spacing_m", "depth_m", "x", "y",
               "yaw", "clear_landmark_m", "chance", "min_density"}
PEOPLE_KEYS = {"kind", "preset", "patches", "count", "on", "depth_m", "x", "y", "chance", "min_density"}
EVENT_KEYS = {"recipe", "t_frac", "t_s", "chance", "min_density"}
MATERIALS = ("concrete_broken", "metal_burnt", "cloth", "glass", "wood", "ash", "metal_painted", "plastic")
LAYER_KEYS = {"dust_motes", "paper_drift", "bird_flock", "cable_sparks"}
PENDING = ["people: needs A11 region solving (src/people regions from depth_m/on) and the A10 billboard path",
           "events: needs A14 registered timeline types; today expand with src.events_lib.expand(recipe, seed, t_s)",
           "pair_atmosphere: needs A13 stack; today apply its `now` merge-patch (presets/atmospheres)"]


def recipe_names() -> list[str]:
    return sorted(p.stem for p in PLANES_DIR.glob("*.json") if not p.name.startswith("_"))


def load_recipe(name: str) -> dict:
    if name not in recipe_names():
        raise ValueError(f"unknown plane recipe {name!r}; known: {recipe_names()}")
    return json.loads((PLANES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def list_recipes(plane: str | None = None) -> list[dict]:
    rows = []
    for n in recipe_names():
        r = load_recipe(n)
        if plane is None or r.get("_plane") == plane:
            rows.append({"name": n, "plane": r.get("_plane"), "description": r.get("_description", "")})
    return rows


# ------------------------------------------------------------------------------------------------ validation
def _options(v: Any) -> list:
    """All values a leaf can take: the options of a {"choice": [...]} or the value itself."""
    if isinstance(v, dict) and set(v) == {"choice"}:
        return [o for c in v["choice"] for o in _options(c)]
    return [v]


def _is_range(v: Any, allow_choice: bool = False) -> bool:
    if isinstance(v, dict):
        return set(v) >= {"range"} and set(v) <= {"range", "int"} and _is_pair(v["range"])
    return _is_pair(v)


def _is_pair(v: Any) -> bool:
    return (isinstance(v, (list, tuple)) and len(v) == 2
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) or _is_range(x) for x in v))


def _num(v: Any) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)) or (isinstance(v, dict) and _is_range(v))


def _check_common(where: str, g: dict, keys: set, err: list[str]) -> None:
    for k in g:
        if k not in keys:
            err.append(f"{where}: unknown key {k!r}")
    if "count" in g and not (_is_pair(g["count"]) and 0 <= _lo(g["count"]) <= _hi(g["count"])):
        err.append(f"{where}: count must be [lo, hi] with 0 <= lo <= hi")
    for k in ("depth_m", "x", "y", "scale"):
        if k in g and not _is_pair(g[k]):
            err.append(f"{where}: {k} must be a [lo, hi] pair")
    if "on" in g and any(o not in ON_VALUES for o in _options(g["on"])):
        err.append(f"{where}: on must be one of {ON_VALUES}")
    if "chance" in g and not (isinstance(g["chance"], (int, float)) and 0 <= g["chance"] <= 1):
        err.append(f"{where}: chance must be in 0..1")
    if "min_density" in g and not (isinstance(g["min_density"], (int, float)) and 0 <= g["min_density"] <= 1):
        err.append(f"{where}: min_density must be in 0..1")


def _lo(p):
    return float(p[0]["range"][0] if isinstance(p[0], dict) else p[0])


def _hi(p):
    return float(p[1]["range"][1] if isinstance(p[1], dict) else p[1])


def validate_recipe(recipe: str | dict) -> list[str]:
    """Problems found in a recipe (by name or as a dict); an empty list means it is valid."""
    name = recipe if isinstance(recipe, str) else str(recipe.get("_name", "<recipe>"))
    try:
        r = load_recipe(recipe) if isinstance(recipe, str) else recipe
    except ValueError as e:
        return [str(e)]
    err: list[str] = []
    if not str(r.get("_description", "")).strip():
        err.append("missing _description")
    elif "\n" in r["_description"]:
        err.append("_description must be one line")
    if r.get("_plane") not in PLANES:
        err.append(f"_plane must be one of {sorted(PLANES)}")
    for k in r:
        if not k.startswith("_") and k not in TOP_KEYS:
            err.append(f"unknown top-level key {k!r}")
    gens = _details.discover()
    for i, g in enumerate(r.get("details", [])):
        w = f"details[{i}]"
        _check_common(w, g, DETAIL_KEYS, err)
        gen = g.get("generator")
        if gen not in gens:
            err.append(f"{w}: generator {gen!r} does not exist")
            continue
        if "preset" not in g and "params" not in g:
            err.append(f"{w}: needs a preset or params")
        for p in _options(g["preset"]) if "preset" in g else []:
            if p not in _details.list_presets(gen):
                err.append(f"{w}: preset {gen}/{p} does not exist")
        if "count" not in g:
            err.append(f"{w}: count is required")
        for m in _options(g["material"]) if "material" in g else []:
            if m not in MATERIALS:
                err.append(f"{w}: material {m!r} is not an instancer material")
        for y in _options(g["yaw"]) if "yaw" in g else []:
            if y not in YAW_VALUES:
                err.append(f"{w}: yaw must be one of {YAW_VALUES}")
    kinds = _people.discover()
    for i, g in enumerate(r.get("people", [])):
        w = f"people[{i}]"
        _check_common(w, g, PEOPLE_KEYS, err)
        for kind in _options(g.get("kind")):
            if kind not in kinds:
                err.append(f"{w}: people kind {kind!r} does not exist")
            else:
                for p in _options(g.get("preset")):
                    if p not in _people.list_presets(kind):
                        err.append(f"{w}: preset {kind}/{p} does not exist")
    for i, g in enumerate(r.get("events", [])):
        w = f"events[{i}]"
        _check_common(w, g, EVENT_KEYS, err)
        for n in _options(g.get("recipe")):
            if n not in _events.names():
                err.append(f"{w}: event recipe {n!r} does not exist")
        if ("t_frac" in g) == ("t_s" in g):
            err.append(f"{w}: give exactly one of t_frac / t_s")
        if "t_frac" in g and not (_is_pair(g["t_frac"]) and 0 <= _lo(g["t_frac"]) <= _hi(g["t_frac"]) <= 1):
            err.append(f"{w}: t_frac must be [lo, hi] within 0..1")
        if "t_s" in g and not _is_pair(g["t_s"]):
            err.append(f"{w}: t_s must be a [lo, hi] pair")
    for key, d in (("pair_atmosphere", ATMOSPHERES_DIR), ("pair_look", LOOKS_DIR)):
        for o in _options(r.get(key)):
            if o is not None and not (d / f"{o}.json").is_file():
                err.append(f"{key}: {o!r} does not exist in {d.relative_to(ROOT)}")
    if not isinstance(r.get("layers", {}), dict) or set(r.get("layers", {})) - LAYER_KEYS:
        err.append(f"layers: only {sorted(LAYER_KEYS)} blocks are supported")
    if not (r.get("details") or r.get("people") or r.get("events")):
        err.append("recipe has no details, people or events")
    return [f"{name}: {e}" for e in err]


# ------------------------------------------------------------------------------------------------ expansion
def _scaled(n: float, density: float) -> int:
    return int(round(n * density))


def _count(g: dict, rng, density: float) -> int:
    return _scaled(_int_between(g["count"], rng), density)           # drawn before density: monotone in density


def _keep(g: dict, rng, density: float) -> bool:
    draw = float(rng.random())                                      # always drawn: the stream does not depend on density
    return draw < float(g.get("chance", 1.0)) and density >= float(g.get("min_density", 0.0))


def _plain(g: dict, rng, skip: set) -> dict:
    return {k: resolve_ranges(copy.deepcopy(v), rng) for k, v in g.items() if k not in skip}


def expand_recipe(name: str, seed: int, density: float = 1.0, depth_m: tuple | list | None = None,
                  duration_s: float | None = None) -> dict:
    """Concrete content for one plane recipe. ``depth_m`` overrides the plane's default band (metres from the
    camera); ``duration_s`` turns event ``t_frac`` into ``t_s``. Deterministic in (name, seed, density)."""
    if not 0.0 <= float(density) <= 1.0:
        raise ValueError("density must be in 0..1")
    r = load_recipe(name)
    bad = validate_recipe(name)
    if bad:
        raise ValueError("; ".join(bad))
    plane = r["_plane"]
    band = [float(v) for v in (depth_m or PLANE_DEPTHS[plane])]
    density = float(density)
    seed = int(seed)

    groups = []
    for i, g in enumerate(r.get("details", [])):
        rng = seeded_rng(seed, name, "details", i)
        keep = _keep(g, rng, density)
        n = _count(g, rng, density)
        out = _plain(g, rng, {"count", "chance", "min_density", "depth_m"})
        out["seed"] = int(rng.integers(0, 2**31 - 1))
        if not keep or n <= 0:
            continue
        out["count"] = n
        out["depth_m"] = _sub_band(g, rng, band)
        out["plane"] = PLANES[plane]
        groups.append(out)

    people = []
    for i, g in enumerate(r.get("people", [])):
        rng = seeded_rng(seed, name, "people", i)
        keep = _keep(g, rng, density)
        patches = _scaled(_int_between(g["patches"], rng), density) if "patches" in g else 1
        count = _int_between(g["count"], rng) if "count" in g else None
        out = _plain(g, rng, {"patches", "count", "chance", "min_density", "depth_m"})
        if not keep or patches <= 0:
            continue
        out.update(patches=patches, depth_m=_sub_band(g, rng, band), seed=int(rng.integers(0, 2**31 - 1)))
        if count is not None:
            out["count"] = max(1, _scaled(count, density))
        people.append(out)

    events = []
    for i, g in enumerate(r.get("events", [])):
        rng = seeded_rng(seed, name, "events", i)
        keep = _keep(g, rng, density)
        out = _plain(g, rng, {"chance", "min_density", "t_frac", "t_s"})
        if "t_frac" in g:
            lo, hi = _resolved_pair(g["t_frac"], rng)
            out["t_frac"] = round(float(rng.uniform(lo, hi)), 4)
            if duration_s is not None:
                out["t_s"] = round(out["t_frac"] * float(duration_s), 3)
        else:
            lo, hi = _resolved_pair(g["t_s"], rng)
            out["t_s"] = round(float(rng.uniform(lo, hi)), 3)
        out["seed"] = int(rng.integers(0, 2**31 - 1))
        if keep:
            events.append(out)

    rng = seeded_rng(seed, name, "pairing")
    layers = resolve_ranges(copy.deepcopy(r.get("layers", {})), seeded_rng(seed, name, "layers"))
    for blk in layers.values():                                 # layer counts follow the density knob too
        if isinstance(blk, dict) and isinstance(blk.get("count"), int):
            blk["count"] = max(1, _scaled(blk["count"], density))
    return {"name": name, "plane": plane, "plane_name": PLANES[plane], "depth_m": band, "seed": seed,
            "density": density, "details": {"groups": groups}, "people": people, "events": events,
            "pair_atmosphere": resolve_ranges(r.get("pair_atmosphere"), rng),
            "pair_look": resolve_ranges(r.get("pair_look"), rng), "layers": layers,
            "pending": list(PENDING) if (people or events or r.get("pair_atmosphere")) else []}


def _int_between(pair, rng) -> int:
    lo, hi = _resolved_pair(pair, rng)
    return int(rng.integers(int(round(lo)), int(round(hi)) + 1))


def _resolved_pair(p, rng) -> list[float]:
    return [float(resolve_ranges(v, rng)) for v in p]


def _sub_band(g: dict, rng, band: list[float]) -> list[float]:
    """The group's own depth_m (a fraction-free absolute sub-band) clipped into the plane band, else the band."""
    if "depth_m" not in g:
        return band
    lo, hi = _resolved_pair(g["depth_m"], rng)
    lo, hi = max(lo, band[0]), min(hi, band[1])
    return [round(lo, 2), round(max(hi, lo + 1.0), 2)]


def merge_into_scene(scene: dict, expanded: dict) -> dict:
    """Copy of ``scene`` with the expanded detail groups and layer blocks added (scene keys win). Pure helper for
    tests and tools; the engine does the real merge (A11)."""
    out = copy.deepcopy(scene)
    out.setdefault("details", {}).setdefault("groups", []).extend(copy.deepcopy(expanded["details"]["groups"]))
    for k, v in expanded["layers"].items():
        out.setdefault(k, copy.deepcopy(v))
    return out


__all__ = ["PLANES", "PLANE_DEPTHS", "expand_recipe", "list_recipes", "load_recipe", "merge_into_scene",
           "recipe_names", "validate_recipe"]
