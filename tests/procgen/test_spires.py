from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from src.procgen import spire_cluster, spire_cluster_sdf

ROOT = Path(__file__).resolve().parents[2]
PRESETS = sorted(
    [*(ROOT / "presets" / "landmarks" / "spire_cluster").glob("*.json"), *(Path(__file__).parent / "data").glob("test_*.json")]
)
STEP = 2.0


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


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


@pytest.fixture(scope="module", params=PRESETS, ids=lambda p: p.stem)
def built(request):
    pytest.importorskip("skimage")
    doc = load(request.param)
    return doc, spire_cluster(doc["spire_cluster"], grid_step_m=STEP)


def test_presets_exist():
    assert {"sagrada_familia", "test_gothic_two_towers", "test_skyscraper_cluster"} <= {
        p.stem for p in PRESETS
    }


def test_mesh_contract_and_base_at_ground(built):
    _, mesh = built
    assert_mesh_contract(mesh)
    assert mesh.bounds[0][2] == pytest.approx(0.0, abs=1e-6)


def test_max_height_within_tolerance(built):
    doc, mesh = built
    expected = doc["silhouette"]["max_height_m"]
    top = float(mesh.bounds[1][2])
    assert expected - 2 * STEP <= top <= expected + 1e-3


def test_each_tower_reaches_its_height_in_the_field(built):
    doc, _ = built
    for t in doc["spire_cluster"]["towers"]:
        z = np.linspace(0.5 * t["height"], t["height"] + 5.0, 4001)
        sample_step = float(z[1] - z[0])
        pts = np.column_stack((np.full_like(z, t["x"]), np.full_like(z, t["y"]), z))
        inside = z[spire_cluster_sdf(pts, doc["spire_cluster"]) < 0]
        assert inside.max() == pytest.approx(t["height"], abs=max(0.05, sample_step))


def test_tower_count_from_connected_tops(built):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    doc, mesh = built
    spec = doc["spire_cluster"]
    body_top = max((b["height"] for b in spec.get("body", ())), default=0.0)
    cut = 0.5 * (body_top + min(t["height"] for t in spec["towers"]))
    pos, faces = mesh.positions, mesh.faces
    keep = (pos[faces][:, :, 2] > cut).all(axis=1)
    f = faces[keep]
    n = len(pos)
    graph = coo_matrix((np.ones(len(f) * 2), (np.r_[f[:, 0], f[:, 0]], np.r_[f[:, 1], f[:, 2]])), shape=(n, n))
    _, labels = connected_components(graph, directed=False)
    used = np.unique(f)
    assert len(np.unique(labels[used])) == doc["silhouette"]["tower_count"]
    assert len(spec["towers"]) == doc["silhouette"]["tower_count"]


def test_deterministic(built):
    doc, a = built
    b = spire_cluster(doc["spire_cluster"], grid_step_m=STEP)
    np.testing.assert_array_equal(a.positions, b.positions)
    np.testing.assert_array_equal(a.faces, b.faces)


def test_validation():
    pytest.importorskip("skimage")          # spire_cluster checks for it before validating
    with pytest.raises(ValueError):
        spire_cluster({})
    with pytest.raises(ValueError):
        spire_cluster({"towers": [{"x": 0, "y": 0, "height": 10, "base_radius": 1,
                                   "finial": {"kind": "ball", "radius": 20}}]})
    with pytest.raises(ValueError):
        spire_cluster({"towers": [{"x": 0, "y": 0, "height": 10, "base_radius": 1}]}, grid_step_m=0)
