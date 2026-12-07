"""Intent -> scene patch (G4).

``compose(intent, base_scene)`` returns a ``Composition``: the intent completed from the lexicon (only what the user left
open, never a locked or explicit value), a JSON Merge Patch for ``scene.json`` built from presets (looks, atmospheres,
plane recipes, event recipes, landmarks, kits, camera rigs, city damage) and an explanation of which piece answers each
part of the request and what could not be drawn. Deterministic: same intent + same base scene = same patch. Nothing
here names a place; what is specific is data (presets/grammar, presets/*).
"""
from __future__ import annotations

import copy
import functools
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .catalogue import PRESETS, ROOT, catalogue
from .intent import Intent, get_path
from .lexicon import find_terms, norm, resolve, terms
from .validate import Report, capability_status, load_compat, validate

TEMPLATE = PRESETS / "scene_templates" / "default.json"
SCALAR = ("style.look", "style.atmosphere", "style.render", "motion.pace", "world.damage", "world.water", "world.landmark.family",
          "world.landmark.interior", "axes.narrative", "axes.structural", "axes.aesthetic", "composition.focus",
          "composition.horizon")
LISTS = ("style.light", "motion.camera_moves", "motion.behaviours", "composition.framing", "world.landmark.traits")
OPEN_DEFAULTS = {"style.render": "pixel", "motion.pace": "steady", "world.water": "none", "world.landmark.interior": False}
MAX_LEXICON_PROPS = 3


@functools.lru_cache(maxsize=1)
def cfg() -> dict:
    return json.loads((PRESETS / "grammar" / "compose.json").read_text(encoding="utf-8"))


def _json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _get(d: dict, path: str, default=None):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _set(d: dict, path: str, value) -> None:
    parts = path.split(".")
    for p in parts[:-1]:
        d = d.setdefault(p, {})
    d[parts[-1]] = value


def _intent_get(it: Intent, path: str):
    return get_path(it.model_dump(), path)[1]


def _intent_set(it: Intent, path: str, value) -> None:
    obj = it
    parts = path.split(".")
    for p in parts[:-1]:
        obj = getattr(obj, p)
    setattr(obj, parts[-1], value)


@dataclass
class Composition:
    intent: Intent
    patch: dict
    explanation: list[dict]
    report: Report
    trace: list[dict] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)

    def markdown(self) -> str:
        icon = {"ok": "✔", "approximate": "≈", "missing": "✘", "info": "·"}
        out = ["## Qué se entendió y con qué se representa", ""]
        for e in self.explanation:
            out.append(f"- {icon.get(e['status'], '·')} **{e['asked']}** → {e['piece']}" + (f" ({e['note']})" if e.get("note") else ""))
        miss = [e for e in self.explanation if e["status"] == "missing"]
        if miss:
            out += ["", "No se ha podido representar: " + "; ".join(e["asked"] for e in miss) + "."]
        return "\n".join(out) + "\n"

    def as_dict(self) -> dict:
        return {"patch": self.patch, "explanation": self.explanation, "report": self.report.as_dict(), "trace": self.trace,
                "terms": self.terms, "intent": self.intent.canonical()}


# ------------------------------------------------------------------------------------------------ 1. complete the intent
def _is_open(it: Intent, path: str, locked: set[str]) -> bool:
    if path in locked:
        return False
    v = _intent_get(it, path)
    return v in (None, [], "") or (path in OPEN_DEFAULTS and v == OPEN_DEFAULTS[path])


def _flatten(vals):
    for v in vals:
        if isinstance(v, (list, tuple)):
            yield from v
        else:
            yield v


TASTE_FAMILY = {"style.look": "look", "style.atmosphere": "atmosphere", "motion.pace": "pace", "axes.narrative": "narrative",
                "axes.structural": "structure", "style.render": "render"}


