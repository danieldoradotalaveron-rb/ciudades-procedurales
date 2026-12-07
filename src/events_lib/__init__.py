"""Event library: recipes as data (presets/events/*.json) and pure functions. No GL, no engine imports.

    expand(name, seed, t_s, ctx) -> list[dict]     concrete timeline events (types the engine validates today)
    kicks(name, seed, t_s, ctx)  -> list[dict]     camera.drama.kicks entries for the recipe (empty if none)
    envelope(name, t, seed=None) -> float          light/intensity curve in [0, 1], t relative to the event
    camera_kick(name, t, seed=None) -> (pos, ang)  camera kick, t relative to the event
    strip_private(events)                          drop `_pending` / `_place` before merging into a scene

Events whose full effect needs an engine type that does not exist yet (A14) expand to the closest existing type and
carry a `_pending` list; `_place` carries the placement request (src/core/placement.py) for the main event. Both
are private keys the scene schema rejects, so strip them (strip_private) before writing into scene.json.
"""
from __future__ import annotations

import copy
import json
import zlib
from pathlib import Path

import numpy as np

from .curves import envelope_value, kick_value

PRESETS = Path(__file__).resolve().parents[2] / "presets" / "events"
ENGINE_TYPES = ("flash", "flare", "blackout_wave", "landmark_lights_fail", "explosion")
_REQUIRED = ("_description", "_notes", "type", "params", "envelope", "camera_kick", "sound", "footprint", "place",
             "events", "pending")
_cache: dict = {}


def names() -> list[str]:
    return sorted(p.stem for p in PRESETS.glob("*.json"))


def load(name: str) -> dict:
    if not isinstance(name, str) or name not in names():
        raise ValueError(f"unknown event recipe {name!r}; known: {names()}")
    if name not in _cache:
        r = json.loads((PRESETS / f"{name}.json").read_text())
        for k in _REQUIRED:
            if k not in r:
                raise ValueError(f"event recipe {name!r}: missing key {k!r}")
        if r["type"] not in ENGINE_TYPES:
            raise ValueError(f"event recipe {name!r}: type {r['type']!r} is not an engine type")
        if not r["events"]:
            raise ValueError(f"event recipe {name!r}: no events")
        _cache[name] = r
    return copy.deepcopy(_cache[name])


def _recipe(r) -> dict:
    return load(r) if isinstance(r, str) else r


def _is_range(v) -> bool:
    return (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool)
                                                         for x in v))


def _num(rng, v):
    """A fixed number, or a uniform draw from [lo, hi] (`rng` None -> midpoint)."""
    if _is_range(v):
        lo, hi = float(v[0]), float(v[1])
        if hi < lo:
            raise ValueError(f"bad range {v}")
        return 0.5 * (lo + hi) if rng is None else float(rng.uniform(lo, hi))
    return v


def _rng(name: str, seed: int):
    if isinstance(seed, bool) or not isinstance(seed, (int, np.integer)):
        raise ValueError(f"seed must be an int, got {seed!r}")
    return np.random.default_rng([int(seed) & 0xFFFFFFFF, zlib.crc32(name.encode())])


def sample(recipe, seed: int | None = None) -> dict:
    """The recipe's shared numbers (params, envelope, camera kick), drawn with `seed` (None: range midpoints)."""
    r = _recipe(recipe)
    rng = None if seed is None else _rng(str(r.get("_name", "")), seed)
    out = {}
    for block in ("params", "envelope", "camera_kick"):
        for k, v in (r[block] or {}).items():
            if k == "shape":
                out[k] = v
            elif block == "camera_kick":
                out["kick_" + k] = _num(rng, v)
            else:
                out[k] = _num(rng, v)
    return out


def _with_name(name):
    r = load(name)
    r["_name"] = name
    return r


def envelope(recipe, t: float, seed: int | None = None) -> float:
    r = _with_name(recipe) if isinstance(recipe, str) else recipe
    return envelope_value(sample(r, seed), float(t))


def camera_kick(recipe, t: float, seed: int | None = None) -> tuple[float, float]:
    r = _with_name(recipe) if isinstance(recipe, str) else recipe
    if not r["camera_kick"]:
        return 0.0, 0.0
    p = sample(r, seed)
    return kick_value({k[5:]: v for k, v in p.items() if k.startswith("kick_")}, float(t))


