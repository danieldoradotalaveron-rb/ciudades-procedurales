"""A13: the atmosphere stack turns into volumetric-pass uniforms (GPU-free)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from src.core.common import load_config
from src.rendering.atmosphere_stack import KINDS, MAX_LAYERS, stack_uniforms


def _cfg(stack):
    c = load_config()
    c["atmosphere"]["stack"] = stack
    return c


def test_every_preset_stack_is_accepted():
    for f in sorted(Path("presets/atmospheres").glob("*.json")):
        st = json.loads(f.read_text()).get("stack", [])
        u = stack_uniforms(_cfg(st))
        assert u["u_nAtm"] == min(len(st), MAX_LAYERS) and u["u_atmA"].shape == (MAX_LAYERS, 4), f.name


def test_density_means_opacity_over_the_slice_and_layers_sort_by_depth():
    u = stack_uniforms(_cfg([{"kind": "haze", "depth_m": [1000, 3000], "density": 1.0},
                             {"kind": "low_fog", "depth_m": [0, 200], "density": 0.5, "height_m": 4}]))
    a0, a1 = u["u_atmA"][0], u["u_atmA"][1]
    assert a0[0] == KINDS["low_fog"] and a1[0] == KINDS["haze"]
    assert math.isclose(1 - math.exp(-a1[3] * 2000.0), 0.85, rel_tol=1e-5)
    assert u["u_atmC"][0][3] == 4


def test_particle_motion_and_density_reach_the_shader():
    u = stack_uniforms(_cfg([{"kind": "ash", "depth_m": [0, 300], "density": 0.5, "fall_mps": 0.77, "drift_mps": 0.2}]))
    assert np.allclose(u["u_atmD"][0], [0.0, -0.77, 0.2, 0.5])


def test_no_stack_no_layers_and_bad_input_fails():
    assert stack_uniforms(load_config())["u_nAtm"] == 0
    with pytest.raises(ValueError):
        stack_uniforms(_cfg([{"kind": "plasma", "depth_m": [0, 1]}]))
