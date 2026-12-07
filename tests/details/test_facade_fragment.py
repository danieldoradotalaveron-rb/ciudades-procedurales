from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details import facade_fragment as ff


def _size(o):
    lo, hi = output_bounds(o)
    return hi - lo


def _tris(o):
    return sum(m.faces.shape[0] for m in o)


def test_run_is_long_and_single_is_one_slab():
    run, single = _size(build("facade_fragment", "long_collapsed_run")), _size(build("facade_fragment", "single_slab"))
    assert run[0] > 25.0 and run[0] > 3 * single[0]
    assert 4.0 <= single[0] <= 10.0                 # a 6-7 m wide slab (plus loose chunks)
    assert single[2] < 4.0                          # lying, not standing 6.4 m tall


def test_upright_slab_has_storey_height_and_openings():
    p = ff.Params.from_dict({"layout": "single", "width_m": [6.4, 6.4], "floors": [2, 2], "lean_deg": [0, 0],
                             "cornice": False, "chunks": 0, "glass": 0.0})
    out = ff.generate(p, 3)
    lo, hi = output_bounds(out)
    assert abs((hi - lo)[2] - 6.4) < 0.1            # 2 storeys x 3.2 m
    assert abs((hi - lo)[0] - 6.4) < 0.1
    far = ff.generate(p, 3, "far")
    assert sum(m.faces.shape[0] for m in far) == 12  # solid slab at distance
    assert _tris(out) > 100                          # openings are real geometry


def test_flat_vs_leaning():
    flat = ff.generate(ff.Params.from_dict({"lean_deg": [90, 90], "cornice": False, "chunks": 0, "floors": [2, 2]}), 1)
    lean = ff.generate(ff.Params.from_dict({"lean_deg": [45, 45], "cornice": False, "chunks": 0, "floors": [2, 2]}), 1)
    assert _size(flat)[2] < _size(lean)[2]


def test_materials_and_lod():
    near = build("facade_fragment", "scattered_pieces")
    assert "stone" in {m.material for m in near} and "concrete_broken" in {m.material for m in near}
    assert _tris(build("facade_fragment", "scattered_pieces", lod="far")) < 0.3 * _tris(near)


def test_bad_params():
    for bad in ({"layout": "ring"}, {"floors": [0, 2]}, {"width_m": [8, 2]}, {"glass": 3}, {"pieces": 0}):
        with pytest.raises(ValueError):
            ff.Params.from_dict(bad)