def _check_args(seed, t_s, ctx):
    ctx = {} if ctx is None else ctx
    if not isinstance(ctx, dict):
        raise ValueError("ctx must be a dict")
    loop = float(ctx.get("loop_s", 15.0))
    if isinstance(t_s, bool) or not isinstance(t_s, (int, float)) or not 0.0 <= float(t_s) <= loop:
        raise ValueError(f"t_s must be a number in [0, {loop}], got {t_s!r}")
    xy = ctx.get("xy")
    if xy is not None and not (isinstance(xy, (list, tuple)) and len(xy) == 2
                               and all(isinstance(x, (int, float)) for x in xy)):
        raise ValueError(f"ctx.xy must be [x, y], got {xy!r}")
    return ctx, loop


def _r3(x):
    return round(float(x), 3)


def _resolve(v, rng, shared, t0, xy, is_at=False):
    if isinstance(v, str) and v.startswith("$"):
        if v[1:] not in shared:
            raise ValueError(f"unknown parameter {v!r}")
        return _r3(shared[v[1:]])
    if _is_range(v):
        return _r3(_num(rng, v))
    if isinstance(v, dict):
        if set(v) == {"after_s"}:
            return _r3(t0 + float(_resolve(v["after_s"], rng, shared, t0, xy)))
        if set(v) == {"near_xy"}:
            lo, hi = v["near_xy"]
            rad = float(rng.uniform(lo, hi)); ang = float(rng.uniform(0.0, 2 * np.pi))
            return {"xy": [_r3(xy[0] + rad * np.cos(ang)), _r3(xy[1] + rad * np.sin(ang))]}
        if set(v) == {"rel"}:
            d = [float(rng.uniform(a, b)) for a, b in v["rel"]]
            return [_r3(xy[0] + d[0]), _r3(xy[1] + d[1]), _r3(d[2])]
        return {k: _resolve(x, rng, shared, t0, xy) for k, x in v.items()}
    return v


def expand(recipe_name: str, seed: int, t_s: float, ctx: dict | None = None) -> list[dict]:
    """Concrete timeline events for `recipe_name` starting at `t_s`. ctx: xy [x, y] anchor (default [0, 0]),
    id_prefix (default: the recipe name), taken_ids (ids to avoid), loop_s (default 15)."""
    r = _with_name(recipe_name)
    ctx, loop = _check_args(seed, t_s, ctx)
    xy = [float(ctx["xy"][0]), float(ctx["xy"][1])] if ctx.get("xy") is not None else [0.0, 0.0]
    rng = _rng(recipe_name, seed)
    shared = sample(r, seed)
    shared = {k: v for k, v in shared.items() if k != "shape"}
    prefix = str(ctx.get("id_prefix") or recipe_name)
    taken = set(ctx.get("taken_ids") or [])
    out: list[dict] = []

    def new_id(base):
        i, cand = 1, base
        while cand in taken:
            i += 1
            cand = f"{base}_{i}"
        taken.add(cand)
        return cand

    for st in r["events"]:
        n = int(round(_num(rng, st["count"]))) if "count" in st else 1
        t_stage = float(t_s) + float(_num(rng, st.get("offset_s", 0.0)))
        for i in range(n):
            if i:
                t_stage += float(_num(rng, st["gap_s"]))
            ev = {"id": new_id(f"{prefix}_{st['name']}" + (f"{i}" if n > 1 else "")), "type": st["type"],
                  "t_s": _r3(min(t_stage, loop))}
            for k, v in st["fields"].items():
                ev[k] = _resolve(v, rng, shared, ev["t_s"], xy)
            ev["comment"] = f"{recipe_name}: {r['_description']}"
            out.append(ev)
    main = out[0]
    place = copy.deepcopy(r["place"])
    place["at_s"] = [main["t_s"]]
    main["_place"] = place
    pending = list(r["pending"])
    if ctx.get("xy") is None and "at" in main:
        pending.append("position: ctx.xy missing, solve _place with src.core.placement.solve")
    if pending:
        out[0]["_pending"] = pending
    return out


def kicks(recipe_name: str, seed: int, t_s: float, ctx: dict | None = None) -> list[dict]:
    """camera.drama.kicks entries (the engine accepts them today) for the recipe's camera kick."""
    r = _with_name(recipe_name)
    ctx, _ = _check_args(seed, t_s, ctx)
    if not r["camera_kick"]:
        return []
    p = sample(r, seed)
    return [{"name": recipe_name, "t_s": _r3(t_s), "pos_m": _r3(p["kick_pos_m"]), "ang_deg": _r3(p["kick_ang_deg"]),
             "decay_s": _r3(p["kick_decay_s"]), "hz": _r3(p["kick_hz"])}]


def strip_private(events: list[dict]) -> list[dict]:
    """Copies of `events` without the `_`-prefixed metadata keys, ready for scene.json."""
    return [{k: copy.deepcopy(v) for k, v in e.items() if not k.startswith("_")} for e in events]
