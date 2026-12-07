"""Every landmark preset (data under presets/landmarks/<generator>/) must load, generate,
match its ``_expected`` size and carry its sources. Generator-specific behaviour stays
in the per-generator test files."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("skimage")

from src.procgen import spire_cluster
from src.procgen.bridge import BridgeParameters, generate_bridge
from src.procgen.dome import DomeParameters, generate_dome
from src.procgen.fountain import FountainParams, generate_fountain
from src.procgen.lattice_tower import LatticeTowerParams, generate_lattice_tower

ROOT = Path(__file__).resolve().parents[2]
LANDMARKS = ROOT / "presets" / "landmarks"
PRESETS = sorted(LANDMARKS.glob("*/*.json"))
GENERATORS = {"spire_cluster", "lattice_tower", "bridge", "dome", "fountain"}
SPIRE_STEP, LATTICE_GRID, DOME_GRID, FOUNTAIN_GRID = 2.0, 160, 72, (64, 64, 40)


def _build(kind: str, d: dict):
    """Return (mesh, grid step used)."""
    if kind == "spire_cluster":
        return spire_cluster(d["spire_cluster"], grid_step_m=SPIRE_STEP), SPIRE_STEP
    if kind == "lattice_tower":
        p = LatticeTowerParams.from_dict(d)
        step = (max(p.base_width_m, p.height_m) + 4 * p.bar_thickness_m) / (LATTICE_GRID - 1)
        return generate_lattice_tower(p, LATTICE_GRID), step
    if kind == "bridge":
        return generate_bridge(BridgeParameters.from_dict(d)), 0.1
    if kind == "dome":
        p = DomeParameters.from_dict(d)
        return generate_dome(p, grid_size=DOME_GRID), max(p.overall_width_m, p.overall_height_m) / DOME_GRID * 1.3
    mesh = generate_fountain(FountainParams.from_dict(d), grid_size=FOUNTAIN_GRID)
    lo, hi = mesh.bounds
    return mesh, max(hi[2] - lo[2], hi[0] - lo[0]) / min(FOUNTAIN_GRID)


@pytest.fixture(scope="module", params=PRESETS, ids=lambda p: f"{p.parent.name}/{p.stem}")
def built(request):
    path: Path = request.param
    d = json.loads(path.read_text(encoding="utf-8"))
    mesh, step = _build(path.parent.name, d)
    return path.parent.name, d, mesh, step


def test_every_generator_has_at_least_three_presets():
    counts = {g: len(list((LANDMARKS / g).glob("*.json"))) for g in GENERATORS}
    assert set(p.parent.name for p in PRESETS) == GENERATORS
    assert all(n >= 3 for n in counts.values()), counts


def test_metadata(built):
    _, d, _, _ = built
    assert isinstance(d["_sources"], list) and d["_sources"]
    assert all(isinstance(s, str) and s.strip() for s in d["_sources"])
    assert isinstance(d["_notes"], str) and d["_notes"].strip()
    exp = d["_expected"]
    assert exp["height_m"] > 0 and exp["width_m"] > 0


def test_mesh_contract(built):
    _, _, m, _ = built
    assert m.positions.dtype == np.float32 and m.normals.dtype == np.float32
    assert m.faces.dtype == np.int32 and len(m.faces) > 0
    assert np.isfinite(m.positions).all() and np.isfinite(m.normals).all()
    assert m.faces.min() >= 0 and m.faces.max() < len(m.positions)
    assert m.material


def test_base_at_ground(built):
    kind, d, m, _ = built
    lo = float(m.bounds[0][2])
    if kind == "bridge":  # documented exception: z = 0 is the water, piers go below
        assert lo == pytest.approx(-d.get("pier_depth_m", 2.0), abs=1e-4)
    else:
        assert lo == pytest.approx(0.0, abs=1e-5)


def test_matches_expected_size(built):
    kind, d, m, step = built
    lo, hi = m.bounds
    height = float(hi[2]) if kind == "bridge" else float(hi[2] - lo[2])
    width = float(max(hi[0] - lo[0], hi[1] - lo[1]))
    exp = d["_expected"]
    assert abs(height - exp["height_m"]) <= max(0.05 * exp["height_m"], step)
    assert abs(width - exp["width_m"]) <= max(0.05 * exp["width_m"], step)


def test_spire_silhouette_tower_count_matches_data(built):
    kind, d, _, _ = built
    if kind != "spire_cluster":
        pytest.skip("spire clusters only")
    assert d["silhouette"]["tower_count"] == len(d["spire_cluster"]["towers"])