def complete(intent: Intent, taste=None) -> tuple[Intent, list[dict], dict, list[str]]:
    """Fill what the user left open from the lexicon terms they used. Returns (intent, trace, resolved, term ids).
    With a ``taste`` memory the choice among the lexicon's candidates leans (half a logit) towards what the user has liked."""
    it = intent.model_copy(deep=True)
    locked = {lk.path for lk in it.locks}
    text = " ".join([it.prompt, *it.adjectives, *it.world.landmark.traits, *it.style.light])
    forbidden = {norm(w) for w in it.must_not}
    lex = terms()
    ids = []
    for h in find_terms(text):
        words = {norm(w) for w in lex[h["id"]]["es"] + lex[h["id"]]["en"]}
        if not (words & forbidden):
            ids.append(h["id"])
    resolved = resolve(ids)
    trace: list[dict] = []
    for path, cands in resolved["intent"].items():
        if path in LISTS:
            have = list(_intent_get(it, path) or [])
            new = [x for x in dict.fromkeys(_flatten(c[0] for c in cands)) if x not in have]
            if new and path not in locked:
                _intent_set(it, path, have + new)
                trace.append({"path": path, "added": new, "terms": _terms_for(ids, path)})
        elif _is_open(it, path, locked):
            value = taste.pick(path, [(v, s) for v, s in cands], TASTE_FAMILY[path]) if (taste and path in TASTE_FAMILY and len(cands) > 1) else cands[0][0]
            if path == "world.damage":
                value = float(value)
            _intent_set(it, path, value)
            trace.append({"path": path, "value": value, "terms": _terms_for(ids, path)})
    have = {(p.kind, p.id) for p in it.props}
    added = 0
    from .intent import Prop
    kits = catalogue()["kit"]
    for p in resolved["props"]:
        key = (p["kind"], p["id"])
        if key in have or added >= MAX_LEXICON_PROPS or p["id"] == it.world.landmark.family or p["id"] in forbidden:
            continue
        if p["kind"] == "kit" and it.world.landmark.family in kits and "world.landmark.family" in locked | {"world.landmark.family"}:
            continue                              # the hero is already a kit: it carries the style, no second hero
        it.props.append(Prop(kind=p["kind"], id=p["id"], preset=p.get("preset")))
        have.add(key)
        added += 1
        trace.append({"path": "props", "added": f"{p['kind']}:{p['id']}", "terms": [t for t in ids if p in lex[t]["effects"].get("props", [])]})
    if it.world.landmark.family is None and "world.landmark.family" not in locked:
        first = next((p for p in it.props if p.kind == "kit" and p.id in kits), None)
        if first:                                 # nothing else is the hero: the first kit becomes it
            it.world.landmark.family = first.id
            it.world.landmark.preset = it.world.landmark.preset or first.preset
            it.props.remove(first)
            trace.append({"path": "world.landmark.family", "value": first.id, "terms": ["(primer kit pedido)"]})
    return it, trace, resolved, ids


def _term_effects(term: dict, before: Intent, after: Intent, trace: list[dict]) -> tuple[list[str], list[str]]:
    """What a term did to the intent (applied) and what it asked for but lost to the user, a lock or a stronger term."""
    applied, lost = [], []
    for path, val in term["effects"]["intent"].items():
        cands = val["prefer"] if isinstance(val, dict) and "prefer" in val else [val]
        final = _intent_get(after, path)
        if path in LISTS:
            vals = list(_flatten(cands))
            got = [v for v in vals if v in (final or [])]
            applied += [f"{path.split('.')[-1]} {', '.join(map(str, got))}"] * bool(got)
        elif final in cands:
            applied.append(f"{path.split('.')[-1]} {final}")
        else:
            lost.append(f"{path.split('.')[-1]} {cands[0]} (quedó {final})")
    return applied, lost


def _terms_for(ids: list[str], path: str) -> list[str]:
    lex = terms()
    return [t for t in ids if path in lex[t]["effects"]["intent"]]


# ------------------------------------------------------------------------------------------------ 2. build the patch
def _base_scene(base: dict | None) -> dict:
    return copy.deepcopy(base if base is not None else _json(TEMPLATE))


