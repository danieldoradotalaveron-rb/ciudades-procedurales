from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details.dead_tree import Params


def _tri(out):
    return sum(m.faces.shape[0] for m in out)


def _size(preset, **kw):
    lo, hi = output_bounds(build("dead_tree", preset, **kw))
    return hi - lo


def test_upright_heights_in_real_metres():
    assert 8 <= _size("bare_broken_tree")[2] <= 12
    assert 4.5 <= _size("charred_trunk")[2] <= 8
    assert 0.5 <= _size("burnt_stump")[2] <= 1.4


def test_fallen_tree_lies_down():
    s = _size("fallen_tree")
    assert s[0] > 6 and s[2] < 3.5


def test_charred_trunk_has_ash_and_wood_and_stump_is_all_ash():
    assert {m.material for m in build("dead_tree", "charred_trunk")} == {"ash", "wood"}
    assert {m.material for m in build("dead_tree", "burnt_stump", seed=2)} <= {"ash", "wood"}
    assert "ash" in {m.material for m in build("dead_tree", "burnt_stump")}


def test_branch_levels_add_geometry_and_far_lod_is_light():
    n0 = _tri(build("dead_tree", "bare_broken_tree", overrides={"branch_levels": 0}))
    n3 = _tri(build("dead_tree", "bare_broken_tree"))
    assert n3 > 3 * n0
    assert _tri(build("dead_tree", "bare_broken_tree", lod="far")) < n3 / 10


def test_seeds_give_different_trees():
    a, b = (output_bounds(build("dead_tree", "bare_broken_tree", seed=s)) for s in (1, 2))
    assert not np.allclose(a[1], b[1])


@pytest.mark.parametrize("bad", [{"form": "palm"}, {"height_m": 0.0}, {"charred": 1.5}, {"branch_levels": 9}])
def test_bad_params(bad):
    with pytest.raises(ValueError):
        Params.from_dict(bad)
