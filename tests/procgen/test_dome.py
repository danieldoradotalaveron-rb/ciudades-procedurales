from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("skimage")

from src.procgen.dome import DomeParameters, dome_radius_at, generate_dome

PRESET_DIR = Path(__file__).resolve().parents[2] / "presets" / "landmarks" / "dome"
PRESETS = sorted(PRESET_DIR.glob("*.json"))
GRID = 72


def load(path: Path) -> DomeParameters:
    return DomeParameters.from_dict(json.loads(path.read_text()))


def step_of(p: DomeParameters, n: int = GRID) -> float:
    return max(p.overall_width_m, p.overall_height_m) / n * 1.3


def test_three_presets_exist() -> None:
    assert len(PRESETS) >= 3
    for path in PRESETS:
        data = json.loads(path.read_text())
        assert "_sources" in data and "_notes" in data


@pytest.fixture(scope="module", params=PRESETS, ids=lambda p: p.stem)
def preset_mesh(request):
    params = load(request.param)
    return params, generate_dome(params, grid_size=GRID)


def test_mesh_contract_and_base(preset_mesh) -> None:
    _, m = preset_mesh
    assert m.positions.dtype == np.float32 and m.normals.dtype == np.float32
    assert m.faces.dtype == np.int32
    assert m.normals.shape == m.positions.shape
    assert np.isfinite(m.positions).all() and np.isfinite(m.normals).all()
    assert np.allclose(np.linalg.norm(m.normals, axis=1), 1.0, atol=1e-3)
    assert m.faces.min() >= 0 and m.faces.max() < len(m.positions)
    assert float(m.positions[:, 2].min()) == pytest.approx(0.0, abs=1e-5)
    assert m.material


def test_preset_height_and_width(preset_mesh) -> None:
    p, m = preset_mesh
    h = float(m.positions[:, 2].max())
    ext = m.positions[:, :2].max(axis=0) - m.positions[:, :2].min(axis=0)
    tol_h = max(0.05 * p.overall_height_m, step_of(p))
    tol_w = max(0.05 * p.overall_width_m, step_of(p))
    assert h == pytest.approx(p.overall_height_m, abs=tol_h)
    assert float(ext.max()) == pytest.approx(p.overall_width_m, abs=tol_w)


def test_determinism() -> None:
    p = load(PRESETS[0])
    a, b = generate_dome(p, grid_size=48), generate_dome(p, grid_size=48)
    assert np.array_equal(a.positions, b.positions) and np.array_equal(a.faces, b.faces)


def _mid_radius(mesh, p: DomeParameters) -> float:
    zmid = p.dome_base_z + 0.5 * p.dome_height_m
    band = np.abs(mesh.positions[:, 2] - zmid) < p.dome_height_m * 0.015
    return float(np.linalg.norm(mesh.positions[band][:, :2], axis=1).max())


def test_profiles_have_distinct_silhouettes() -> None:
    base = DomeParameters(
        base_shape="circular", base_size_m=10.0, base_height_m=4.0,
        drum_radius_m=8.0, drum_height_m=2.0, dome_height_m=8.0,
    )
    radii = {}
    for profile in ("hemisphere", "pointed", "onion"):
        p = replace(base, dome_profile=profile)
        mesh = generate_dome(p, grid_size=96)
        measured = _mid_radius(mesh, p)
        expected = float(dome_radius_at(0.5, p))
        assert measured == pytest.approx(expected, abs=0.3)
        radii[profile] = measured
    assert radii["pointed"] < radii["hemisphere"] < radii["onion"]
    assert radii["hemisphere"] - radii["pointed"] > 1.0
    assert radii["onion"] - radii["hemisphere"] > 1.0


def test_works_beyond_presets() -> None:
    p = DomeParameters(
        base_shape="square", base_size_m=9.0, base_height_m=3.0, drum_radius_m=4.0,
        drum_height_m=1.0, dome_profile="pointed", pointed_factor=2.0,
        dome_height_m=6.0, lantern_radius_m=0.8, lantern_height_m=1.5,
    )
    m = generate_dome(p, grid_size=64)
    assert float(m.positions[:, 2].max()) == pytest.approx(p.overall_height_m, abs=0.3)


@pytest.mark.parametrize(
    "bad",
    [
        {"dome_profile": "flat"},
        {"base_shape": "hex"},
        {"base_height_m": -1.0},
        {"dome_height_m": 0.0},
        {"drum_radius_m": 99.0},
        {"dome_profile": "pointed", "pointed_factor": 1.0},
        {"lantern_radius_m": 1.0, "lantern_height_m": 0.0},
        {"finial_height_m": -1.0},
        {"unknown_key": 1},
    ],
)
def test_invalid_parameters_raise(bad) -> None:
    with pytest.raises(ValueError):
        DomeParameters.from_dict({**json.loads(PRESETS[0].read_text()), **bad})


def test_invalid_grid_raises() -> None:
    with pytest.raises(ValueError):
        generate_dome(DomeParameters(), grid_size=(10, 10, 10))
