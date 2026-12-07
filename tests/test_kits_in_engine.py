"""GRAMÁTICA's recursive kits reach the engine: landmark type "kit" and instancer generator "kit:<name>"."""
from __future__ import annotations

import numpy as np

from src.architecture.instancer import _generator
from src.architecture.landmarks import PROCGEN_TYPES, procgen_mesh
from src.kits.adapter import instancer_preset
from src.kits.base import list_presets


def test_landmark_kit_builds_a_mesh_and_state_changes_it():
    p = "cathedral/" + list_presets("cathedral")[0]
    a, b = procgen_mesh("kit", p, {"state": 0.0}, None), procgen_mesh("kit", p, {"state": 0.8}, None)
    assert "kit" in PROCGEN_TYPES and len(a.faces) > 100 and a.material in ("stone", "metal")
    assert len(a.faces) != len(b.faces) or not np.allclose(np.asarray(a.positions).max(0), np.asarray(b.positions).max(0))


def test_instancer_routes_kit_generators():
    pr = list_presets("ruin_field")[0]
    params = {k: v for k, v in instancer_preset("kit:ruin_field", pr).items() if not k.startswith("_")}
    meshes = _generator("kit:ruin_field")(params, 3)
    assert len(meshes) >= 1 and len(meshes[0].faces) > 10
