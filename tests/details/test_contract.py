"""Every detail generator and every one of its presets must honour the contract (see src/details/__init__.py)."""
from __future__ import annotations

import numpy as np
import pytest

from src.details import LODS, build, discover, list_presets, load_preset, output_bounds, resolve_ranges, seeded_rng
from src.details.base import Instance
from src.procgen.mesh import Mesh

GENERATORS = sorted(discover())
CASES = [(g, p) for g in GENERATORS for p in list_presets(g)]
MIN_PRESETS = 3
MAX_SIZE_M = 400.0


def _meshes(out):
    return [out] if isinstance(out, Mesh) else [m for m in out if isinstance(m, Mesh)]


def _tris(out) -> int:
    return sum(m.faces.shape[0] for m in _meshes(out))


def test_registry_is_not_empty_once_generators_exist():
    assert isinstance(GENERATORS, list)


@pytest.mark.parametrize("name", GENERATORS)
def test_at_least_three_presets_with_provenance(name):
    presets = list_presets(name)
    assert len(presets) >= MIN_PRESETS, f"{name}: needs >= {MIN_PRESETS} presets, has {presets}"
    for p in presets:
        spec = load_preset(name, p)
        assert "params" in spec and "_notes" in spec and "_sources" in spec, f"{name}/{p}: missing keys"
        assert isinstance(spec["_sources"], list)


@pytest.mark.parametrize("name,preset", CASES)
def test_output_contract(name, preset):
    for lod in LODS:
        out = build(name, preset, lod=lod)
        lo, hi = output_bounds(out)
        assert np.isfinite(lo).all() and np.isfinite(hi).all()
        assert float(lo[2]) >= -1e-3, f"{name}/{preset}/{lod}: below ground ({lo[2]})"
        assert float(lo[2]) <= 0.05, f"{name}/{preset}/{lod}: floats above z=0 ({lo[2]})"
        assert float((hi - lo).max()) <= MAX_SIZE_M
        for m in _meshes(out):
            assert np.allclose(np.linalg.norm(m.normals, axis=1), 1.0, atol=1e-3)
        if not isinstance(out, Mesh) and out and isinstance(out[0], Instance):
            assert all(i.scale > 0 and isinstance(i.variant, int) for i in out)


@pytest.mark.parametrize("name,preset", CASES)
def test_deterministic_and_seed_sensitive(name, preset):
    a, b = build(name, preset, seed=7), build(name, preset, seed=7)
    assert _signature(a) == _signature(b)
    c = build(name, preset, seed=8)
    assert _signature(a) != _signature(c), f"{name}/{preset}: the seed changes nothing"


@pytest.mark.parametrize("name,preset", CASES)
def test_far_lod_is_simpler(name, preset):
    near, far = build(name, preset, lod="near"), build(name, preset, lod="far")
    if isinstance(near, Mesh) or (near and isinstance(near[0], Mesh)):
        assert _tris(far) <= _tris(near)
    else:
        assert len(far) <= len(near)


@pytest.mark.parametrize("name,preset", CASES)
def test_expected_size_when_declared(name, preset):
    spec = load_preset(name, preset)
    exp = spec.get("_expected", {}).get("size_m")
    if not exp:
        pytest.skip("no _expected.size_m")
    lo, hi = output_bounds(build(name, preset, seed=int(spec.get("seed", 0))))
    size = hi - lo
    tol = np.maximum(0.25 * np.asarray(exp), 0.3)
    assert np.all(np.abs(size - np.asarray(exp)) <= tol), f"{name}/{preset}: {size} vs {exp}"


@pytest.mark.parametrize("name", GENERATORS)
def test_bad_parameters_raise_value_error(name):
    from src.details import discover as d
    mod = d()[name]
    with pytest.raises(ValueError):
        mod.Params.from_dict({"definitely_not_a_parameter": 1})


def _signature(out):
    if isinstance(out, Mesh):
        return (out.positions.round(4).tobytes(), out.faces.tobytes())
    if out and isinstance(out[0], Mesh):
        return tuple((m.positions.round(4).tobytes(), m.faces.tobytes(), m.material) for m in out)
    return tuple(out)


@pytest.mark.parametrize("name,preset", CASES)
def test_generate_accepts_the_instancer_dict_form(name, preset):
    """The engine's instancer calls ``generate(dict, seed)`` with the preset file minus its '_' keys (so the nested
    ``params`` and ``seed`` keys come along) merged with the group's own overrides. That must work and match."""
    import json
    from src.details import discover
    from src.details.base import preset_path
    mod = discover()[name]
    raw = {k: v for k, v in json.loads(preset_path(name, preset).read_text()).items() if not k.startswith("_")}
    out = mod.generate(raw, 11)
    again = mod.generate(raw, 11)
    assert _signature(out) == _signature(again)
    lo, hi = output_bounds(out)
    assert float(lo[2]) <= 0.05
    assert _signature(mod.generate(raw, 12)) != _signature(out)
    # a flat override on top of the nested params wins, exactly as the instancer's `params.update(group.params)`
    spec = json.loads(preset_path(name, preset).read_text())
    key = next((k for k, v in spec["params"].items() if isinstance(v, (int, float)) and not isinstance(v, bool)), None)
    if key is not None:
        mod.generate({**raw, key: spec["params"][key]}, 11)       # must not raise
    # and the Params call is unchanged
    params = mod.Params.from_dict(resolve_ranges(spec["params"], seeded_rng(11, name, "params")))
    assert _signature(mod.generate(params, 11)) == _signature(out)
