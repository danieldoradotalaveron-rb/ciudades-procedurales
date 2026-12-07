"""A22: effects emit timeline events, lights, camera kicks and sounds (GPU-free)."""
from __future__ import annotations

import numpy as np

import src.effects.tremor.effect as tremor
from src.architecture.city import load_features
from src.core.common import camera_state, load_config
from src.rendering.effects_runtime import EffectsRuntime
from src.timeline import timeline

SHAKE = {"id": "shake", "use": "tremor", "target": {"buildings": {"near": {"event": "blast_1"}, "radius_m": 150, "max": 1}},
         "window": {"at_event": "blast_1", "plus_s": 0.2, "dur_s": 2.0}, "params": {"amp_m": 2.0, "hz": 5.0}}


def _cfg(*effects):
    c = load_config()
    c["effects"] = [dict(e) for e in effects]
    return c


def test_emitted_events_join_the_timeline():
    c = _cfg({**SHAKE, "emits": [{"type": "flash", "plus_s": 0.1, "dur_s": 0.3, "amp": 0.2}]})
    ev = timeline(c)["shake.0"]
    assert ev["type"] == "flash" and abs(ev["t_s"] - (8.6 + 0.2 + 0.1)) < 1e-6 and "at" in ev
    assert len(timeline(_cfg(SHAKE)).entries) == len(timeline(load_config()).entries)


def test_camera_kick_only_inside_the_window():
    base, c = load_config(), _cfg(SHAKE)
    t_in, t_out = (8.6 + 0.2 + 0.7) / 15.0, 3.0 / 15.0
    assert np.array_equal(camera_state(c, t_out)["pos"], camera_state(base, t_out)["pos"])
    assert not np.array_equal(camera_state(c, t_in)["pos"], camera_state(base, t_in)["pos"])
    off = _cfg({**SHAKE, "camera_kick": 0.0})
    assert np.array_equal(camera_state(off, t_in)["pos"], camera_state(base, t_in)["pos"])


def test_lights_and_sound(monkeypatch):
    monkeypatch.setattr(tremor, "lights", lambda ph, env, regions, params, lt: [(*regions[0][:2], 20.0, 40.0, 2.0, 1.0, 0.5)],
                        raising=False)
    rt = EffectsRuntime(_cfg(SHAKE), load_features())
    pos, col = rt.lights(8.6 + 0.2 + 1.0)
    assert pos.shape == (1, 4) and col.shape == (1, 4) and rt.lights(3.0)[0].shape == (0, 4)
    from src.audio.space import Scene
    st = rt.audio(Scene(rt.cfg), np.random.default_rng(1), 48000 * 15, 48000)
    assert st.shape == (48000 * 15, 2) and np.abs(st).max() > 0


def test_the_audio_mix_still_adds_the_effects_stem():
    """Guard for merges: a rebase of src/audio/synth.py once dropped the effects stem silently (perf/parallel)."""
    import inspect
    import src.audio.synth as synth
    src = inspect.getsource(synth)
    assert "has_effects(cfg)" in src and "EffectsRuntime(" in src and ".audio(" in src and '"effects"' in src
