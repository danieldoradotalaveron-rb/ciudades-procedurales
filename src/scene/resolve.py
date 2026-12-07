"""scene.json -> resolved scene: the only form the renderer, the layers and the audio read.

Resolution replaces references with numbers, so a resolved scene is plain data and a render is reproducible from it
alone (`python -m src.scene resolve` writes it to scenes/<slug>/resolved.json):

    {"event": "blast_1"}                   -> that event's t_s
    {"event": "blast_1", "plus_s": 0.5}    -> t_s + 0.5
    "at": {"xy": [x, y]}                   -> "x": x, "y": y   (on the dict that holds "at")
    "at": {"lat": .., "lon": ..}           -> local x, y through the scene projection
    "at": {"event": "blast_1"}             -> the event's own position
    "at": {"place": {...}}                 -> the placement solver's best point (src/core/placement.py)
    {"place": {...}}  (any other value)    -> [x, y] from the solver

Timeline events may reference other events (not chains of references).

Before references resolve, `extends` is applied (USD-style layering, weakest first):

    "extends": ["looks/collapse-noir-pixel", "regions/barcelona", "deliver/ig_story_reel"]

    looks/<name>     presets/looks/<name>.json, merged into the top level (grading, pixel_art, ...)
    regions/<name>   presets/regions/<name>.json -> cfg["region"]
    deliver/<name>   presets/deliver/<name>.json -> cfg["deliver"]

Then `planes` expands (depth composition, see expand_planes): each plane's recipe becomes details groups in its depth
band plus the layer / atmosphere blocks it switches on; anything the scene writes itself wins.

Presets apply in order, then scene.json itself wins. Dicts merge recursively, lists and scalars replace; keys
starting with "_" (sources, notes) are not carried into the scene.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

PRESETS = Path(__file__).resolve().parents[2] / "presets"
_EXTEND_KINDS = {"looks": None, "regions": "region", "deliver": "deliver"}

_POS_KEYS = ("xy", "lat", "event", "place")


def _is_time_ref(v):
    return isinstance(v, dict) and "event" in v and set(v) <= {"event", "plus_s"}


def _is_pos_ref(v):
    return isinstance(v, dict) and any(k in v for k in _POS_KEYS)


class Resolver:
    def __init__(self, cfg, solve_places=False):
        self.cfg = cfg
        self.solve_places = solve_places
        self.events = {e["id"]: e for e in cfg.get("timeline", []) if "id" in e}
        self._proj = None

    def _event(self, eid, where):
        if eid not in self.events:
            raise ValueError(f"{where}: unknown timeline event {eid!r}")
        return self.events[eid]

    def time(self, ref, where):
        e = self._event(ref["event"], where)
        t = e["t_s"]
        if _is_time_ref(t):
            raise ValueError(f"{where}: event {ref['event']!r} has a referenced time (no chains)")
        return t + ref["plus_s"] if "plus_s" in ref else t

    def position(self, at, where):
        if "xy" in at:
            return at["xy"][0], at["xy"][1]                    # numbers kept as written (int stays int)
        if "lat" in at:
            if self._proj is None:
                from src.core.geo import LocalProjection
                o = self.cfg["place"]["origin"]
                self._proj = LocalProjection(o["lat"], o["lon"])
            x, y = self._proj.to_local(at["lat"], at["lon"])
            return x, y
        if "place" in at:
            from src.core.placement import solve
            (x, y), _ = solve(self.cfg, at["place"])
            return x, y
        e = self._event(at["event"], where)
        if "at" not in e or "event" in e["at"]:
            raise ValueError(f"{where}: event {at['event']!r} has no direct position")
        return self.position(e["at"], f"timeline.{e['id']}")

    def needs_place(self, at):
        """True if the position `at` is (or points at an event whose position is) a placement request."""
        if "place" in at:
            return True
        e = self.events.get(at.get("event")) if "event" in at else None
        return bool(e and isinstance(e.get("at"), dict) and "place" in e["at"])

    def walk(self, v, where, keep_at=False):
        if isinstance(v, list):
            return [self.walk(x, f"{where}[{i}]") for i, x in enumerate(v)]
        if not isinstance(v, dict):
            return v
        if _is_time_ref(v):
            return self.time(v, where)
        if set(v) == {"place"}:
            return list(self.position(v, where)) if self.solve_places else v
        out = {}
        for k, x in v.items():
            if k == "at" and _is_pos_ref(x) and not keep_at and (self.solve_places or not self.needs_place(x)):
                out["x"], out["y"] = self.position(x, f"{where}.at")
            elif k == "at" and _is_pos_ref(x) and not keep_at:
                out[k] = x                                 # a placement request: solved in the second pass
            else:
                out[k] = self.walk(x, f"{where}.{k}")
        return out


def merge(base, over):
    """Recursive dict merge: `over` wins; lists and scalars replace."""
    if not (isinstance(base, dict) and isinstance(over, dict)):
        return copy.deepcopy(over)
    out = {k: copy.deepcopy(v) for k, v in base.items()}
    for k, v in over.items():
        out[k] = merge(out[k], v) if k in out else copy.deepcopy(v)
    return out


def _strip_private(d):
    if isinstance(d, dict):
        return {k: _strip_private(v) for k, v in d.items() if not k.startswith("_")}
    if isinstance(d, list):
        return [_strip_private(x) for x in d]
    return d


def apply_extends(cfg: dict, base: dict | None = None) -> dict:
    """Layer extends presets over `base` (defaults from the planes), then the scene itself on top."""
    ext = cfg.get("extends") or []
    base = copy.deepcopy(base) if base else {}
    if not ext:
        return merge(base, cfg) if base else cfg
    for ref in ext:
        kind, _, name = ref.partition("/")
        if kind not in _EXTEND_KINDS or not name:
            raise ValueError(f"extends: {ref!r} must be one of {sorted(_EXTEND_KINDS)}/<name>")
        if not (PRESETS / kind / f"{name}.json").exists():
            raise ValueError(f"extends: {ref!r}: {PRESETS / kind / f'{name}.json'} not found")
        preset = _load_preset(kind, name)
        slot = _EXTEND_KINDS[kind]
        base = merge(base, preset if slot is None else {slot: preset})
    return merge(base, {k: v for k, v in cfg.items() if k != "extends"}) | {"extends": list(ext)}


PLANE_DEPTHS = {"extreme_foreground": (2.0, 40.0), "foreground": (40.0, 250.0), "midground": (250.0, 900.0),
                "background": (900.0, 3000.0), "far": (3000.0, 14000.0)}


def expand_planes(cfg: dict):
    """scene.json::planes -> (cfg with details groups added, base blocks to layer *under* extends and the scene).

        "planes": {"foreground": {"recipe": "fg_street_after", "density": 0.8, "seed": 3, "depth_m": [40, 250]},
                   "atmosphere": {"recipe": "dust_dawn"}}

    Plane recipes (presets/planes/) expand through src.planes_lib.expand_recipe (ranges, choices, chances, density):
    their details groups go to the instancer in the plane's depth band; their layer blocks, the `now` patch of their
    paired atmosphere and their paired look become defaults - extends and the scene's own blocks win over them. An
    explicit atmosphere plane wins over the recipes' pairing. People and events of the recipes are kept for the
    engine stages that render them (plane_people, plane_events). Recipes starting with "_" are engine fixtures with
    the plain format {"details": [...], "layers": {...}}."""
    planes = cfg.get("planes")
    if not planes:
        return cfg, {}
    out = copy.deepcopy(cfg)
    groups = list(out.get("details", {}).get("groups", []))
    people, events, layers = [], [], {}
    atmos = look = None
    o = out.get("output", {})
    duration = float(o.get("frames", 450)) / float(o.get("fps", 30))
    for k, (name, plane) in enumerate(sorted(planes.items())):
        if name == "atmosphere":
            if plane.get("recipe"):
                atmos = ("explicit", plane["recipe"])
            continue
        depth = plane.get("depth_m", PLANE_DEPTHS.get(name))
        if depth is None:
            raise ValueError(f"planes.{name}: unknown plane; give depth_m or use one of {sorted(PLANE_DEPTHS)}")
        dens = float(plane.get("density", 1.0))
        seed = int(plane.get("seed", k)) + 7919 * int(out.get("seed", 0))
        rec = plane.get("recipe")
        if rec and not rec.startswith("_"):
            from src.planes_lib import expand_recipe
            r = expand_recipe(rec, seed=seed, density=min(1.0, max(0.0, dens)), depth_m=list(depth), duration_s=duration)
            for g in r["details"]["groups"]:
                g["plane"] = name
                groups.append(g)
            people += [dict(p, plane=name) for p in r.get("people", [])]
            events += [dict(e, plane=name) for e in r.get("events", [])]
            layers = merge(layers, r.get("layers", {}))
            if atmos is None and r.get("pair_atmosphere"):
                atmos = ("paired", r["pair_atmosphere"])
            if look is None and r.get("pair_look"):
                look = r["pair_look"]
        elif rec:                                          # engine fixture format
            import random
            fx = _load_preset("planes", rec)
            pick = random.Random(seed)
            for i, g in enumerate(fx.get("details", [])):
                g = copy.deepcopy(g)
                cnt = g.get("count", 100)
                cnt = pick.randint(int(cnt[0]), int(cnt[1])) if isinstance(cnt, list) else cnt
                g["count"] = max(0, int(round(cnt * dens)))
                g.setdefault("depth_m", list(depth))
                g.setdefault("seed", 1000 * (k + 1) + i)
                g["plane"] = name
                groups.append(g)
            layers = merge(layers, fx.get("layers", {}))
        for i, g in enumerate(plane.get("details", [])):
            groups.append(dict(copy.deepcopy(g), plane=name, depth_m=g.get("depth_m", list(depth)), seed=g.get("seed", 500 + 10 * k + i)))
    base = {}
    if look:
        base = merge(base, _load_preset("looks", look))
    if atmos:
        a = _load_preset("atmospheres", atmos[1])
        base = merge(base, a.get("now", {k_: v for k_, v in a.items() if k_ not in ("stack", "now")}))
        if a.get("stack"):                                 # A13: the layered atmosphere (src/rendering/atmosphere_stack.py)
            base = merge(base, {"atmosphere": {"stack": a["stack"]}})
    base = merge(base, layers)
    if groups:
        out.setdefault("details", {})["groups"] = groups
    if people:
        out["plane_people"] = people
    if events:
        out["plane_events"] = events
    return out, base


def _load_preset(kind, name, _seen=()):
    """A preset with its own `extends` applied: `"extends": ["<name>" | "<kind>/<name>", ...]` layers those presets of
    the same family under it (weakest first), recursively, so a look can be "grey-dawn with a warmer grade" without
    copying every block."""
    p = PRESETS / kind / f"{name}.json"
    if not p.exists():
        raise ValueError(f"preset {kind}/{name} not found")
    if (kind, name) in _seen:
        raise ValueError(f"preset {kind}/{name}: extends cycle {' -> '.join(f'{k}/{n}' for k, n in _seen)}")
    data = _strip_private(json.loads(p.read_text()))
    out = {}
    for ref in data.pop("extends", None) or []:
        k, _, n = ref.rpartition("/")
        if k and k != kind:
            raise ValueError(f"preset {kind}/{name}: extends {ref!r} must be a {kind} preset")
        out = merge(out, _load_preset(kind, n, _seen + ((kind, name),)))
    return merge(out, data) if out else data


def resolve(cfg: dict, places: bool = True) -> dict:
    """A resolved deep copy of `cfg` (unchanged if it has no references or extends). places=False leaves placement
    requests unsolved (fetch_osm resolves the scene before the OSM data the solver needs exists)."""
    cfg, plane_base = expand_planes(copy.deepcopy(cfg))
    cfg = apply_extends(cfg, plane_base)
    for f in (cfg.get("fires") or {}).get("large", []):
        req = f.get("at", {}).get("place") if isinstance(f.get("at"), dict) else None
        if isinstance(req, dict) and "clear_focus" not in req and "radius" in f:
            # a large fire's plume must not cover the hero (src/core/placement.py, clear_focus)
            req["clear_focus"] = {"radius_m": float(f["radius"]), "plume": f.get("plume", "plain")}
        elif isinstance(req, dict) and req.get("clear_focus") is False:
            req.pop("clear_focus")
    out = _pass(Resolver(cfg), cfg)
    if places and _has_place(out):
        # second pass: placement requests are solved against the scene with every other reference resolved
        out = _pass(Resolver(out, solve_places=True), out)
    return out


def _pass(r, cfg):
    out = {}
    if r.solve_places:
        # large fires placed by a request are solved first, one after another, so the requests that read the fires
        # (dark, far_from: fires, the plumes of clear_focus) see them where they will be
        for i, f in enumerate((cfg.get("fires") or {}).get("large", [])):
            if isinstance(f.get("at"), dict) and "place" in f["at"]:
                cfg["fires"]["large"][i] = r.walk(f, f"fires.large.{i}")
        # events placed by a request get their solved position first, so everything that points at them agrees
        for e in cfg.get("timeline", []):
            if isinstance(e.get("at"), dict) and "place" in e["at"]:
                x, y = r.position(e["at"], f"timeline.{e.get('id')}.at")
                e["at"] = {"xy": [x, y]}
    for k, v in cfg.items():
        if k == "timeline":
            # events keep their own "at" (other blocks resolve against it); their time references resolve
            out[k] = [{kk: (r.walk(vv, f"timeline.{e.get('id')}.{kk}") if kk != "at" else vv) for kk, vv in e.items()}
                      for e in v]
        else:
            out[k] = r.walk(v, k)
    return out


def _has_place(v):
    if isinstance(v, dict):
        return "place" in v and isinstance(v["place"], dict) or any(_has_place(x) for x in v.values())
    if isinstance(v, list):
        return any(_has_place(x) for x in v)
    return False
