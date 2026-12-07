from __future__ import annotations

import numpy as np
import pytest

from src.details import build, output_bounds
from src.details.base import Instance
from src.details.personal_objects import KINDS, Params


def _size(preset, **kw):
    lo, hi = output_bounds(build("personal_objects", preset, **kw))
    return hi - lo


def test_queue_is_a_line_of_real_sized_luggage():
    s = _size("suitcase_queue")
    assert 9 <= s[0] <= 14 and s[1] < 4 and 0.3 <= s[2] <= 1.2


def test_camp_and_carts_stay_in_their_radius():
    assert max(_size("mattress_camp")[:2]) <= 12 and _size("mattress_camp")[2] <= 2.6
    assert max(_size("scattered_carts")[:2]) <= 18 and _size("scattered_carts")[2] <= 1.3


def test_materials():
    assert {m.material for m in build("personal_objects", "scattered_carts")} <= {"cloth", "metal_burnt"}
    assert "metal_burnt" in {m.material for m in build("personal_objects", "scattered_carts")}


def test_each_kind_builds_alone():
    for k in KINDS:
        out = build("personal_objects", "scattered_carts", overrides={"kinds": [k], "count": 3, "spread_m": 4.0})
        assert out and output_bounds(out)[0][2] >= -1e-3


def test_instances_output_and_far_thinning():
    near = build("personal_objects", "luggage_instances")
    far = build("personal_objects", "luggage_instances", lod="far")
    assert all(isinstance(i, Instance) and i.z == 0.0 and 0 <= i.variant // 16 < len(KINDS) for i in near)
    assert len(near) == 40 and 0 < len(far) < len(near)


def test_seed_changes_layout():
    a, b = (output_bounds(build("personal_objects", "mattress_camp", seed=s))[1] for s in (1, 2))
    assert not np.allclose(a, b)


@pytest.mark.parametrize("bad", [{"layout": "pile"}, {"kinds": []}, {"kinds": ["piano"]}, {"count": 0}, {"output": "obj"}])
def test_bad_params(bad):
    with pytest.raises(ValueError):
        Params.from_dict(bad)
