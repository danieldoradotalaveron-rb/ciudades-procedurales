"""Silhouette vocabulary -> library: family, hero, event and beat of a generated sequence become the arguments of
`cli new`, a `city_style`, a landmark, planes, timeline recipes, layers and a camera rig.

The tables are data (`presets/silbench/mapping.json`); this module loads them, derives the camera beats from the
generator's own phases, validates every reference against the repository, and lists what has no counterpart as gaps
of the library (each names who closes it: G kits, E effects, B presets and regions).
"""
from __future__ import annotations

import copy
import functools
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from src.silgen.families import EVENTS_NEW, EVENTS_V1, FAMILIES

ROOT = Path(__file__).resolve().parents[2]
MAPPING = ROOT / "presets" / "silbench" / "mapping.json"
LOOP_S = 15.0


@dataclass(frozen=True)
class Gap:
    kind: str                 # family | hero | event
    name: str
    ask: str                  # G | E | B | A
    text: str


@dataclass
class Plan:
    family: str
    hero: str
    event: str
    region: str
    region_fit: str
    city_style: dict
    landmark: dict | None
    planes: list[str]
    timeline: list[str]
    layers: list[str]
    atmosphere: str | None
    look: str | None
    people: str | None
    key_times_s: list[float]
    on_theme: bool
    gaps: list[Gap] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)

    @property
    def reachable(self) -> bool:
        """False when the hero or the event has no counterpart at all (the bench reports it as such)."""
        return not any(g.kind in ("hero", "event") for g in self.gaps)


@functools.lru_cache(maxsize=1)
def load_mapping() -> dict:
    return json.loads(MAPPING.read_text(encoding="utf-8"))


def city_style(family: str) -> dict:
    """`scene.json::city_style` overrides of a family: heights, roof and damage profiles."""
    m = load_mapping()
    p = m["profiles"]
    f = m["families"][family]["city_style"]
    out = {"heights": copy.deepcopy(p["heights"][f["heights"]]), "roof": copy.deepcopy(p["roof"][f["roof"]])}
    if p["damage"][f["damage"]]:
        out["damage"] = copy.deepcopy(p["damage"][f["damage"]])
    return out


def plan_for(seq) -> Plan:
    """Plan of a Sequence (src.silbench.pack) or of any object/dict with family, hero and event."""
    get = (lambda k: seq[k]) if isinstance(seq, dict) else (lambda k: getattr(seq, k))
    family, hero, event = get("family"), get("hero"), get("event")
    m = load_mapping()
    fam, h, ev = m["families"][family], m["heroes"][hero], m["events"][event]
    gaps, pending = [], []
    if fam["region_fit"] in ("approx", "none") and fam.get("note"):
        gaps.append(Gap("family", family, "B", fam["note"]))
    if h["fit"] in ("gap", "none"):
        gaps.append(Gap("hero", hero, h.get("ask", "-"), h["gap"]))
    elif h.get("gap"):
        gaps.append(Gap("hero", hero, h["ask"], h["gap"]))
    if h.get("pending"):
        pending.append(f"{hero}: {h['pending']}")
    if ev["fit"] in ("gap", "approx"):
        gaps.append(Gap("event", event, ev["ask"], ev["gap"]))
    return Plan(family=family, hero=hero, event=event, region=fam["region"], region_fit=fam["region_fit"],
                city_style=city_style(family), landmark=h["landmark"], planes=list(fam["planes"]),
                timeline=list(ev["timeline"]), layers=list(ev["layers"]), atmosphere=ev.get("atmosphere"),
                look=ev.get("look"), people=ev.get("people"),
                key_times_s=[b["default_t_s"] for b in sorted(m["beats"].values(), key=lambda b: b["key"])],
                on_theme=FAMILIES[family]["on_theme"], gaps=gaps, pending=pending)


def camera_beats(view: str = "elevation", flip: int = 1) -> list[dict]:
    """Per beat, how the camera moves relative to ESTABLISH, derived from the generator's phases:
    distance_scale and height_scale multiply the base distance and height; shift is the lateral displacement of the
    subject on screen as a fraction of the frame width (elevation) or of the avenue half-width (perspective)."""
    from src.silgen import persp
    from src.silgen.draw import W
    from src.silgen.frame import PHASES
    if view == "elevation":
        z0 = PHASES[0]["zoom"]
        return [{"beat": p["label"], "distance_scale": round(z0 / p["zoom"], 3), "height_scale": 1.0,
                 "shift": round(flip * p["cam_dx"] * p["zoom"] / W, 3)} for p in PHASES]
    if view == "perspective":
        d0, h0 = persp.Z_HERO - persp.PHASES[0]["cam_z"], persp.PHASES[0]["cam_h"]
        return [{"beat": p["label"], "distance_scale": round((persp.Z_HERO - p["cam_z"]) / d0, 3),
                 "height_scale": round(p["cam_h"] / h0, 3), "shift": round(flip * p["cam_x"] / persp.STREET_HALF, 3)}
                for p in persp.PHASES]
    raise ValueError(f"view must be 'elevation' or 'perspective', got {view!r}")


