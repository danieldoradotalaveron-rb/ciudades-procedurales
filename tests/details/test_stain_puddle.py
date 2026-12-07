from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details.stain_puddle import Params


def _tri(out):
    return sum(m.faces.shape[0] for m in out)


@pytest.mark.parametrize("preset,materials", [("rain_puddle", {"water", "concrete_broken"}), ("soot_patch", {"ash"}),
                                              ("oil_sheen", {"oil", "water", "concrete_broken"}), ("ash_drift", {"ash"})])
def test_materials_and_flat_height(preset, materials):
    out = build("stain_puddle", preset)
    assert {m.material for m in out} == materials
    lo, hi = output_bounds(out)
    assert -1e-3 <= lo[2] <= 1e-3 and 0.005 <= hi[2] <= 0.045


def test_real_metres_and_far_lod():
    lo, hi = output_bounds(build("stain_puddle", "rain_puddle", seed=3))
    assert 2.0 <= (hi - lo)[0] <= 4.5
    assert _tri(build("stain_puddle", "rain_puddle", lod="far")) < _tri(build("stain_puddle", "rain_puddle")) / 2


def test_seed_changes_outline_and_overrides_work():
    a = output_bounds(build("stain_puddle", "soot_patch", seed=1))
    b = output_bounds(build("stain_puddle", "soot_patch", seed=2))
    assert not np.allclose(a[1], b[1])
    big = output_bounds(build("stain_puddle", "soot_patch", seed=1, overrides={"radius_m": 6.0}))
    assert (big[1] - big[0])[0] > (a[1] - a[0])[0]


@pytest.mark.parametrize("bad", [{"kind": "blood"}, {"height_m": 0.5}, {"radius_m": -1}, {"blobs": 0}])
def test_bad_params(bad):
    with pytest.raises(ValueError):
        Params.from_dict(bad)
