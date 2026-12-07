"""A15: library people as billboards (GPU-free)."""
from __future__ import annotations

import numpy as np

from src.architecture.city import load_features
from src.core.common import load_config
from src.crowds.library_people import PERSON_MAT, LibraryPeople, palette_table
from src.layers import layer_names
from src.layers.shader_hooks import people_palette_code
from src.pipeline.classes import LUT, CLASS_ID

SQ = {"polygon": [[0, 0], [30, 0], [30, 30], [0, 30]]}


def _cfg(groups):
    c = load_config()
    c["people"] = {"groups": groups}
    return c


def test_groups_build_deterministically_with_clothing_from_the_palettes():
    c = _cfg([{"kind": "lantern_bearers", "preset": "dense_candlelight", "seed": 5, "count": 20, "region": SQ},
              {"kind": "exodus", "preset": "night_trek", "seed": 3, "count": 12, "region": SQ}])
    a, b = LibraryPeople(c, load_features()), LibraryPeople(c, load_features())
    assert a.n == 32
    va, vb = a.vertices(4.0, np.array([1.0, 0, 0]), np.array([0, 1.0, 0])), b.vertices(4.0, np.array([1.0, 0, 0]), np.array([0, 1.0, 0]))
    assert np.array_equal(va, vb) and va.shape[1] == 12
    assert (va[:, 8] == PERSON_MAT).sum() % 6 == 0 and (va[:, 8] == 10).any()      # people and lantern flames
    _, table = palette_table()
    assert len(np.unique(a.cols)) > 3 and a.cols.max() < len(table) <= 128            # real palette rows, not all 0
    pos, col = a.lights(4.0, np.array([0.0, 0.0, 10.0]))
    assert 0 < len(pos) <= 24 and col.shape == (len(pos), 4)


def test_motion_loops():
    c = _cfg([{"kind": "exodus", "preset": "night_trek", "seed": 3, "count": 12, "region": SQ}])
    p = LibraryPeople(c, load_features())
    r, f = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])
    assert np.allclose(p.vertices(0.0, r, f), p.vertices(15.0, r, f), atol=1e-3)


def test_layer_opts_in_by_block_and_classes():
    assert "people" not in layer_names(load_config())
    assert "people" in layer_names(_cfg([{"kind": "exodus", "preset": "night_trek", "region": SQ}]))
    assert LUT[PERSON_MAT] == CLASS_ID["people"]
    assert people_palette_code().startswith("const vec3 PPL_PAL[128]")
