"""People library: variety of people and crowds as data and pure instance generators.

A *kind* is a module ``src/people/<kind>.py`` (discovered automatically) with:

    NAME: str                         the kind id, equal to the module name and to presets/people/<NAME>/
    Params                            subclass of ``base.Params`` with ``from_dict(d)`` (ValueError on bad input; unknown
                                      keys rejected, keys starting with ``_`` ignored) and its own ``DEFAULTS``
    generate(params, seed, region) -> list[PersonInstance]
        * ``region`` is a plain dict in local metres: ``{"polygon": [[x, y]...]`` or ``"path": [[x, y]...],
          "path_width_m": 6, "exclusions": [[[x, y]...]]}``; every instance rest position lies inside it and outside
          the exclusions, and so does every position reached by ``position_at`` (motion is fitted to the region)
        * deterministic: the same (params, seed, region) gives the same list; all randomness from ``seeded_rng``

Presets live in ``presets/people/<kind>/<preset>.json`` ({"_sources", "_notes", "seed", "params"}; ``params`` may hold
``{"range": [lo, hi]}`` / ``{"choice": [...]}`` leaves resolved with the seed). Palettes: ``presets/people/palettes.json``;
pose table: ``presets/people/poses.json``. At least three presets per kind; ``tests/people`` checks them all.
No GL and no engine imports: numpy only. See ``src/people/README.md`` for the billboard mapping.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType

from .base import (ACCESSORIES, AGES, BEHAVIOURS, PersonInstance, Region, figure_px_height, heading_at, list_presets,
                   lod_for_px_height, load_preset, palettes, pose_at, poses, position_at, resolve_ranges, seeded_rng,
                   to_billboard, visibility_at, walk_phase_at)


def discover() -> dict[str, ModuleType]:
    found: dict[str, ModuleType] = {}
    for info in pkgutil.iter_modules(__path__):
        if info.name.startswith("_") or info.name == "base":
            continue
        mod = importlib.import_module(f"{__name__}.{info.name}")
        if hasattr(mod, "NAME") and hasattr(mod, "generate"):
            found[mod.NAME] = mod
    return dict(sorted(found.items()))


def build(kind: str, preset: str, seed: int | None = None, area: dict | None = None,
          overrides: dict | None = None) -> list[PersonInstance]:
    """Generate people of ``kind`` from a preset in ``area`` (a region dict). ``seed`` defaults to the preset's own;
    ranges in the preset are resolved with it, so one preset gives different crowds for different seeds."""
    kinds = discover()
    if kind not in kinds:
        raise ValueError(f"unknown people kind {kind!r}; have {sorted(kinds)}")
    if area is None:
        raise ValueError("build needs an area (region dict)")
    spec = load_preset(kind, preset)
    s = int(spec.get("seed", 0) if seed is None else seed)
    raw = {**spec["params"], **(overrides or {})}
    params = kinds[kind].Params.from_dict(resolve_ranges(raw, seeded_rng(s, kind, preset, "params")))
    return kinds[kind].generate(params, s, area)


__all__ = ["ACCESSORIES", "AGES", "BEHAVIOURS", "PersonInstance", "Region", "build", "discover", "figure_px_height",
           "heading_at", "list_presets", "lod_for_px_height", "load_preset", "palettes", "pose_at", "poses",
           "position_at", "resolve_ranges", "seeded_rng", "to_billboard", "visibility_at", "walk_phase_at"]
