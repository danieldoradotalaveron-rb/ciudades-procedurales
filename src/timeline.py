"""The declarative timeline: `scene.json::timeline`, a list of typed events.

    {"id": "blast_1", "type": "explosion", "t_s": 8.6, "at": {"xy": [-135.0, 465.0]}, ...}

Every consumer (src/events.py for the picture, the camera kicks, the fires, the crowds and the audio) reads the
same list, so moving an event moves everything that hangs off it. Other blocks point at an event with
`{"event": "<id>"}` (a time, optionally `"plus_s"`) or `"at": {"event": "<id>"}` (a position); src/scene/resolve.py
replaces those references with numbers when the scene is loaded.

Event types and their fields (all times in seconds of the loop, positions in local metres):

    flash                 t_s, dur_s, amp                      sky / ambient flash (far detonation)
    flare                 t_s, rise_s, end_s, launch [x, y, z]  red parachute flare
    blackout_wave         t_s, dur_s, end_s, from_m, return_s, residual, flicker
    landmark_lights_fail  t_s, stutter_end_s, dark_end_s, return_s, residual
    explosion             t_s, at, flash {dur_s, amp}, light {decay_s, end_after_s}
    teargas_volley        times_s [...]                         canister impacts, one per front in turn
    police_charges        at [[t_s, front], ...]
    molotov_throws        at [[t_s, front], ...]
"""
from __future__ import annotations

EVENT_TYPES = ("flash", "flare", "blackout_wave", "landmark_lights_fail", "explosion", "teargas_volley",
               "police_charges", "molotov_throws")


def registered_types() -> list[str]:
    """Event types added as plugins (src/event_types, A14); they expand into effects and core events."""
    from src.event_types import names
    return names()


class Timeline:
    def __init__(self, entries):
        self.entries = list(entries or [])
        self.by_id = {}
        for e in self.entries:
            if e.get("type") not in EVENT_TYPES and e.get("type") not in registered_types():
                raise ValueError(f"timeline event {e.get('id')!r}: unknown type {e.get('type')!r}; core: "
                                 f"{list(EVENT_TYPES)}, registered (src/event_types): {registered_types()}")
            if "id" in e:
                if e["id"] in self.by_id:
                    raise ValueError(f"timeline: duplicate event id {e['id']!r}")
                self.by_id[e["id"]] = e

    def of_type(self, kind):
        return [e for e in self.entries if e["type"] == kind]

    def first(self, kind):
        """The first event of `kind`, or None."""
        for e in self.entries:
            if e["type"] == kind:
                return e
        return None

    def __getitem__(self, event_id):
        return self.by_id[event_id]


_CACHE: dict = {}


def timeline(cfg: dict | None = None) -> Timeline:
    """Timeline of `cfg` (a resolved scene), or of the active scene."""
    if cfg is None:
        from src.core.common import load_config
        from src.core.scene import active_slug
        slug = active_slug()
        if slug not in _CACHE:
            _CACHE[slug] = timeline(load_config())
        return _CACHE[slug]
    tl = Timeline(cfg.get("timeline"))
    from src.event_types import expansions, has_effects
    if has_effects(cfg):
        # events of registered-type events (src/event_types), then events added by effects (effects_runtime.EMITS)
        from src.rendering.effects_runtime import emitted_events
        extra = expansions(cfg)[1]
        if extra:
            tl = Timeline(tl.entries + extra)
        extra = emitted_events(cfg, tl)
        if extra:
            tl = Timeline(tl.entries + extra)
    return tl
