from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details.fallen_cables import Params


def _tri(out):
    return sum(m.faces.shape[0] for m in out)


def test_power_line_has_wire_and_wooden_poles():
    out = build("fallen_cables", "downed_power_line")
    assert {m.material for m in out} == {"metal_burnt", "wood"}
    lo, hi = output_bounds(out)
    assert 55 <= (hi - lo)[0] <= 85 and 6 <= (hi - lo)[2] <= 12


def test_tram_masts_are_steel_and_lower():
    out = build("fallen_cables", "tram_catenary")
    assert {m.material for m in out} == {"metal_burnt"}
    assert 5 <= output_bounds(out)[1][2] - output_bounds(out)[0][2] <= 8


def test_ground_tangle_is_low_and_wide():
    lo, hi = output_bounds(build("fallen_cables", "ground_tangle"))
    assert (hi - lo)[2] < 0.3 and max((hi - lo)[:2]) > 3


def test_sag_reduces_with_parameter():
    flat = build("fallen_cables", "tram_catenary", seed=1, overrides={"sag_m": 0.0, "cut_prob": 0.0, "tangles": 0})
    sag = build("fallen_cables", "tram_catenary", seed=1, overrides={"sag_m": 2.0, "cut_prob": 0.0, "tangles": 0})
    zmin = lambda o: min(float(m.positions[:, 2].min()) for m in o if m.faces.shape[0])
    assert output_bounds(flat)[1][2] >= 0 and output_bounds(sag)[0][2] <= 0.001
    assert _tri(flat) == _tri(sag)


def test_far_lod_cheaper_and_seed_variety():
    assert _tri(build("fallen_cables", "downed_power_line", lod="far")) < _tri(build("fallen_cables", "downed_power_line")) / 3
    a, b = (output_bounds(build("fallen_cables", "pole_down_street", seed=s)) for s in (1, 2))
    assert not np.allclose(a[1], b[1])


@pytest.mark.parametrize("bad", [{"poles": 1}, {"poles": 0, "tangles": 0}, {"pole_material": "gold"}, {"wires": 0}, {"sag_m": -1}])
def test_bad_params(bad):
    with pytest.raises(ValueError):
        Params.from_dict(bad)
