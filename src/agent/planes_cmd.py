"""B-side expansion of ``scene.json::planes`` into concrete content (logic of ``cli planes``).

The engine's ``expand_planes`` does not resolve ``{"range"}`` / ``{"choice"}`` leaves of the recipes and ignores
people, events and the look pairing. This module expands every recipe with ``src.planes_lib.expand_recipe`` using the
same seed rule as the engine (``plane.seed or its index in sorted(planes)`` + 7919 * scene seed), so that if the
engine one day produces the same groups, ``engine_expands`` notices and the command stops writing.

Pure functions over plain dicts; only ``engine_expands`` calls the engine (on a copy). No place names.
"""
from __future__ import annotations

import copy
import json

TAG = "_from_plane"            # on detail groups written by this module (the engine's instancer ignores unknown keys)
RECIPE_TAG = "_recipe"
EVENT_PREFIX = "plane_"        # timeline ids written by this module: plane_<plane>_<n>_...


def planes_block(raw: dict) -> dict:
    """The planes block (``planes``, or ``planes_src`` when parked) normalised to {plane: {recipe, ...}}."""
    block = raw.get("planes") or raw.get("planes_src") or {}
    out = {}
    for name, v in block.items():
        out[name] = {"recipe": v} if isinstance(v, str) else dict(v or {})
    return out


def _base_cfg(raw: dict) -> dict:
    """Output, seed and extends of the scene as the engine sees them (resolved without the planes block)."""
    from src.scene.resolve import resolve
    r = {k: copy.deepcopy(v) for k, v in raw.items() if k not in ("planes", "planes_src")}
    try:
        return resolve(r)
    except (ValueError, KeyError, TypeError):
        return r


def _duration(cfg: dict) -> float:
    o = cfg.get("output", {})
    return float(o.get("frames", 450)) / float(o.get("fps", 30))


def expand(raw: dict) -> dict:
    """Expand every recipe of the planes block. Raises ValueError with a clear message on an unknown plane or recipe.

    Returns {"groups", "by_plane", "events", "atmosphere", "look", "pending", "skipped", "duration_s"}."""
    from src import planes_lib
    block = planes_block(raw)
    cfg = _base_cfg(raw)
    duration, scene_seed = _duration(cfg), int(cfg.get("seed", 0))
    depths = {planes_lib.PLANES[s]: planes_lib.PLANE_DEPTHS[s] for s in planes_lib.PLANES}
    res = {"groups": [], "by_plane": {}, "events": [], "atmosphere": None, "look": None, "pending": [], "skipped": [],
           "duration_s": duration}
    atmos_explicit = None
    for k, (name, plane) in enumerate(sorted(block.items())):
        rec = plane.get("recipe")
        if name == "atmosphere":
            atmos_explicit = rec or None
            continue
        depth = plane.get("depth_m", depths.get(name))
        if depth is None:
            raise ValueError(f"planes.{name}: unknown plane; give depth_m or use one of {sorted(depths)}")
        if not rec:
            res["skipped"].append(f"{name}: no recipe")
            continue
        if rec.startswith("_"):
            res["skipped"].append(f"{name}: {rec} is an engine fixture; left to the engine")
            continue
        if rec not in planes_lib.recipe_names():
            raise ValueError(f"planes.{name}: unknown recipe {rec!r}; known: {', '.join(planes_lib.recipe_names())}")
        seed = int(plane.get("seed", k)) + 7919 * scene_seed
        dens = min(1.0, max(0.0, float(plane.get("density", 1.0))))
        r = planes_lib.expand_recipe(rec, seed=seed, density=dens, depth_m=list(depth), duration_s=duration)
        groups = []
        for g in r["details"]["groups"]:
            g = dict(g, plane=name)
            groups.append(g)
        res["groups"] += [dict(g, **{TAG: name, RECIPE_TAG: rec}) for g in groups]
        res["by_plane"][name] = {"recipe": rec, "groups": len(groups), "instances": sum(g["count"] for g in groups),
                                 "people": len(r["people"]), "events": len(r["events"]), "seed": seed, "density": dens}
        for i, e in enumerate(r["events"]):
            res["events"].append({"plane": name, "index": i, "recipe": e["recipe"], "t_s": e.get("t_s"),
                                  "seed": e["seed"]})
        if r["people"]:
            res["pending"].append(f"people on {name} ({len(r['people'])} patches): waits for A15 (billboard people) "
                                  "and A11 region solving")
        if r["pair_atmosphere"] and res["atmosphere"] is None:
            res["atmosphere"] = r["pair_atmosphere"]
        if r["pair_look"] and res["look"] is None:
            res["look"] = r["pair_look"]
    if atmos_explicit:
        res["atmosphere"] = atmos_explicit
    if res["events"]:
        res["pending"].append(f"events ({len(res['events'])}): timeline types wait for A14; with --apply-events they are "
                              "written as the closest engine types")
    return res


