"""Registered timeline event types (A14): new kinds of events as plugins, without touching the engine.

A module src/event_types/<type>.py makes `<type>` a valid `scene.json::timeline` type. It declares

    DESCRIPTION = "..."                      for the catalogue
    class Params(src.modules.Params)         the event's own fields (id, type, t_s and at are common); optional
    def expand(ev) -> {"effects": [...], "events": [...]}

`expand` turns the (resolved) event into scene effects (src/rendering/effects_runtime.py: geometry, vertex, surface,
post, lights, camera kicks, sounds, class map) and core timeline events (flash, explosion, ...), so a new event type
gets light, camera and sound through the effect types it uses instead of a second hook system. Expanded effects are
timed in absolute seconds ("window": {"t_s"}) and their ids are prefixed with the event id; expanded events get ids
"<event id>.e<k>". The event itself stays in the timeline, so other blocks can still refer to it ({"event": id}).
`ev["at"]` arrives as {"xy": [x, y]} (or {"event": id}); use event_xy(ev, tl) for the point.
"""
from __future__ import annotations

import functools
import importlib
from pathlib import Path

DIR = Path(__file__).resolve().parent


@functools.lru_cache(maxsize=None)
def _names() -> tuple[str, ...]:
    return tuple(sorted(p.stem for p in DIR.glob("*.py") if not p.stem.startswith("_")))


def names() -> list[str]:
    return list(_names())


def has_effects(cfg: dict) -> bool:
    """Whether the scene has effects, its own or from registered-type events (cheap: camera_state asks every call)."""
    if cfg.get("effects"):
        return True
    reg = _names()
    return any(isinstance(e, dict) and e.get("type") in reg for e in cfg.get("timeline", ()))


def get(name: str):
    if name not in names():
        raise KeyError(name)
    return importlib.import_module(f"src.event_types.{name}")


def event_xy(ev: dict, events: dict | None = None):
    """[x, y] of an event's "at" ({"xy"} or {"event": id} against `events` {id: event}), or None."""
    at = ev.get("at")
    if not isinstance(at, dict):
        return None
    if "xy" in at:
        return [float(at["xy"][0]), float(at["xy"][1])]
    if "event" in at and events and at["event"] in events:
        return event_xy(events[at["event"]], events)
    if "x" in ev and "y" in ev:
        return [float(ev["x"]), float(ev["y"])]
    return None


def expansions(cfg: dict) -> tuple[list[dict], list[dict]]:
    """(effects, events) every registered-type event of the scene expands to."""
    raw = [e for e in cfg.get("timeline", []) if e.get("type") in names()]
    if not raw:
        return [], []
    fx, evs = [], []
    for ev in raw:
        out = get(ev["type"]).expand(ev) or {}
        for k, f in enumerate(out.get("effects", [])):
            fx.append({**f, "id": f"{ev['id']}.{f.get('id', k)}"})
        for k, e in enumerate(out.get("events", [])):
            evs.append({**e, "id": f"{ev['id']}.e{k}"})
    return fx, evs


def scene_effects(cfg: dict) -> list[dict]:
    """scene.json::effects plus the effects of its registered-type events."""
    return list(cfg.get("effects", [])) + expansions(cfg)[0]
