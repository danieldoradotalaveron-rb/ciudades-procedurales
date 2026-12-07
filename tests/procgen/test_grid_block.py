from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from src.procgen import GridBlockParameters, grid_block, grid_block_parcels

ROOT = Path(__file__).resolve().parents[2]
PRESETS = json.loads((Path(__file__).parent / "data/grid_block_presets.json").read_text())


def preset(name: str) -> GridBlockParameters:
    data = {k: v for k, v in PRESETS[name].items() if not k.startswith("_")}
    for key in ("block_size_m", "parcel_frontage_m", "floors"):
        if key in data:
            data[key] = tuple(data[key])
    return GridBlockParameters(**data)


def profile_params(seed: int = 0) -> GridBlockParameters:
    profile = json.loads((ROOT / "presets/regions/barcelona.json").read_text())
    return GridBlockParameters.from_profile(profile, seed=seed)


def assert_mesh_contract(mesh) -> None:
    assert mesh.positions.dtype == np.float32 and mesh.normals.dtype == np.float32
    assert mesh.faces.dtype == np.int32
    assert mesh.positions.ndim == 2 and mesh.positions.shape[1] == 3
    assert mesh.normals.shape == mesh.positions.shape
    assert mesh.faces.ndim == 2 and mesh.faces.shape[1] == 3
    assert 0 <= mesh.faces.min() and mesh.faces.max() < len(mesh.positions)
    assert np.isfinite(mesh.positions).all() and np.isfinite(mesh.normals).all()
    assert isinstance(mesh.material, str) and mesh.material
    np.testing.assert_allclose(np.linalg.norm(mesh.normals, axis=1), 1.0, atol=2e-5)


def max_height(p: GridBlockParameters) -> float:
    return p.ground_floor_height_m + (p.floors[1] - 1) * p.floor_height_m + p.parapet_m


def test_profile_chamfered_courtyard_block():
    p = profile_params()
    assert p.chamfer_length_m > 0 and p.has_courtyard and p.courtyard_built_fraction > 0
    mesh = grid_block(p)
    assert_mesh_contract(mesh)
    lo, hi = mesh.bounds
    assert lo[2] == pytest.approx(0.0)
    assert hi[2] <= max_height(p) + 1e-5
    side = p.block_size_m[0]
    assert hi[0] - lo[0] == pytest.approx(side, abs=1e-3)
    assert hi[1] - lo[1] == pytest.approx(side, abs=1e-3)
    top = mesh.positions[mesh.positions[:, 2] > 0][:, :2]
    corner = np.array([side / 2, side / 2])
    leg = p.chamfer_length_m / np.sqrt(2.0)
    # The bounding-square corner is cut off: nearest vertex is the chamfer end.
    assert np.linalg.norm(top - corner, axis=1).min() == pytest.approx(leg, abs=1e-3)
    parcels = grid_block_parcels(p)
    assert len({q.floors for q in parcels}) > 1
    assert {q.floors for q in parcels} <= set(range(p.floors[0], p.floors[1] + 1))
    assert all(_ccw_area(q.footprint) > 0 for q in parcels)


def _ccw_area(poly: np.ndarray) -> float:
    x, y = poly.T
    return float(0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def test_profile_ground_built_fraction_matches_profile():
    p = profile_params()
    ring = sum(_ccw_area(q.footprint) for q in grid_block_parcels(p))
    infill = p.courtyard_built_fraction * (
        p.block_size_m[0] - 2 * p.buildable_depth_m
    ) ** 2  # approx: octagonal court, small error
    total = ring + infill
    block = p.block_size_m[0] ** 2 - 2 * (p.chamfer_length_m / np.sqrt(2.0)) ** 2
    assert 0.6 < total / block < 0.8


def test_rectangular_solid_block_without_chamfer_or_courtyard():
    p = preset("downtown_rect")
    mesh = grid_block(p)
    assert_mesh_contract(mesh)
    lo, hi = mesh.bounds
    assert lo[2] == pytest.approx(0.0)
    assert hi[0] - lo[0] == pytest.approx(80.0, abs=1e-3)
    assert hi[1] - lo[1] == pytest.approx(200.0, abs=1e-3)
    assert hi[2] <= max_height(p) + 1e-5 and hi[2] > p.ground_floor_height_m + 5 * p.floor_height_m
    parcels = grid_block_parcels(p)
    assert len(parcels) >= 16
    # Lots tile the whole footprint, so a square corner exists and no hole does.
    assert sum(_ccw_area(q.footprint) for q in parcels) == pytest.approx(80.0 * 200.0, rel=1e-6)
    top = mesh.positions[mesh.positions[:, 2] > 0][:, :2]
    assert np.linalg.norm(top - np.array([40.0, 100.0]), axis=1).min() < 1e-3


def test_closed_block_with_courtyard_and_square_corners():
    p = preset("closed_court")
    mesh = grid_block(p)
    assert_mesh_contract(mesh)
    lo, hi = mesh.bounds
    assert lo[2] == pytest.approx(0.0)
    assert hi[0] - lo[0] == pytest.approx(90.0, abs=1e-3)
    assert hi[2] <= max_height(p) + 1e-5
    parcels = grid_block_parcels(p)
    assert len(parcels) == 4 * 5
    ring_area = sum(_ccw_area(q.footprint) for q in parcels)
    assert ring_area == pytest.approx(90.0**2 - 62.0**2, rel=1e-6)
    # Square corner kept; infill is low and sits inside the setback.
    top = mesh.positions[mesh.positions[:, 2] > p.ground_floor_height_m + 1e-3][:, :2]
    assert np.linalg.norm(top - np.array([45.0, 45.0]), axis=1).min() < 1e-3
    low = mesh.positions[(mesh.positions[:, 2] > 0.1)
                         & (mesh.positions[:, 2] <= p.ground_floor_height_m + 1e-3)][:, :2]
    inner = np.abs(low).max(axis=1) < 45.0 - 14.0 - 4.0 + 1e-3
    assert inner.any()
    open_court = replace_no_infill(p)
    assert len(grid_block(open_court).positions) < len(mesh.positions)


def replace_no_infill(p: GridBlockParameters) -> GridBlockParameters:
    from dataclasses import replace

    return replace(p, courtyard_built_fraction=0.0)


@pytest.mark.parametrize("name", ["downtown_rect", "closed_court", None])
def test_deterministic_and_seeded(name):
    from dataclasses import replace

    p = profile_params() if name is None else preset(name)
    a, b = grid_block(p), grid_block(p)
    np.testing.assert_array_equal(a.positions, b.positions)
    np.testing.assert_array_equal(a.faces, b.faces)
    c = grid_block(replace(p, seed=p.seed + 1))
    assert c.positions.shape != a.positions.shape or not np.array_equal(c.positions, a.positions)


def test_validation():
    with pytest.raises(ValueError):
        GridBlockParameters(block_size_m=(100.0, 100.0), chamfer_length_m=80.0)
    with pytest.raises(ValueError):
        GridBlockParameters(buildable_depth_m=60.0)
    with pytest.raises(ValueError):
        GridBlockParameters(courtyard_built_fraction=0.5)  # no courtyard
    with pytest.raises(ValueError):
        GridBlockParameters(chamfer_length_m=-1.0)
