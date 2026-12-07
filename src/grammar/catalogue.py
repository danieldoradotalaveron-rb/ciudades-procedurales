"""What the library can draw today, read from the registries and ``presets/`` (never hard-coded)."""
from __future__ import annotations

import functools
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRESETS = ROOT / "presets"
# landmark types that are not procgen generators
EXTRA_LANDMARK_TYPES = ("eiffel", "osm_extrude")


def _stems(sub: str) -> set[str]:
    return {p.stem for p in (PRESETS / sub).glob("*.json") if not p.stem.startswith("_")}


@functools.lru_cache(maxsize=1)
def catalogue() -> dict[str, set[str]]:
    from src import details, events_lib, layers, modules, people, planes_lib
    from src.layers import builtin  # noqa: F401  (registers the built-in layers)
    mods = modules.catalogue()
    kits = {p.name for p in (PRESETS / "kits").iterdir() if p.is_dir()} if (PRESETS / "kits").is_dir() else set()
    landmark_dirs = {p.name for p in (PRESETS / "landmarks").iterdir() if p.is_dir()}
    return {
        "look": _stems("looks"),
        "atmosphere": _stems("atmospheres"),
        "region": _stems("regions"),
        "event": set(events_lib.names()),
        "detail": set(details.discover()),
        "people": set(people.discover()),
        "plane": set(planes_lib.recipe_names()),
        "rig": {m["name"] for m in mods if m["slot"] == "camera.rig"},
        "layer": set(layers.REGISTRY),
        "kit": kits,
        "landmark": landmark_dirs | kits | set(EXTRA_LANDMARK_TYPES),
        "render": {"pixel", "mono", "halftone", "plain"},     # pixel_art.style kinds (A): pixel, smooth (= plain), mono, halftone
    }


def reset_cache() -> None:
    catalogue.cache_clear()
