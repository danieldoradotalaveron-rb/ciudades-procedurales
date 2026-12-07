"""Landmarks from scene.json (GPU-free): generic procgen types land on the terrain with their material."""
from __future__ import annotations

import numpy as np
import pytest

from src.architecture.landmarks import LANDMARK_MATERIALS, build_landmarks, hero_materials
from src.core.common import load_config, terrain_height


def test_paris_tower_is_the_hero_landmark():
    c = load_config()
    assert [lm["id"] for lm in c["landmarks"]] == ["tower"] and hero_materials(c) == (8, 20)


def test_generated_landmark_sits_on_the_terrain():
    pytest.importorskip("skimage")
    c = {"landmarks": [{"id": "d", "type": "dome", "preset": "low_dome_cubic", "x": 120.0, "y": -80.0,
                        "material": "metal", "yaw_deg": 30.0, "role": "hero"}]}
    v = build_landmarks(c, {})["landmark_d"]
    assert v.shape[1] == 12 and len(v) % 3 == 0
    assert np.all(v[:, 8] == LANDMARK_MATERIALS["metal"])
    assert abs(v[:, 2].min() - float(terrain_height(120.0, -80.0))) < 1e-3
    assert hero_materials(c) == (LANDMARK_MATERIALS["metal"],)


def test_unknown_preset_is_reported():
    with pytest.raises(ValueError, match="not found"):
        build_landmarks({"landmarks": [{"id": "x", "type": "dome", "preset": "nope", "x": 0.0, "y": 0.0}]}, {})


def test_landmark_buffers_cannot_collide_with_layer_buffers():
    """A landmark called like a layer buffer (e.g. "hero", the bomber pass) gets its own namespace."""
    from src.architecture.landmarks import buffer_name
    from src.layers import REGISTRY, layer_names
    layer_names({})
    taken = {k for cls in REGISTRY.values() for k in (*cls.STATIC, *cls.DYNAMIC)}
    assert buffer_name({"id": "hero"}) not in taken and buffer_name({"id": "tower"}) == "landmark_tower"


def test_details_instancer_scatters_generator_meshes_on_visible_ground():
    from src.architecture.instancer import DETAIL_MATERIALS, build_details
    from src.architecture.city import load_features
    from src.core.common import load_config
    c = load_config()
    c["details"] = {"groups": [{"generator": "primitive_blocks", "count": 60, "depth_m": [400, 900], "on": "open",
                                "scale": [1.5, 2.5], "material": "metal_burnt", "spacing_m": 5}]}
    v = build_details(c, load_features())
    assert len(v) > 0 and set(np.unique(v[:, 8]).astype(int)) == {DETAIL_MATERIALS["metal_burnt"]}
    assert build_details(c, load_features()).tobytes() == v.tobytes()          # deterministic