def _look_doc(look: str) -> dict:
    return _json(PRESETS / "looks" / f"{look}.json")


def _atmo_doc(name: str) -> dict:
    return _json(PRESETS / "atmospheres" / f"{name}.json")


def _clip(path: str, v):
    lo, hi = cfg()["clip"].get(path, (-math.inf, math.inf))
    v = min(max(v, lo), hi)
    return int(round(v)) if path == "pixel_art.palette_size" else round(float(v), 6)


def _apply_op(base_value, op: dict, path: str):
    v = float(base_value)
    if "mul" in op:
        v *= op["mul"]
    if "add" in op:
        v += op["add"]
    if "set" in op:
        v = float(op["set"])
    return _clip(path, v)


def _pick_preset(kind: str, traits: list[str], seed: int) -> str | None:
    """A landmark preset by tokens (name, tags, description) against the traits; ties broken by the seed."""
    from .catalogue import PRESETS as P
    from src.kits.base import list_presets, load_preset
    if kind in catalogue()["kit"]:
        names = list_presets(kind)
        text = {n: norm(" ".join([n, *load_preset(kind, n).get("_tags", []), load_preset(kind, n).get("_description", "")])) for n in names}
    else:
        d = P / "landmarks" / kind
        names = sorted(p.stem for p in d.glob("*.json")) if d.is_dir() else []
        text = {n: norm(n.replace("_", " ")) for n in names}
    if not names:
        return None
    want = {norm(t) for t in traits}
    score = {n: sum(1 for w in want if w and w in text[n]) for n in names}
    best = max(score.values())
    top = sorted(n for n in names if score[n] == best)
    return top[int(np.random.default_rng(seed).integers(len(top)))]


def _scene_keys_t(base: dict) -> list[float]:
    ks = [k["t_s"] for k in (base.get("keys") or []) if isinstance(k.get("t_s"), (int, float))]
    return ks or list(base.get("_new_scene", {}).get("default_times_s", [2.5, 8.6, 12.4]))