def atmosphere_now(name: str) -> dict:
    """The patch of an atmosphere preset the engine reads today (its ``now`` block)."""
    from src import planes_lib
    p = planes_lib.ATMOSPHERES_DIR / f"{name}.json"
    if not p.is_file():
        raise ValueError(f"unknown atmosphere preset {name!r}")
    d = json.loads(p.read_text(encoding="utf-8"))
    return copy.deepcopy(d.get("now", {k: v for k, v in d.items() if k not in ("stack", "now") and not k.startswith("_")}))


def expand_events(raw: dict, exp: dict) -> list[dict]:
    """Concrete timeline events (engine types, private keys stripped) for the events of ``exp``."""
    from src import events_lib
    taken = {e.get("id") for e in raw.get("timeline", []) if not str(e.get("id", "")).startswith(EVENT_PREFIX)}
    out = []
    for e in exp["events"]:
        t = max(0.0, float(e["t_s"] if e["t_s"] is not None else 0.0))
        evs = events_lib.expand(e["recipe"], e["seed"], min(t, exp["duration_s"]),
                                {"id_prefix": f"{EVENT_PREFIX}{e['plane']}_{e['index']}_{e['recipe']}",
                                 "taken_ids": sorted(taken | {x["id"] for x in out}), "loop_s": max(exp["duration_s"], 15.0)})
        out += events_lib.strip_private(evs)
    return out


def build_patch(raw: dict, exp: dict, *, apply_atmosphere: bool = True, apply_look: bool = False,
                apply_events: bool = False, park: bool = False) -> dict:
    """Merge patch that writes ``exp`` into the scene. Hand-written groups (no ``_from_plane`` tag) are kept and our
    groups replace the previously tagged ones, so re-running gives the same patch."""
    patch: dict = {}
    kept = [g for g in raw.get("details", {}).get("groups", []) if TAG not in g]
    patch["details"] = {"groups": kept + copy.deepcopy(exp["groups"])}
    if apply_atmosphere and exp["atmosphere"]:
        patch.update(atmosphere_now(exp["atmosphere"]))
    if apply_look and exp["look"]:
        ext = list(raw.get("extends", []))
        ref = f"looks/{exp['look']}"
        if ref not in ext:
            patch["extends"] = ext + [ref]
    if apply_events and exp["events"]:
        keep = [e for e in raw.get("timeline", []) if not str(e.get("id", "")).startswith(EVENT_PREFIX)]
        patch["timeline"] = keep + expand_events(raw, exp)
    bare = {n: {"recipe": v} for n, v in raw.get("planes", {}).items() if isinstance(v, str)}
    if bare and not park:                       # the engine's expand_planes only reads dict entries
        patch["planes"] = bare
    if park and "planes" in raw:
        patch["planes_src"] = copy.deepcopy(raw["planes"])
        patch["planes"] = None
    return patch


def engine_expands(raw: dict, exp: dict) -> bool:
    """True when the engine's ``expand_planes`` already produces exactly our groups (it resolves ranges itself), so
    writing them would duplicate. Called on a copy; an engine error counts as "it does not"."""
    from src.scene import resolve as engine
    if not planes_block(raw) or not exp["groups"]:
        return False
    cfg = _base_cfg(raw)
    hand = [g for g in raw.get("details", {}).get("groups", []) if TAG not in g]
    cfg.setdefault("details", {})["groups"] = copy.deepcopy(hand)
    cfg["planes"] = planes_block(raw)
    try:
        out = engine.expand_planes(cfg)[0]
    except Exception:
        return False
    theirs = out.get("details", {}).get("groups", [])[len(hand):]
    ours = [{k: v for k, v in g.items() if not k.startswith("_")} for g in exp["groups"]]
    return json.dumps(theirs, sort_keys=True) == json.dumps(ours, sort_keys=True)


def summary_lines(exp: dict) -> list[str]:
    lines = []
    for name, s in exp["by_plane"].items():
        lines.append(f"  {name:19s} {s['recipe']}: {s['groups']} groups, {s['instances']} instances "
                     f"(density {s['density']}, seed {s['seed']}); {s['people']} people patches, {s['events']} events")
    lines += [f"  skipped {s}" for s in exp["skipped"]]
    lines.append(f"  atmosphere pairing: {exp['atmosphere'] or 'none'}; look pairing: {exp['look'] or 'none'}")
    lines += [f"  pending: {p}" for p in exp["pending"]]
    return lines


def write(slug: str, patch: dict) -> dict:
    """``apply_patch``, or ``apply_raw`` when the scene as it is today does not resolve (bare recipe names in
    ``planes`` crash the engine's ``expand_planes``; the patch itself turns them into dicts)."""
    from src.agent import patch as P
    from src.core.scene import paths
    try:
        return P.apply_patch(slug, patch, cmd="planes")
    except AttributeError:
        p = paths(slug)
        raw = json.loads(p.scene_json.read_text())
        res = P.apply_raw(raw, patch, p.root, P.STAGE_ORDER, cmd="planes")
        return {**res, "stages": list(P.STAGE_ORDER)}
