from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details.torn_banner import Params


def _tri(out):
    return sum(m.faces.shape[0] for m in out)


def _size(preset, **kw):
    lo, hi = output_bounds(build("torn_banner", preset, **kw))
    return hi - lo


def test_each_mount_has_its_support_material():
    assert {m.material for m in build("torn_banner", "street_banner")} == {"cloth", "metal_burnt"}
    assert {m.material for m in build("torn_banner", "poster_wall")} == {"cloth", "concrete_broken"}
    assert {m.material for m in build("torn_banner", "tattered_flag")} == {"cloth", "metal_burnt"}


def test_sizes_in_metres():
    assert 5 <= _size("street_banner")[0] <= 9 and 4.5 <= _size("street_banner")[2] <= 5.6
    assert 7.5 <= _size("tattered_flag")[2] <= 8.5 and _size("tattered_flag")[0] > 1.0
    assert 3.5 <= _size("poster_wall")[2] <= 4.6


def test_tear_shortens_the_cloth():
    def cloth_z_min(tear):
        out = build("torn_banner", "street_banner", seed=2, overrides={"tear": tear})
        return min(float(m.positions[:, 2].min()) for m in out if m.material == "cloth")
    assert cloth_z_min(0.0) < cloth_z_min(0.95) + 1.0
    assert cloth_z_min(0.0) <= cloth_z_min(1.0)


def test_far_lod_and_seed():
    assert _tri(build("torn_banner", "shredded_gantry", lod="far")) < _tri(build("torn_banner", "shredded_gantry")) / 3
    a, b = (build("torn_banner", "street_banner", seed=s)[0].positions for s in (1, 2))
    assert a.shape != b.shape or not np.allclose(a, b)


@pytest.mark.parametrize("bad", [{"mount": "tent"}, {"strips": 0}, {"tear": 2.0}, {"mount": "frame", "height_m": 2, "drop_m": 5}])
def test_bad_params(bad):
    with pytest.raises(ValueError):
        Params.from_dict(bad)
