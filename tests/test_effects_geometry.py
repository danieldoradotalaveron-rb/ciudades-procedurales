"""A21: the geometry path of the effects runtime (GPU-free)."""
from __future__ import annotations

import numpy as np

from src.architecture.city import load_features
from src.core.common import load_config
from src.rendering.effects_runtime import EffectsRuntime, effect_types, vertex_code


def _rt(**extra):
    c = load_config()
    c["effects"] = [{"id": "fall", "use": "collapse", "target": {"buildings": {"near": {"event": "blast_1"}, "radius_m": 150, "max": 2}},
                     "window": {"at_event": "blast_1", "dur_s": 4.0}, "seed": 3, **extra}]
    return EffectsRuntime(c, load_features())


def test_geometry_effect_is_discovered_and_hides_by_seed():
    assert "collapse" in effect_types() and "bool effects_hidden(float seed, int mat)" in vertex_code()
    rt = _rt()
    assert rt.has_geometry
    assert len(rt.geometry(1.0)) == 0 and rt.hidden(1.0) == [] and rt.uniforms(1.0)["u_fxHideN"] == 0
    hid = rt.hidden(8.6 + 0.1)
    assert 1 <= len(hid) <= 2 and rt.uniforms(8.7)["u_fxHideN"] == len(hid)


def test_pieces_start_in_place_fall_and_persist():
    rt = _rt()
    v0, v1, v2 = rt.geometry(8.6), rt.geometry(8.6 + 4.0), rt.geometry(14.9)
    assert v0.shape[1] == 12 and len(v0) == len(v1) > 0 and len(v0) % 36 == 0
    assert v1[:, 2].max() < v0[:, 2].max()                       # it came down
    assert np.array_equal(v1, v2)                                 # and stays as rubble after the window
    assert not np.isin(v0[:, 9], rt.hidden(8.7)).any()           # pieces never carry a hidden building's seed
    assert np.array_equal(_rt().geometry(10.0), rt.geometry(10.0))   # deterministic


def test_persist_false_clears_after_the_window():
    rt = _rt(persist=False)
    assert len(rt.geometry(8.6 + 4.5)) == 0 and rt.hidden(8.6 + 4.5) == []
