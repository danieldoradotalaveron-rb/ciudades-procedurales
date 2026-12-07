from __future__ import annotations

import pytest

from src.details import build, output_bounds
from src.details import barricade as bc


def _size(o):
    lo, hi = output_bounds(o)
    return hi - lo


def _tris(o):
    return sum(m.faces.shape[0] for m in o)


def _gen(**kw):
    return bc.generate(bc.Params.from_dict(kw), 4)


def test_length_and_height_follow_params():
    s = _size(_gen(length_m=8.0, height_m=1.5, wire=0.0, mix=[3, 2, 1, 0, 0]))
    assert 7.0 <= s[0] <= 10.0 and 0.9 <= s[2] <= 3.0   # a column may overshoot by one item


def test_mix_selects_materials():
    sand = {m.material for m in _gen(mix=[0, 0, 1, 0, 0], wire=0.0)}
    assert sand == {"cloth"}
    cars = {m.material for m in _gen(mix=[0, 0, 0, 0, 1], wire=0.0, length_m=6.0)}
    assert "metal_burnt" in cars
    pallets = {m.material for m in _gen(mix=[1, 0, 0, 0, 0], wire=0.0)}
    assert pallets == {"wood"}


def test_cars_lie_across_the_line():
    s = _size(build("barricade", "car_line"))
    assert s[1] >= 4.0          # a car (4.5 m) across the street


def test_wire_only_when_asked_and_near():
    no = _gen(wire=0.0, mix=[0, 0, 1, 0, 0])
    yes = _gen(wire=1.0, mix=[0, 0, 1, 0, 0])
    assert "metal_burnt" not in {m.material for m in no} and "metal_burnt" in {m.material for m in yes}
    far = bc.generate(bc.Params.from_dict({"wire": 1.0, "mix": [0, 0, 1, 0, 0]}), 4, "far")
    assert "metal_burnt" not in {m.material for m in far}


def test_far_lod_simpler_and_bad_params():
    assert _tris(build("barricade", "pallets_and_furniture", lod="far")) < 0.4 * _tris(build("barricade", "pallets_and_furniture"))
    for bad in ({"mix": [0, 0, 0, 0, 0]}, {"mix": [1, 2]}, {"length_m": 0.1}, {"disorder": 2}):
        with pytest.raises(ValueError):
            bc.Params.from_dict(bad)
