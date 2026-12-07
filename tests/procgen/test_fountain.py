from __future__ import annotations

import json

import numpy as np
import pytest

pytest.importorskip("skimage")

from src.procgen import Mesh
from src.procgen.fountain import (
    PRESET_DIR,
    FountainParams,
    fountain_sdf,
    generate_fountain,
    list_presets,
    load_preset,
)

GRID = (64, 64, 40)
PRESETS = ("cibeles", "obelisk_basin", "three_tier")


@pytest.fixture(scope="module")
def meshes() -> dict[str, Mesh]:
    return {n: generate_fountain(load_preset(n), grid_size=GRID) for n in PRESETS}


def test_three_presets_exist() -> None:
    assert set(PRESETS) <= set(list_presets())


@pytest.mark.parametrize("name", PRESETS)
def test_mesh_contract(meshes, name) -> None:
    m = meshes[name]
    assert m.positions.dtype == np.float32 and m.normals.dtype == np.float32
    assert m.faces.dtype == np.int32
    assert m.normals.shape == m.positions.shape and m.faces.shape[1] == 3
    assert m.faces.min() >= 0 and m.faces.max() < len(m.positions)
    assert np.isfinite(m.positions).all() and np.isfinite(m.normals).all()
    np.testing.assert_allclose(np.linalg.norm(m.normals, axis=1), 1.0, atol=2e-5)
    assert m.material


@pytest.mark.parametrize("name", PRESETS)
def test_base_at_zero(meshes, name) -> None:
    assert meshes[name].bounds[0][2] == pytest.approx(0.0, abs=1e-7)


@pytest.mark.parametrize("name", PRESETS)
def test_preset_expected_size(meshes, name) -> None:
    data = json.loads((PRESET_DIR / f"{name}.json").read_text())
    assert data["_sources"] and data["_notes"]
    exp = data["_expected"]
    lo, hi = meshes[name].bounds
    # tolerance: 5 % or one grid step of the extent, whichever is larger
    step = max(hi[2] - lo[2], exp["width_m"]) / min(GRID)
    assert abs((hi[2] - lo[2]) - exp["height_m"]) <= max(0.05 * exp["height_m"], step)
    for axis in (0, 1):
        assert abs((hi[axis] - lo[axis]) - exp["width_m"]) <= max(0.05 * exp["width_m"], step)


@pytest.mark.parametrize("name", PRESETS)
def test_deterministic(name) -> None:
    a = generate_fountain(load_preset(name), grid_size=(40, 40, 28))
    b = generate_fountain(load_preset(name), grid_size=(40, 40, 28))
    np.testing.assert_array_equal(a.positions, b.positions)
    np.testing.assert_array_equal(a.faces, b.faces)


def test_sdf_solid_where_expected() -> None:
    p = load_preset("three_tier")
    assert fountain_sdf(np.array([[0.0, 0.0, 7.3]]), p)[0] < 0  # finial
    assert fountain_sdf(np.array([[0.0, 0.0, 12.0]]), p)[0] > 0


def test_yaw_rotates_body() -> None:
    d = {"basin": {"diameter_m": 10}, "bodies": [
        {"shape": "rounded_box", "size": [2.0, 0.3, 0.3], "position": [0, 0, 1], "yaw_deg": 90}]}
    p = FountainParams.from_dict(d)
    assert fountain_sdf(np.array([[0.0, 1.8, 1.0]]), p)[0] < 0
    assert fountain_sdf(np.array([[1.8, 0.0, 1.0]]), p)[0] > 0


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["bodies"][0].update(shape="cone"),
        lambda d: d["bodies"][0].update(size=[1.0]),
        lambda d: d["bodies"][0].update(size=[1.0, -1.0, 1.0]),
        lambda d: d["basin"].update(diameter_m=-3),
        lambda d: d["basin"].update(rim_m=9),
        lambda d: d.update(tiers=[{"radius_m": 0, "height_m": 1}]),
        lambda d: d.update(material=""),
        lambda d: d.update(scale=0),
        lambda d: d.update(bodies=[], tiers=[]),
    ],
)
def test_invalid_params_raise(mutate) -> None:
    d = {"basin": {"diameter_m": 10}, "bodies": [{"shape": "ellipsoid", "size": [1, 1, 1]}]}
    mutate(d)
    with pytest.raises(ValueError):
        FountainParams.from_dict(d)


def test_unknown_preset_and_small_grid() -> None:
    with pytest.raises(ValueError):
        load_preset("nope")
    with pytest.raises(ValueError):
        generate_fountain(load_preset("cibeles"), grid_size=(8, 8, 8))