def spline_rig(view: str, bearing_deg: float, distance_m: float, height_m: float, key_times_s: list[float],
               hfov_deg: float = 20.0, flip: int = 1) -> dict:
    """`camera.rig` spline (closed, loop-safe) through the three key poses around a base camera."""
    beats = camera_beats(view, flip)
    keys = [{"t": round(t / LOOP_S, 4), "bearing_deg": round(bearing_deg - b["shift"] * hfov_deg, 2),
             "distance_m": round(distance_m * b["distance_scale"], 1), "height_m": round(height_m * b["height_scale"], 1)}
            for t, b in zip(key_times_s, beats)]
    return {"use": "spline", "closed": True, "keys": keys}


def new_scene_args(plan: Plan, slug: str, keys: list[str]) -> dict:
    """Keyword arguments of `cli new` (src/agent/commands) for this plan; the city itself is chosen by the bench."""
    return {"slug": slug, "keys": ",".join(keys), "times": ",".join(f"{t:g}" for t in plan.key_times_s),
            "region": plan.region, "look": plan.look}


def library_gaps(on_theme_only: bool = True) -> list[Gap]:
    """Everything of the generator's vocabulary with no counterpart (or only an approximate one) in the library."""
    seen, out = set(), []
    for fam, info in FAMILIES.items():
        if on_theme_only and not info["on_theme"]:
            continue
        for hero in info["heroes"]:
            for event in EVENTS_V1 + EVENTS_NEW:
                for g in plan_for({"family": fam, "hero": hero, "event": event}).gaps:
                    if (g.kind, g.name) not in seen:
                        seen.add((g.kind, g.name))
                        out.append(g)
    return sorted(out, key=lambda g: (g.ask, g.kind, g.name))


def validate_mapping(m: dict | None = None) -> list[str]:
    """Errors: vocabulary not covered, or a reference (region, preset, recipe, layer, rig, look...) that does not exist."""
    from src import events_lib, modules, planes_lib
    m = m or load_mapping()
    err = []
    presets = ROOT / "presets"
    heroes = {h for f in FAMILIES.values() for h in f["heroes"]}
    for name, table, want in (("families", m["families"], set(FAMILIES)), ("heroes", m["heroes"], heroes),
                              ("events", m["events"], set(EVENTS_V1 + EVENTS_NEW))):
        if want - set(table):
            err.append(f"{name}: not covered: {sorted(want - set(table))}")
    import src.layers.builtin  # noqa: F401  (registers the built-in layers)
    from src.layers import REGISTRY, discover_library
    discover_library()
    layers = set(REGISTRY)
    rigs = {e["name"] for e in modules.catalogue() if e["slot"] == "camera.rig"}
    for fam, f in m["families"].items():
        if not (presets / "regions" / f"{f['region']}.json").exists():
            err.append(f"family {fam}: region {f['region']!r} missing")
        for part, table in (("heights", m["profiles"]["heights"]), ("damage", m["profiles"]["damage"]),
                            ("roof", m["profiles"]["roof"])):
            if f["city_style"][part] not in table:
                err.append(f"family {fam}: city_style.{part} {f['city_style'][part]!r} undefined")
        for p in f["planes"]:
            if p not in planes_lib.recipe_names():
                err.append(f"family {fam}: plane recipe {p!r} missing")
        if f["region_fit"] not in ("good", "approx", "none"):
            err.append(f"family {fam}: bad region_fit {f['region_fit']!r}")
    for hero, h in m["heroes"].items():
        lm = h["landmark"]
        if lm is None:
            if h["fit"] not in ("gap", "none"):
                err.append(f"hero {hero}: no landmark but fit {h['fit']!r}")
            continue
        if lm["type"] == "kit":
            path = presets / "kits" / lm["kit"] / f"{lm['preset']}.json"
        else:
            path = presets / "landmarks" / lm["type"] / f"{lm['preset']}.json"
        if not path.exists():
            err.append(f"hero {hero}: {path.relative_to(ROOT)} missing")
        if h["fit"] != "good" and not (h.get("gap") or h.get("pending") or h.get("note")):
            err.append(f"hero {hero}: fit {h['fit']!r} without gap, pending or note")
    for ev, e in m["events"].items():
        for r in e["timeline"]:
            if r not in events_lib.names():
                err.append(f"event {ev}: timeline recipe {r!r} missing")
        for l in e["layers"]:
            if l not in layers:
                err.append(f"event {ev}: layer {l!r} not registered")
        for key, folder in (("atmosphere", "atmospheres"), ("look", "looks")):
            if e.get(key) and not (presets / folder / f"{e[key]}.json").exists():
                err.append(f"event {ev}: {key} {e[key]!r} missing")
        if e.get("people") and not (presets / "people" / f"{e['people']}.json").exists():
            err.append(f"event {ev}: people preset {e['people']!r} missing")
        if e["fit"] != "good" and not (e.get("gap") and e.get("ask")):
            err.append(f"event {ev}: fit {e['fit']!r} without gap and ask")
    for view, r in m["rigs"].items():
        if r["use"] not in rigs:
            err.append(f"rig {view}: {r['use']!r} is not a camera.rig")
    return err
