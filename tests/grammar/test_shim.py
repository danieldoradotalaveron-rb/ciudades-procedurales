"""The engine shim: kits reach the instancer and the landmarks without editing the engine; uninstall restores everything."""
from __future__ import annotations

import numpy as np
import pytest

from src.grammar import engine_shim


@pytest.fixture()
def shim():
    engine_shim.install(force=True)
    yield
    engine_shim.uninstall()


def test_kit_landmark_and_group_resolve(shim):
    from src.architecture import instancer
    from src.architecture.landmarks import landmark_height, procgen_mesh
    m = procgen_mesh("kit", "tower/stone_keep_round", None)
    assert m.material in ("stone", "metal") and len(m.faces) > 100
    assert landmark_height({"type": "kit", "preset": "tower/stone_keep_round"}) > 30
    gen = instancer._generator("kit:industrial_plant")
    meshes = gen({"params": {"chimneys": 1}}, 3)
    assert meshes and (instancer.PRESETS / "kit:industrial_plant" / "refinery_stacks.json").exists()
    assert (instancer.PRESETS / "rubble_heap").exists()                      # the ordinary detail presets are still there
    with pytest.raises(ValueError):
        procgen_mesh("kit", "no_slash", None)


def test_other_landmark_types_untouched(shim):
    from src.architecture.landmarks import procgen_mesh
    with pytest.raises(ValueError, match="expected one of"):
        procgen_mesh("nonsense", None, None)


def test_weather_probe_without_lights(shim):
    from src.weather.common import LightProbe

    probe = LightProbe({"fires": {"large": []}, "smoke": {"wind": [0.0, 0.0]}})
    pos, rad, inten = probe.lights(1.0)
    assert pos.shape == (0, 3)
    out = probe.factor(np.zeros((4, 3)), 1.0, floor=0.1)
    assert out.shape == (4,) and np.allclose(out, 0.1)


def test_install_is_idempotent_and_reversible():
    from src.architecture import instancer, landmarks
    before = (landmarks.procgen_mesh, instancer._generator, instancer.PRESETS)
    engine_shim.install(force=True); engine_shim.install(force=True)
    assert engine_shim.installed() and landmarks.procgen_mesh is not before[0]
    engine_shim.uninstall()
    assert (landmarks.procgen_mesh, instancer._generator, instancer.PRESETS) == before and not engine_shim.installed()


def test_nothing_is_patched_when_the_engine_does_it_natively():
    need = engine_shim.needed()
    if any(need.values()):
        pytest.skip("this engine still lacks a hook: " + str(need))
    from src.architecture import instancer, landmarks
    before = (landmarks.procgen_mesh, instancer._generator, instancer.PRESETS)
    engine_shim.install()
    assert (landmarks.procgen_mesh, instancer._generator, instancer.PRESETS) == before and not engine_shim.installed()
