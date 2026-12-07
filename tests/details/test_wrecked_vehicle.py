from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details import wrecked_vehicle as wv


def _gen(**kw):
    return wv.generate(wv.Params.from_dict(kw), 5)


def _dims(o):
    lo, hi = output_bounds(o)
    return sorted((hi - lo).tolist(), reverse=True)


def _tris(o):
    return sum(m.faces.shape[0] for m in o)


@pytest.mark.parametrize("kind,real", [("car", (4.5, 1.8, 1.5)), ("bus", (12.0, 2.5, 3.0)), ("van", (5.5, 2.0, 2.2))])
def test_real_dimensions_when_standing(kind, real):
    # roll 0 = wheels down: the bounding box must be the real vehicle (within 12%)
    d = _dims(_gen(kind=kind, state="overturned", roll_deg=0.0))
    assert np.allclose(d, sorted(real, reverse=True), rtol=0.12), (d, real)


def test_overturned_flips_roof_to_ground():
    up = output_bounds(_gen(kind="car", state="overturned", roll_deg=0.0))
    flipped = output_bounds(_gen(kind="car", state="overturned", roll_deg=180.0))
    assert abs((up[1] - up[0])[2] - (flipped[1] - flipped[0])[2]) < 0.2
    # wheels (ash) are on top after the flip, at the roof end of the box
    wheels = [m for m in wv.generate(wv.Params.from_dict({"kind": "car", "roll_deg": 180.0}), 5) if m.material == "ash"][0]
    assert wheels.positions[:, 2].mean() > 0.8


def test_burnt_out_has_no_glass_and_an_ash_patch():
    out = build("wrecked_vehicle", "van_burnt_out")
    mats = {m.material for m in out}
    assert "glass" not in mats and "ash" in mats
    assert "glass" in {m.material for m in build("wrecked_vehicle", "van_overturned")}


def test_crushed_is_lower_than_intact_and_has_a_slab():
    intact = _dims(_gen(kind="car", state="overturned", roll_deg=0.0))[2]
    out = wv.generate(wv.Params.from_dict({"kind": "car", "state": "crushed", "crush": 0.7, "slab": False}), 5)
    crushed_h = output_bounds(out)[1][2]
    assert crushed_h < intact * 0.9
    assert "concrete_broken" in {m.material for m in build("wrecked_vehicle", "car_crushed")}


def test_far_lod_drops_wheels_and_glass():
    near, far = build("wrecked_vehicle", "bus_overturned"), build("wrecked_vehicle", "bus_overturned", lod="far")
    assert _tris(far) < 0.2 * _tris(near)
    assert "glass" not in {m.material for m in far}


def test_bad_params():
    for bad in ({"kind": "tank"}, {"state": "new"}, {"crush": 1.5}, {"roll_deg": 270}):
        with pytest.raises(ValueError):
            wv.Params.from_dict(bad)
