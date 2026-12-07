from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("skimage")

from src.procgen.lattice_tower import (
    LatticeTowerParams,
    generate_lattice_tower,
    min_grid_size,
)

PRESET_DIR = Path(__file__).resolve().parents[2] / "presets/landmarks/lattice_tower"
PRESETS = sorted(PRESET_DIR.glob("*.json"))
GRID = 160


def load(path: Path) -> LatticeTowerParams:
    return LatticeTowerParams.from_dict(json.loads(path.read_text()))


@pytest.fixture(scope="module")
def meshes():
    return {p.stem: generate_lattice_tower(load(p), GRID) for p in PRESETS}


def test_three_presets_exist():
    assert len(PRESETS) >= 3


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_mesh_contract(path, meshes):
    m = meshes[path.stem]
    assert m.positions.dtype == np.float32 and m.normals.dtype == np.float32
    assert m.faces.dtype == np.int32
    assert np.isfinite(m.positions).all() and np.isfinite(m.normals).all()
    assert np.allclose(np.linalg.norm(m.normals, axis=1), 1.0, atol=1e-3)
    assert m.faces.max() < len(m.positions)


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_deterministic(path, meshes):
    again = generate_lattice_tower(load(path), GRID)
    ref = meshes[path.stem]
    assert np.array_equal(again.positions, ref.positions)
    assert np.array_equal(again.faces, ref.faces)


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_base_at_zero(path, meshes):
    assert meshes[path.stem].positions[:, 2].min() == 0.0


@pytest.mark.parametrize("path", PRESETS, ids=lambda p: p.stem)
def test_height_and_base_width(path, meshes):
    p = load(path)
    m = meshes[path.stem]
    longest = max(p.base_width_m, p.height_m)
    step = (longest + 4 * p.bar_thickness_m) / (GRID - 1)
    tol_h = max(0.05 * p.height_m, step)
    assert abs(m.positions[:, 2].max() - p.height_m) <= tol_h
    base = m.positions[m.positions[:, 2] < 2 * p.bar_thickness_m + step]
    ext_x = np.ptp(base[:, 0])
    ext_y = np.ptp(base[:, 1])
    centreline = p.base_width_m
    if p.legs == 3:
        # Circumradius w: x spans 1.5 w, y spans sqrt(3) w.
        exp_x = centreline / 2 * 1.5
        exp_y = centreline / 2 * np.sqrt(3)
    else:
        exp_x = exp_y = centreline
    # Outer extent = centreline extent + one bar diameter.
    tol = max(0.05 * centreline, step) + p.bar_thickness_m
    assert abs(ext_x - exp_x) <= tol
    assert abs(ext_y - exp_y) <= tol


def test_presets_cover_variety():
    legs = {load(p).legs for p in PRESETS}
    patterns = {load(p).pattern for p in PRESETS}
    assert legs == {3, 4} and patterns == {"x", "k"}


def test_thin_bars_rejected_with_min_grid():
    p = load(PRESETS[0])
    thin = replace(p, bar_thickness_m=0.2)
    with pytest.raises(ValueError, match="at least"):
        generate_lattice_tower(thin, 64)
    assert min_grid_size(thin) > 64


@pytest.mark.parametrize(
    "patch",
    [
        {"legs": 5},
        {"pattern": "z"},
        {"curvature": 2.0},
        {"panels": 0},
        {"height_m": -1.0},
        {"platforms": [{"height_m": 9999.0, "side_m": 10.0}]},
    ],
)
def test_invalid_parameters_raise(patch):
    d = json.loads(PRESETS[0].read_text())
    d.update(patch)
    with pytest.raises(ValueError):
        LatticeTowerParams.from_dict(d)


def test_missing_parameter_raises():
    with pytest.raises(ValueError):
        LatticeTowerParams.from_dict({"legs": 4})
