"""Detail generators: pure, deterministic world details (rubble, wrecks, fallen cables...) as meshes or instances.

Contract of a generator module ``src/details/<name>.py`` (discovered automatically, nothing to register):

    NAME: str                       the generator id, equal to the module name and to presets/details/<NAME>/
    Params                          a frozen dataclass with ``from_dict(d)`` (ValueError with a clear message on bad
                                    input; unknown keys rejected, keys starting with ``_`` ignored)
    generate(params, seed, lod="near") -> Mesh | list[Mesh] | list[Instance]
        * metres, Z up, origin at the centre of the footprint, lowest point at z = 0
        * ``lod`` is "near" (detailed) or "far" (simplified, fewer triangles/instances)
        * deterministic: the same (params, seed, lod) gives the same output; all randomness from ``seeded_rng``
        * a multi-material detail returns one Mesh per material (``base.group_by_material``)

Presets live in ``presets/details/<NAME>/<preset>.json``:

    {"_sources": [...], "_notes": "what is data and what is convention", "_expected": {"size_m": [sx, sy, sz]},
     "seed": 0, "params": {...}}

``params`` may contain ``{"range": [lo, hi]}`` / ``{"choice": [...]}`` leaves: ``build(name, preset, seed)`` resolves
them with the seed, so one preset gives different details for different seeds. At least three presets per generator;
``tests/details/test_contract.py`` checks every generator and every preset automatically.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType
from typing import Any

from .base import (Instance, LODS, list_presets, load_preset, output_bounds, resolve_ranges, seeded_rng)


def discover() -> dict[str, ModuleType]:
    found: dict[str, ModuleType] = {}
    for info in pkgutil.iter_modules(__path__):
        if info.name.startswith("_") or info.name == "base":
            continue
        mod = importlib.import_module(f"{__name__}.{info.name}")
        if hasattr(mod, "NAME") and hasattr(mod, "generate"):
            found[mod.NAME] = mod
    return dict(sorted(found.items()))


def build(name: str, preset: str, seed: int | None = None, lod: str = "near", overrides: dict | None = None) -> Any:
    """Generate a detail from a preset. ``seed`` defaults to the preset's own; ranges are resolved with it."""
    gens = discover()
    if name not in gens:
        raise ValueError(f"unknown detail generator {name!r}; have {sorted(gens)}")
    if lod not in LODS:
        raise ValueError(f"lod must be one of {LODS}")
    spec = load_preset(name, preset)
    s = int(spec.get("seed", 0) if seed is None else seed)
    raw = {**spec["params"], **(overrides or {})}
    params = gens[name].Params.from_dict(resolve_ranges(raw, seeded_rng(s, name, preset, "params")))
    return gens[name].generate(params, s, lod)


__all__ = ["Instance", "LODS", "build", "discover", "list_presets", "load_preset", "output_bounds", "resolve_ranges",
           "seeded_rng"]