def compose(intent: Intent | dict, base_scene: dict | None = None, taste=None, keep_hero: bool = False) -> Composition:
    """``keep_hero``: when the intent names no landmark, keep the base scene's own (default: the intent defines the scene, so the
    old hero is removed and the camera looks at the origin of the local frame)."""
    it0 = intent if isinstance(intent, Intent) else Intent.model_validate(intent)
    it, trace, resolved, term_ids = complete(it0, taste)
    report = validate(it)
    base = _base_scene(base_scene)
    C = cfg()
    cat = catalogue()
    seed = int(it.seed)
    rng = np.random.default_rng(seed)
    patch: dict = {"seed": seed}
    expl: list[dict] = []
    lex = terms()

    def note(asked, piece, status="ok", why=None):
        expl.append({"asked": asked, "piece": piece, "status": status, **({"note": why} if why else {})})

    scene_ops = resolved["scene"]

    # ---- style: look + atmosphere + numeric operations
    look = it.style.look or C["defaults"]["look"]
    ext = [f"looks/{look}"] + [e for e in base.get("extends", []) if not e.startswith("looks/")]
    patch["extends"] = ext
    look_doc = _look_doc(look)
    note("look", f"look «{look}»" + ("" if it.style.look else " (por defecto)"), "ok")
    atmo = it.style.atmosphere
    if atmo is None and it.world.water in C["water_fallback"] and C["water_fallback"][it.world.water].get("atmosphere"):
        atmo = C["water_fallback"][it.world.water]["atmosphere"]
    base_vals = {"grading": {**look_doc.get("grading", {}), **base.get("grading", {})},
                 "atmosphere": dict(base.get("atmosphere", {})), "smoke": dict(base.get("smoke", {})),
                 "weather": dict(base.get("weather", {})), "fires": dict(base.get("fires", {})),
                 "pixel_art": {**look_doc.get("pixel_art", {}), **base.get("pixel_art", {})}}
    if atmo:
        now = _atmo_doc(atmo)["now"]
        for blk in ("atmosphere", "smoke", "weather"):
            base_vals[blk].update(now.get(blk, {}))
            if blk in now:
                patch[blk] = copy.deepcopy(now[blk])
        note("atmósfera", f"atmósfera «{atmo}»", "ok")
    for path, op in scene_ops.items():
        if path.startswith("camera.") or path == "planes.density":
            continue
        blk, key = path.split(".", 1)
        cur = _get(base_vals, path, C["base_fallback"].get(path))
        if cur is None:
            continue
        val = _apply_op(cur, op, path)
        if blk == "weather" and val > 0 and "rain_streaks" not in base_vals["weather"]:
            patch.setdefault("weather", {}).setdefault("rain_streaks", 64)
        _set(patch, path, val)
    for t in term_ids:
        applied, lost = _term_effects(lex[t], it0, it, trace)
        scene_keys = sorted(k for k in lex[t]["effects"]["scene"] if k in scene_ops)
        piece = "; ".join(applied + [f"ajusta {', '.join(scene_keys)}"] * bool(scene_keys)) or "—"
        note(f"«{lex[t]['es'][0]}»", "léxico: " + piece, "ok" if applied or scene_keys else "info",
             ("no aplicado: " + "; ".join(lost)) if lost else None)
    kinds = {"mono": "mono", "halftone": "halftone", "plain": "smooth"}
    if it.style.render in kinds:
        patch.setdefault("pixel_art", {})["style"] = {"kind": kinds[it.style.render]}
        note(f"render {it.style.render}", f"pixel_art.style «{kinds[it.style.render]}»", "ok")
    if it.style.palette_from:
        ref = Path(it.style.palette_from)
        ref = ref if ref.is_absolute() else ROOT / ref
        if ref.is_file():
            from .palette import ramps_from_image
            patch.setdefault("pixel_art", {})["palette"] = ramps_from_image(ref)
            note("paleta de la imagen de referencia", f"pixel_art.palette (ramas sky, neutral, cold, warmstone de {ref.name})", "ok")
        else:
            note("paleta de la imagen de referencia", "—", "missing", f"no encuentro la imagen {it.style.palette_from}")

    # ---- world: landmark, damage, water
    lm = it.world.landmark
    fam = lm.family
    hero_m = None
    if fam:
        preset = lm.preset or _pick_preset(fam, [*lm.traits, *it.adjectives], seed)
        entry: dict = {"id": "hero", "type": "kit" if fam in cat["kit"] else fam, "preset": f"{fam}/{preset}" if fam in cat["kit"] else preset,
                       "at": {"xy": [0.0, 0.0]}, "yaw_deg": float(rng.uniform(0, 360)),
                       "material": "metal" if fam in ("industrial_plant", "lattice_tower") else "stone"}
        if fam in cat["kit"]:
            note(f"landmark «{fam}»", f"kit {fam}/{preset}", "ok", "sus comportamientos animados (giro, humo, cesión) esperan a A14")
        elif fam in ("osm_extrude", "eiffel"):
            entry.pop("preset", None)
            note(f"landmark «{fam}»", f"landmark {fam}", "ok")
        else:
            note(f"landmark «{fam}»", f"generador {fam}/{preset}", "ok")
        old = next((l for l in base.get("landmarks", []) if l.get("role") == "hero"), (base.get("landmarks") or [None])[0])
        if old:                                   # the new hero takes the place of the old one (and the OSM building it replaced)
            entry["at"] = copy.deepcopy(old.get("at", entry["at"]))
            if old.get("replaces_osm"):
                entry["replaces_osm"] = copy.deepcopy(old["replaces_osm"])
        entry["role"] = "hero"
        if fam in cat["kit"]:
            from src.kits.base import build as build_kit
            tg = build_kit(fam, preset, seed, None, "far").tags
            hero_m = (float(tg["height_m"]), float(tg["scale_m"]))
        patch["landmarks"] = [entry]
        patch.setdefault("camera", {}).setdefault("look_at", {"landmark": "hero", "z_m": 40.0})
    elif base.get("landmarks") and not keep_hero:
        hero_m = None
        patch["landmarks"] = []
        patch.setdefault("camera", {})["look_at"] = {"landmark": None, "xy": [0.0, 0.0], "z_m": 25.0}   # null deletes the old reference
        note("landmark", "ninguno: la cámara mira al origen", "info", "el texto no nombra una estructura principal")
    if it.world.damage is not None:
        d = it.world.damage
        dm = C["damage"]
        patch["city_style"] = {"damage": {k: (int(round(lo + (hi - lo) * d)) if k == "max_lost_floors" else round(lo + (hi - lo) * d, 4))
                                          for k, (lo, hi) in dm.items()}}
        note(f"daño de la ciudad {d:.2f}", "city_style.damage (A12)", "ok")
    details: list[dict] = []
    if it.world.water in C["water_fallback"] and C["water_fallback"][it.world.water].get("detail"):
        g, pr, n = C["water_fallback"][it.world.water]["detail"]
        details.append({"generator": g, "preset": pr, "count": [n, n * 2], "on": "open", "depth_m": [20, 300], "seed": 300})
    if it.world.water not in ("none",):
        note(f"agua «{it.world.water}»", "niebla salina y charcos; el nivel del agua sobre los edificios no es un parámetro", "approximate",
             "water_level_m solo cubre el relieve DEM (G→A)")

    # ---- composition: put the camera where the hero fills a stated share of the frame (kits are not as big as the base scene's hero)
    cam_scale = 1.0
    if hero_m:
        fill = C["framing"]["fill"].get(next((f for f in it.composition.framing if f in C["framing"]["fill"]), "default"))
        h, w = hero_m
        half = math.tan(math.radians(float(base.get("camera", {}).get("vfov_deg", 32.0)) / 2))
        d = float(np.clip(max(h / (fill * 2 * half), w / (0.7 * 0.5625 * 2 * half)), *C["framing"]["distance_m"]))
        cam_scale = d / float(base.get("camera", {}).get("from", {}).get("distance_m", 900.0))
        cam = patch.setdefault("camera", {})
        cam.setdefault("from", {})["distance_m"] = round(d, 1)
        cam["height_m"] = round(float(np.clip(0.18 * d + 0.3 * h, 30.0, 400.0)), 1)
        cam.setdefault("look_at", {})["z_m"] = round(0.45 * h, 1)
        note("encuadre", f"cámara a {d:.0f} m, {cam['height_m']:.0f} m de altura: el héroe ({h:.0f} m) ocupa ~{fill:.0%} del cuadro", "ok")

    # ---- props
    layers = list(C["defaults"]["layers"])
    for t in term_ids:
        layers += [l for l in C["layers_for_term"].get(t, []) if l not in layers]
    seed_d = 400
    people_groups: list[dict] = []
    for k, p in enumerate(it.props):
        if p.kind == "layer":
            name = C["layer_for_prop"].get(p.id, p.id)
            if name in cat["layer"]:
                if name not in layers:
                    layers.append(name)
                note(f"objeto «{p.id}»", f"capa {name}", "ok", "su colocación la rellena `cli layout`")
            else:
                note(f"objeto «{p.id}»", "—", "missing", "no existe esa capa")
        elif p.kind == "detail" and p.id in cat["detail"]:
            from src.details.base import list_presets as dl
            pr = p.preset if p.preset in dl(p.id) else (dl(p.id)[0] if dl(p.id) else None)
            n = int(round(4 + 20 * (p.density if p.density is not None else 0.5)))
            details.append({"generator": p.id, "preset": pr, "count": [max(1, n // 2), n], "on": "open", "depth_m": [30, 600], "seed": seed_d + k})
            note(f"objeto «{p.id}»", f"detalle {p.id}/{pr}", "ok")
        elif p.kind == "kit" and p.id in cat["kit"]:
            from src.kits.base import list_presets as kl
            pr = p.preset if p.preset in kl(p.id) else _pick_preset(p.id, p.traits, seed + k)
            n = int(round(1 + 3 * (p.density if p.density is not None else 0.4)))
            details.append({"generator": f"kit:{p.id}", "preset": pr, "count": [1, n], "on": "open", "depth_m": [250, 1500],
                            "scale": [0.8, 1.2], "seed": seed_d + k})
            note(f"objeto «{p.id}»", f"kit {p.id}/{pr} como grupo del instanciador", "ok")
        elif p.kind == "people" and p.id in cat["people"]:
            from src.people import list_presets as pl
            pr = p.preset if p.preset in pl(p.id) else (pl(p.id)[0] if pl(p.id) else None)
            n = int(round(10 + 40 * (p.density if p.density is not None else 0.5)))
            people_groups.append({"kind": p.id, "preset": pr, "seed": seed + 500 + k, "patches": [1, 3], "on": "open",
                                  "depth_m": [200, 900], "count": [max(4, n // 2), n]})
            note(f"personas «{p.id}»", f"people/{p.id}/{pr} (A15, repartidas por el solver sobre suelo visible)", "ok")
        else:
            note(f"objeto «{p.id}»", "—", "missing", "no existe en la biblioteca")
    if details:
        patch["details"] = {"groups": details}
    if people_groups:
        patch["people"] = {"groups": people_groups}
    patch["layers"] = layers

    # ---- planes
    narr = it.axes.narrative
    dens_op = scene_ops.get("planes.density", {})
    density = _apply_op(C["defaults"]["density"], dens_op, "planes.density")
    scores: dict[str, dict[str, float]] = {}
    for t in term_ids:
        for plane, rec in C["term_planes"].get(t, {}).items():
            scores.setdefault(plane, {})[rec] = scores.setdefault(plane, {}).get(rec, 0.0) + lex[t]["weight"]
    planes = {}
    plane_names = {"xfg": "extreme_foreground", "fg": "foreground", "mid": "midground", "bg": "background", "far": "far"}
    for pl, rs in sorted(scores.items()):
        rec = sorted(rs, key=lambda r: (-rs[r], r))[0]
        if rec in cat["plane"]:
            planes[plane_names[pl]] = {"recipe": rec, "density": density, "seed": seed + len(planes)}
            note(f"plano {pl}", f"receta «{rec}»", "ok")
    if planes:
        patch["planes"] = planes

    # ---- events
    kt = _scene_keys_t(base)
    wanted = [(e.recipe, e.anchor) for e in it.events]
    if not wanted:
        pool = [n for n in resolved["events"]["prefer"] if n in cat["event"]]
        for n in C["narrative_events"].get(narr or "", []):
            if n not in pool and n not in resolved["events"]["avoid"]:
                pool.append(n)
        wanted = [(n, None) for n in pool[:2]]
    timeline, kicks = [], []
    used_ids: list[str] = []
    used_keys: list[str] = []
    from src import events_lib
    order = list(C["defaults"]["event_keys"]) + [k for k in ("k1", "k2", "k3") if k not in C["defaults"]["event_keys"]]
    for i, (rec, anchor) in enumerate(wanted):
        # the key it asked for, else the first free key where the whole recipe fits before the loop seam; else slide it earlier
        cands = [anchor] if anchor in ("k1", "k2", "k3") else [k for k in order if k not in used_keys] + order
        best = None
        for key in cands:
            t_s = float(kt[min(int(key[1]) - 1, len(kt) - 1)])
            evs = [e for e in events_lib.strip_private(events_lib.expand(rec, seed + i, t_s, {"xy": [0.0, 0.0], "taken_ids": used_ids}))
                   if e["t_s"] < 15.0]
            over = max([e["t_s"] + e.get("dur_s", 0.0) for e in evs] + [0.0]) - 14.9
            if best is None:
                best = (key, t_s, evs, over)
            if over <= 0:
                best = (key, t_s, evs, over)
                break
        key, t_s, evs, over = best
        shifted = over > 0
        if shifted:                               # an event may not cross the loop seam: slide the whole recipe earlier
            for e in evs:
                e["t_s"] = round(max(0.0, e["t_s"] - over), 3)
            t_s = round(max(0.0, t_s - over), 3)
        used_keys.append(key)
        used_ids += [e["id"] for e in evs]
        timeline += evs
        kicks += events_lib.kicks(rec, seed + i, t_s, {"xy": [0.0, 0.0]})
        note(f"evento «{rec}»", f"receta {rec} en {key} (t = {t_s:g} s)", "ok", "adelantado para no cruzar la costura del bucle" if shifted else None)
    if timeline:
        patch["timeline"] = sorted(timeline, key=lambda e: (e["t_s"], e["id"]))

    # ---- camera
    cam = patch.setdefault("camera", {})
    amp = C["pace"][it.motion.pace]
    shake_mul = C["pace_shake"][it.motion.pace] * (scene_ops.get("camera.drama.shake.pos_m", {}).get("mul", 1.0))
    if it.motion.camera_rig:
        cam["rig"] = {"use": it.motion.camera_rig}
        note(f"cámara «{it.motion.camera_rig}»", f"rig {it.motion.camera_rig}", "ok")
    elif it.motion.camera_moves:
        rig: dict = {"use": "move", "ease": "smoothstep"}
        for mv in it.motion.camera_moves:
            if mv in C["moves"]:
                for k, v in C["moves"][mv].items():
                    rig[k] = round(rig.get(k, 0.0) + v * amp * (cam_scale if k.endswith("_m") else 1.0), 3)
                note(f"cámara «{mv}»", f"rig move ({', '.join(f'{k} {v}' for k, v in C['moves'][mv].items())}) × ritmo {it.motion.pace}", "ok")
            elif mv in C["moves_unavailable"]:
                note(f"cámara «{mv}»", "—", "missing", C["moves_unavailable"][mv])
            else:
                note(f"cámara «{mv}»", "—", "missing", "movimiento desconocido")
        for src_key, dst in (("camera.drama.dolly_m", "dolly_m"), ("camera.drama.crane_m", "dz_m"), ("camera.drama.lateral_m", "lateral_m")):
            if dst in rig and src_key in scene_ops:
                rig[dst] = round(rig[dst] * scene_ops[src_key].get("mul", 1.0), 3)
        rig["shake"] = {"pos_m": round(0.15 * shake_mul, 4), "ang_deg": round(0.08 * shake_mul, 4)}
        if len(rig) > 3:
            cam["rig"] = rig
    if "drama" in base.get("camera", {}) and "rig" in cam:
        cam["drama"] = {"kicks": kicks}           # the old kicks name events the new timeline may not have
    if "rig" not in cam:
        drama = copy.deepcopy(base.get("camera", {}).get("drama", {}))
        if drama:
            for src_key in ("dolly_m", "crane_m", "lateral_m"):
                if src_key in drama:
                    drama[src_key] = round(drama[src_key] * amp * cam_scale * scene_ops.get(f"camera.drama.{src_key}", {}).get("mul", 1.0), 3)
            sh = drama.get("shake", {})
            drama["shake"] = {"pos_m": round(sh.get("pos_m", 0.15) * shake_mul, 4), "ang_deg": round(sh.get("ang_deg", 0.08) * shake_mul, 4)}
            drama["kicks"] = kicks
            cam["drama"] = drama
    if it.motion.behaviours:
        for b in it.motion.behaviours:
            ok = capability_status("drone_inspect", load_compat(), cat)["status"] == "available" if b == "inspect" else False
            if b == "inspect":
                note(f"comportamiento «{b}»", "capa drones con sus waypoints", "approximate" if not ok else "ok",
                     "los drones no tienen todavía un comportamiento de inspección (G→A)" if not ok else None)
            elif b in ("rotate", "sway", "blink", "emit"):
                note(f"comportamiento «{b}»", "lo declara el kit (`Behaviour`), con la parte animada aparte en `part_meshes`", "approximate",
                     "A14 aún no ejecuta los comportamientos de los kits")
            else:
                note(f"comportamiento «{b}»", "—", "missing", "comportamiento desconocido")
    if not cam:
        patch.pop("camera")

    # ---- what the validator knows is missing, and the user's own musts
    handled = {"interior_view_unavailable", "inspect_representable", "kit_prop_needs_engine_hook", "kit_landmark_needs_engine_hook",
               "descend_rig", "alt_render_representable", "submerged_needs_water", "damage_representable", "people_representable"}
    for i in report.issues:
        if i.severity in ("warn", "info") and i.owner and i.code not in handled:
            if not any(i.message[:40] in (e.get("note") or "") or e["asked"] in i.message for e in expl):
                note(i.path, "—", "missing" if i.severity == "warn" else "approximate", f"{i.message} ({i.owner})")
    pieces = norm(" ".join(e["piece"] + " " + e["asked"] for e in expl) + " " + json.dumps(patch, ensure_ascii=False))
    for w in it.must_have:
        if norm(w) not in pieces and not any(norm(w) in norm(" ".join(lex[t]["es"] + lex[t]["en"])) for t in term_ids) \
                and not _named_piece_present(w, it):
            note(f"debe estar: «{w}»", "—", "missing", "ninguna pieza lo representa explícitamente")
    if "timeline" in patch:
        _drop_dangling(base, patch)
    return Composition(it, patch, expl, report, trace, term_ids)


def _refs(node, ids: set[str]) -> bool:
    if isinstance(node, dict):
        if (node.get("event") in ids and len(node) <= 2) or node.get("at_event") in ids:       # `{"event": id}` and E's `at_event` windows
            return True
        return any(_refs(v, ids) for v in node.values())
    if isinstance(node, list):
        return any(_refs(v, ids) for v in node)
    return False


def _drop_dangling(base: dict, patch: dict) -> None:
    """The new timeline replaces the base one: any list item of the scene that points at a removed event id
    (a fire born at the old blast, a camera kick on it) is dropped by patching that list."""
    from src.agent.patch import merge_patch
    removed = {e["id"] for e in base.get("timeline", [])} - {e["id"] for e in patch["timeline"]}
    if not removed:
        return
    merged = merge_patch(copy.deepcopy(base), copy.deepcopy(patch))

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if path == () and k == "timeline":
                    continue
                if isinstance(v, list) and any(_refs(x, removed) for x in v):
                    _set(patch, ".".join(path + (k,)), [x for x in v if not _refs(x, removed)])
                else:
                    walk(v, path + (k,))
    walk(merged, ())


def _named_piece_present(word: str, it: Intent) -> bool:
    """A must-have noun the parser knows is satisfied when the piece it names is in the (completed) intent: the landmark family, a
    prop, an event or a kit listed in the noun's ``satisfied_by``."""
    from .parse import find_hits, load_nouns
    nouns = {e["id"]: e for e in load_nouns()["entries"]}
    have = {it.world.landmark.family} | {p.id for p in it.props} | {e.recipe for e in it.events}
    for h in find_hits(word):
        if h.source != "noun":
            continue
        e = nouns[h.id]
        if e["role"] in ("landmark", "kit") and e["family"] in have:
            return True
        if e["role"] == "prop" and e["prop"]["id"] in have:
            return True
        if e["role"] == "event" and e["recipe"] in have:
            return True
        if e["role"] == "note" and set(e.get("satisfied_by", [])) & have:
            return True
    return False


def apply_patch_to(raw: dict, patch: dict) -> dict:
    """JSON Merge Patch (RFC 7386), the same one `cli apply` uses."""
    from src.agent.patch import merge_patch
    return merge_patch(copy.deepcopy(raw), patch)
