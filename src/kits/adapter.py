"""How kits reach the rest of the engine without touching it.

* instancer (A10, ``scene.json::details.groups``): a group with ``"generator": "kit:<name>"`` should resolve through
  ``instancer_generate`` / ``instancer_preset`` (same contract as ``src/details/<g>.py::generate(params, seed)``).
  Until the instancer routes the ``kit:`` prefix (request G->A in BLOQUE_FINAL.md) the same group works by listing the
  kit through ``details_shim`` below, which is a plain-function view of the contract.
* landmarks: ``landmark_mesh`` returns ONE ``Mesh`` (the landmark contract of ``src/architecture/landmarks.py``), with the
  dominant material as "stone" or "metal".
* catalogue: ``catalog_entries`` lists every kit preset with its tags (footprint size, style, interior, state).
"""
from __future__ import annotations

from .base import build, discover, list_presets, load_preset


def parse_generator(name: str) -> str:
    if not name.startswith("kit:"):
        raise ValueError(f"not a kit generator: {name!r}")
    kit = name[4:]
    if kit not in discover():
        raise ValueError(f"unknown kit {kit!r}; have {sorted(discover())}")
    return kit


def instancer_generate(name: str, params, seed: int, lod: str = "near"):
    """``generate(params, seed)`` of the instancer for ``"kit:<name>"``: returns ``list[Mesh]``."""
    return discover()[parse_generator(name)].generate(params, seed, lod)


def instancer_preset(name: str, preset: str) -> dict:
    return load_preset(parse_generator(name), preset)


def landmark_mesh(kit: str, preset: str | None = None, params: dict | None = None, lod: dict | None = None,
                  seed: int = 1, state: float | None = None):
    """A single Mesh (metres, Z up, origin at the base centre) for ``scene.json::landmarks[]`` entries of type ``kit``."""
    from src.procgen.mesh import merge_meshes
    res = build(kit, preset, seed, state, "far" if (lod or {}).get("grid_step_m", 1.2) > 2.0 else "near", params)
    count = {}
    for m in res.all_meshes():
        count[m.material] = count.get(m.material, 0) + len(m.faces)
    mat = "metal" if max(count, key=count.get).startswith("metal") else "stone"
    return merge_meshes(res.all_meshes(), material=mat)


def catalog_entries() -> list[dict]:
    out = []
    for kit in discover():
        for preset in list_presets(kit):
            doc = load_preset(kit, preset)
            res = build(kit, preset, 1, None, "far")
            out.append({"kind": "kit", "id": f"{kit}/{preset}", "kit": kit, "preset": preset, "description": doc.get("_description", ""),
                        "tags": doc.get("_tags", []) + res.tags.get("style", []), "interior": res.tags["interior"],
                        "height_m": res.tags["height_m"], "scale_m": res.tags["scale_m"], "state": res.state})
    return out
