from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details import rubble_heap as rh


def _tris(o):
    return sum(m.faces.shape[0] for m in o)


def _size(o):
    lo, hi = output_bounds(o)
    return hi - lo


def test_sizes_in_real_metres():
    small = _size(build("rubble_heap", "small_concrete_heap"))
    mound = _size(build("rubble_heap", "collapsed_masonry_mound"))
    street = _size(build("rubble_heap", "scattered_street_debris"))
    assert 1.0 <= small[2] <= 3.0 and 5 <= small[0] <= 10
    assert mound[2] > small[2] and mound[0] > small[0]
    assert street[2] < 1.6 and street[2] < small[2]


def test_ranges_resolve_per_seed_and_stay_in_range():
    radii = set()
    for s in range(6):
        out = build("rubble_heap", "small_concrete_heap", seed=s)
        lo, hi = output_bounds(out)
        assert 3.0 <= (hi - lo)[0] <= 12.0
        radii.add(round(float((hi - lo)[0]), 2))
    assert len(radii) > 3


def test_materials_and_rebar_only_near():
    near = build("rubble_heap", "small_concrete_heap")
    far = build("rubble_heap", "small_concrete_heap", lod="far")
    assert {"concrete_broken", "metal_burnt", "ash"} <= {m.material for m in near}
    assert "metal_burnt" not in {m.material for m in far}      # rebar is too thin to read from afar
    assert _tris(far) < 0.5 * _tris(near)


def test_dust_zero_has_no_ash_and_bad_values_rejected():
    out = rh.generate(rh.Params.from_dict({"dust": 0.0}), 1)
    assert "ash" not in {m.material for m in out}
    for bad in ({"kind": "lava"}, {"chunks": 0}, {"radius_m": -1}, {"chunk_m": [2.0, 0.5]}, {"chunks": 2.5}, {"dust": 2}):
        with pytest.raises(ValueError):
            rh.Params.from_dict(bad)
    assert rh.Params.from_dict({"_note": "ignored"}) == rh.Params()


def test_seed_changes_layout_but_not_scale():
    a, b = build("rubble_heap", "collapsed_masonry_mound", seed=1), build("rubble_heap", "collapsed_masonry_mound", seed=2)
    assert np.allclose(_size(a)[2], _size(b)[2], rtol=0.5)
    assert not np.array_equal(a[0].positions[:5], b[0].positions[:5])
