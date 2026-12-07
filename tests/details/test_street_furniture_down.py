from __future__ import annotations

import pytest

from src.details import build, output_bounds
from src.details import street_furniture_down as sf


def _size(o):
    lo, hi = output_bounds(o)
    return hi - lo


def _tris(o):
    return sum(m.faces.shape[0] for m in o)


def test_bench_length_and_toppled_height():
    size = _size(build("street_furniture_down", "bench_toppled", seed=2))
    assert abs(size[0] - 1.8) < 0.15
    standing = _size(sf.generate(sf.Params.from_dict({"kind": "bench", "lean_deg": 0, "damage": 0}), 1))
    assert 0.8 <= standing[2] <= 0.95
    lying = _size(sf.generate(sf.Params.from_dict({"kind": "bench", "lean_deg": 90, "damage": 0}), 1))
    assert lying[2] < standing[2]


def test_lamp_post_length_and_bend():
    flat = sf.generate(sf.Params.from_dict({"kind": "lamp_post", "length_m": 8.0, "lean_deg": 90, "bend_deg": 0}), 1)
    bent = sf.generate(sf.Params.from_dict({"kind": "lamp_post", "length_m": 8.0, "lean_deg": 80, "bend_deg": 60, "damage": 1.0}), 1)
    assert 7.0 <= max(_size(flat)[:2]) <= 9.5
    assert max(_size(bent)[:2]) < max(_size(flat)[:2]) + 0.01 or _size(bent)[2] > _size(flat)[2]


def test_standing_lamp_post_is_tall():
    up = sf.generate(sf.Params.from_dict({"kind": "lamp_post", "length_m": 7.0, "lean_deg": 0, "bend_deg": 0}), 1)
    assert 6.5 <= _size(up)[2] <= 7.6


def test_sign_post_has_a_plate():
    out = build("street_furniture_down", "sign_post_fallen")
    assert {"metal_burnt", "concrete_broken"} <= {m.material for m in out}
    assert 2.5 <= max(_size(out)) <= 4.0


def test_bollards_count_spacing_and_material():
    out = sf.generate(sf.Params.from_dict({"kind": "bollards", "count": 6, "spacing_m": 1.5, "length_m": 0.9, "damage": 0.0}), 1)
    assert abs(_size(out)[0] - 5 * 1.5) < 0.6 and abs(_size(out)[2] - 0.9) < 0.1
    assert {m.material for m in build("street_furniture_down", "stone_bollards_broken")} == {"stone"}


def test_far_lod_and_bad_params():
    for preset in ("bench_toppled", "lamp_post_bent"):
        assert _tris(build("street_furniture_down", preset, lod="far")) < _tris(build("street_furniture_down", preset))
    for bad in ({"kind": "bin"}, {"lean_deg": 120}, {"count": 0}, {"material": "gold"}):
        with pytest.raises(ValueError):
            sf.Params.from_dict(bad)
