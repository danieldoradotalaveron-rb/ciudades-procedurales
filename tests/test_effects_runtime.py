"""A18-A20: the effects runtime and its shader / post hooks (GPU-free)."""
from __future__ import annotations

import numpy as np

from src.architecture.city import load_features
from src.core.common import load_config
from src.rendering.effects_runtime import MAX_SLOTS, EffectsRuntime, effect_types, envelope, surface_code, vertex_code


def _cfg(effects):
    c = load_config()
    c["effects"] = effects
    return c


def test_reference_effect_is_discovered_and_spliced():
    assert "tremor" in effect_types()
    assert "void effect_tremor_vertex(" in vertex_code() and "effects_vertex(inout vec3 P" in vertex_code()
    assert "effect_tremor_surface(" in surface_code()


def test_windows_anchor_to_events_and_pack_uniforms():
    rt = EffectsRuntime(_cfg([{"id": "a", "use": "tremor", "target": {"landmark": "tower"},
                               "window": {"at_event": "blast_1", "plus_s": 0.5, "dur_s": 2.0}, "envelope": "linear",
                               "params": {"amp_m": 2.0, "hz": 5.0, "dust": 0.3}},
                              {"id": "b", "use": "tremor", "target": {"buildings": {"near": {"event": "blast_1"}, "radius_m": 120, "max": 3}},
                               "window": {"t_s": 1.0, "dur_s": 1.0}}]), load_features())
    assert rt.uniforms(5.0)["u_fxN"] == 0
    u = rt.uniforms(8.6 + 0.5 + 1.0)                          # halfway through effect a
    assert u["u_fxN"] == 1 and abs(u["u_fxPhase"][0][0] - 0.5) < 1e-6 and abs(u["u_fxPhase"][0][1] - 0.5) < 1e-6
    assert np.allclose(u["u_fxA"][0][:3], [2.0, 5.0, 0.3]) and u["u_fxRegion"][0][2] > 10    # the tower's footprint
    ub = rt.uniforms(1.5)
    assert 1 <= ub["u_fxN"] <= 3 and ub["u_fxType"].shape == (MAX_SLOTS,)


def test_envelopes():
    assert envelope("linear", 0.25) == 0.25 and envelope("ramp_hold", 0.5) == 1.0 and envelope("decay", 0.0) == 1.0
    assert envelope("unknown_name", 0.3) == 1.0


def test_post_hook_masks_the_target_only():
    rt = EffectsRuntime(_cfg([{"id": "a", "use": "tremor", "target": {"screen": True}, "window": {"t_s": 0.0, "dur_s": 15.0},
                               "params": {"block_px": 4}}]), load_features())
    img = (np.arange(64 * 32 * 3) % 251).astype(np.uint8).reshape(64, 32, 3)
    out = rt.post(img, {"gbuf": [None, None, np.ones((64, 32, 4), np.float32)]}, 3.0)
    assert out.shape == img.shape and not np.array_equal(out, img)
