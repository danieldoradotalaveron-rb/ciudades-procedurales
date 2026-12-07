"""Moods: one choice that binds look, atmosphere, damage, camera, plane recipes and events (presets/moods/*.json).

    names() / load(name) / validate_mood(d)         the library (pure data)
    build_patch(name, raw, seed=None, density=None)  ONE merge patch over a raw scene.json dict

The patch writes, in this order of concern:

* ``extends``: the mood's ``looks/<look>``. An existing ``looks/*`` entry is replaced in place (two looks stacked
  would blend into a muddy grade); without one it is inserted first, so regions and deliveries keep priority.
* the ``now`` merge of the atmosphere preset (``atmosphere``, ``smoke``, ``weather``) plus ``planes.atmosphere``.
* ``city_style.damage`` from the damage preset. The engine reads ``city_style`` OR the regional profile, never both,
  so when the scene has no ``city_style`` yet the one derived from its region is written along with the damage.
* ``camera.rig`` from the camera preset (keys of a previous rig that the new one does not use are deleted).
* ``planes``: one ``{"recipe", "seed"[, "density"]}`` entry per plane (the engine expands them with src.planes_lib).
* ``timeline``: the scene's events plus the mood's, expanded by src.events_lib with private keys stripped. Ids
  start with ``mood_``; the ones of an earlier application are replaced, which makes the command idempotent.

Pure: nothing here reads the disk except the presets, and nothing is random outside the seed.
"""
from __future__ import annotations

import copy
import json
import zlib
from pathlib import Path

PRESETS = Path(__file__).resolve().parents[2] / "presets"
PLANE_NAMES = ("extreme_foreground", "foreground", "midground", "background", "far")
NOW_BLOCKS = ("atmosphere", "smoke", "weather")
ID_PREFIX = "mood_"
_REQUIRED = ("_description", "_notes", "look", "atmosphere", "damage", "camera", "planes", "events")


class MoodError(Exception):
    """An unknown or broken mood; the message lists what exists."""


def _dir(kind: str) -> Path:
    return PRESETS / kind


def preset_names(kind: str) -> list[str]:
    return sorted(p.stem for p in _dir(kind).glob("*.json") if not p.name.startswith("_"))


def names() -> list[str]:
    return preset_names("moods")


def preset(kind: str, name: str) -> dict:
    f = _dir(kind) / f"{name}.json"
    if not f.is_file():
        raise MoodError(f"{kind}/{name}: no such preset; available: {preset_names(kind)}")
    return json.loads(f.read_text())


def load(name: str) -> dict:
    if name not in names():
        raise MoodError(f"unknown mood {name!r}; available: {', '.join(names())}")
    return preset("moods", name)


def validate_mood(d: dict) -> list[str]:
    """Problems of a mood dict: missing keys and references that do not exist. Empty = valid."""
    from src import events_lib, planes_lib
    err = [f"missing key {k!r}" for k in _REQUIRED if k not in d]
    if err:
        return err
    for key, kind in (("look", "looks"), ("atmosphere", "atmospheres"), ("damage", "damage"), ("camera", "cameras")):
        if d[key] not in preset_names(kind):
            err.append(f"{key}: {d[key]!r} is not in presets/{kind}")
    for plane, rec in d["planes"].items():
        if plane not in PLANE_NAMES:
            err.append(f"planes.{plane}: unknown plane, use {list(PLANE_NAMES)}")
        elif rec not in planes_lib.recipe_names():
            err.append(f"planes.{plane}: recipe {rec!r} does not exist")
    for i, ev in enumerate(d["events"]):
        if ev.get("recipe") not in events_lib.names():
            err.append(f"events[{i}]: recipe {ev.get('recipe')!r} does not exist")
        t = ev.get("t_frac")
        if not isinstance(t, (int, float)) or not 0.0 <= t <= 1.0:
            err.append(f"events[{i}]: t_frac must be a number in [0, 1]")
    return err


def _seed(mood: str, part: str, base: int) -> int:
    return zlib.crc32(f"{mood}:{part}:{base}".encode()) % 100000


def _duration(raw: dict) -> float:
    o = raw.get("output", {})
    return float(o.get("frames", 450)) / float(o.get("fps", 30))


def _extends(raw: dict, look: str) -> list[str]:
    ext = list(raw.get("extends") or [])
    ref = f"looks/{look}"
    if ref in ext:
        return ext
    for i, e in enumerate(ext):
        if e.startswith("looks/"):
            ext[i] = ref
            return ext
    return [ref] + ext


def _city_style(raw: dict, damage: dict) -> dict:
    out: dict = {"damage": dict(damage)}
    if "city_style" not in raw:
        from src.scene.resolve import resolve
        region = resolve(copy.deepcopy(raw), places=False).get("region")
        if region:
            from src.architecture.city_style import from_region
            out = {**from_region(region), "damage": dict(damage)}
    return out


def _rig(raw: dict, rig: dict) -> dict:
    old = (raw.get("camera") or {}).get("rig") or {}
    return {**{k: None for k in old if k not in rig}, **copy.deepcopy(rig)}


def _timeline(mood: dict, name: str, raw: dict, seed: int) -> list[dict]:
    from src import events_lib
    keep = [e for e in raw.get("timeline", []) if not str(e.get("id", "")).startswith(ID_PREFIX)]
    taken = {e.get("id") for e in keep}
    dur = _duration(raw)
    out = list(keep)
    for i, ev in enumerate(mood["events"]):
        t = round(min(max(float(ev["t_frac"]), 0.0), 1.0) * dur, 3)
        new = events_lib.expand(ev["recipe"], _seed(name, f"event{i}", seed), t,
                                {"xy": [0.0, 0.0], "id_prefix": f"{ID_PREFIX}{ev['recipe']}", "taken_ids": sorted(taken),
                                 "loop_s": dur})
        new = events_lib.strip_private(new)
        taken.update(e["id"] for e in new)
        out += new
    return out


def build_patch(name: str, raw: dict, seed: int | None = None, density: float | None = None) -> dict:
    """The merge patch that puts mood `name` into the raw scene dict `raw` (seed default: the scene's seed)."""
    mood = load(name)
    bad = validate_mood(mood)
    if bad:
        raise MoodError(f"mood {name!r} is broken: " + "; ".join(bad))
    if density is not None and not 0.0 <= density <= 1.0:
        raise MoodError("density must be between 0 and 1")
    base = int(raw.get("seed", 0) if seed is None else seed)
    atm = preset("atmospheres", mood["atmosphere"])
    patch: dict = {"extends": _extends(raw, mood["look"])}
    for block in NOW_BLOCKS:
        if block in atm.get("now", {}):
            patch[block] = copy.deepcopy(atm["now"][block])
    patch["city_style"] = _city_style(raw, preset("damage", mood["damage"])["damage"])
    patch["camera"] = {"rig": _rig(raw, preset("cameras", mood["camera"])["rig"])}
    planes: dict = {"atmosphere": {"recipe": mood["atmosphere"]}}
    for plane, rec in mood["planes"].items():
        entry = {"recipe": rec, "seed": _seed(name, plane, base)}
        if density is not None:
            entry["density"] = round(float(density), 3)
        planes[plane] = entry
    patch["planes"] = planes
    patch["timeline"] = _timeline(mood, name, raw, base)
    return patch


def summary(name: str) -> str:
    m = load(name)
    return (f"{name:16s} look {m['look']}, atmosphere {m['atmosphere']}, damage {m['damage']}, camera {m['camera']}; "
            f"{m['_description']}")
