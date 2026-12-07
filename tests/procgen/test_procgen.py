from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("skimage")

from src.procgen import (
    CibelesParameters,
    Mesh,
    available_regions,
    building_recipe,
    cibeles_sdf,
    generate_building,
    generate_cibeles,
)

ROOT = Path(__file__).resolve().parents[2]
MADRID = ROOT / "presets/regions/madrid.json"
PARIS = ROOT / "presets/regions/paris.json"


@pytest.fixture(scope="module")
def cibeles_low() -> Mesh:
    return generate_cibeles(grid_size=(48, 48, 32))


def assert_mesh_contract(mesh: Mesh) -> None:
    assert mesh.positions.dtype == np.float32
    assert mesh.normals.dtype == np.float32
    assert mesh.faces.dtype == np.int32
    assert mesh.positions.ndim == 2 and mesh.positions.shape[1] == 3
    assert mesh.normals.shape == mesh.positions.shape
    assert mesh.faces.ndim == 2 and mesh.faces.shape[1] == 3
    assert mesh.faces.min() >= 0
    assert mesh.faces.max() < len(mesh.positions)
    assert np.isfinite(mesh.positions).all()
    assert np.isfinite(mesh.normals).all()
    assert isinstance(mesh.material, str) and mesh.material


def test_cibeles_mesh_contract_and_unit_normals(cibeles_low: Mesh) -> None:
    assert_mesh_contract(cibeles_low)
    lengths = np.linalg.norm(cibeles_low.normals, axis=1)
    np.testing.assert_allclose(lengths, 1.0, atol=2e-5)


def test_cibeles_base_scale_and_recognizable_landmarks(cibeles_low: Mesh) -> None:
    lower, upper = cibeles_low.bounds
    assert lower[2] == pytest.approx(0.0, abs=1e-7)
    assert 20.0 < upper[0] - lower[0] < 22.0
    assert 20.0 < upper[1] - lower[1] < 22.0
    assert 4.5 < upper[2] < 5.8

    landmarks = np.array(
        [
            [10.15, 0.0, 0.42],  # granite rim
            [0.0, -2.05, 4.68],  # goddess head
            [-1.12, 3.20, 1.27],  # left lion
            [1.12, 3.20, 1.27],  # right lion
        ]
    )
    assert np.all(cibeles_sdf(landmarks) < 0.0)
    assert cibeles_sdf(np.array([[0.0, 0.0, 8.0]]))[0] > 0.0


def test_cibeles_generation_is_deterministic() -> None:
    first = generate_cibeles(grid_size=(40, 40, 28))
    second = generate_cibeles(grid_size=(40, 40, 28))
    np.testing.assert_array_equal(first.positions, second.positions)
    np.testing.assert_array_equal(first.normals, second.normals)
    np.testing.assert_array_equal(first.faces, second.faces)


def test_cibeles_scale_parameter() -> None:
    full = generate_cibeles(grid_size=(40, 40, 28))
    half = generate_cibeles(CibelesParameters(scale=0.5), grid_size=(40, 40, 28))
    full_size = full.bounds[1] - full.bounds[0]
    half_size = half.bounds[1] - half.bounds[0]
    np.testing.assert_allclose(half_size, full_size * 0.5, rtol=0.03, atol=0.03)
    assert half.bounds[0][2] == pytest.approx(0.0, abs=1e-7)


def test_regional_recipe_is_deterministic_and_bounded() -> None:
    assert available_regions()[0] == "generic"
    for region in ("generic", "madrid", "paris"):
        first = building_recipe(region, seed=27)
        second = building_recipe(region, seed=27)
        assert first == second
        assert first.floors >= 2
        assert first.roof_type in {"flat", "gable", "hip", "mansard"}

    roof_rules = {building_recipe("generic", seed=seed).roof_type for seed in range(64)}
    assert roof_rules == {"flat", "gable", "hip", "mansard"}


@pytest.mark.parametrize("region", ["generic", str(MADRID), str(PARIS)])
def test_building_grammar_meshes_have_base_and_roof(region: str) -> None:
    recipe = building_recipe(region, floors=5, seed=11)
    mesh = generate_building(20.0, 14.0, region=region, floors=5, seed=11)
    assert_mesh_contract(mesh)
    lower, upper = mesh.bounds
    assert lower[2] == pytest.approx(0.0)
    assert upper[2] > recipe.wall_height_m
    assert mesh.material == recipe.material


def test_building_grammar_is_deterministic() -> None:
    first = generate_building(17.0, 11.0, region=MADRID, seed=91)
    second = generate_building(17.0, 11.0, region=MADRID, seed=91)
    np.testing.assert_array_equal(first.positions, second.positions)
    np.testing.assert_array_equal(first.faces, second.faces)


def test_grammar_rejects_unknown_region() -> None:
    with pytest.raises(ValueError, match="unknown region"):
        generate_building(12.0, 10.0, region="atlantis")
