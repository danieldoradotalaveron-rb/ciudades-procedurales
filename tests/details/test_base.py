from __future__ import annotations

import numpy as np
import pytest

from src.details import base


def test_seeded_rng_is_stable_and_salted():
    assert base.seeded_rng(3, "a").random() == base.seeded_rng(3, "a").random()
    assert base.seeded_rng(3, "a").random() != base.seeded_rng(3, "b").random()
    assert base.seeded_rng(3, "a").random() != base.seeded_rng(4, "a").random()


def test_resolve_ranges_and_choices():
    spec = {"n": {"range": [3, 9], "int": True}, "w": {"range": [1.0, 2.0]}, "m": {"choice": ["a", "b", "c"]},
            "nested": [{"range": [0, 1]}, 5, "x"]}
    a = base.resolve_ranges(spec, base.seeded_rng(1))
    b = base.resolve_ranges(spec, base.seeded_rng(1))
    assert a == b and 3 <= a["n"] <= 9 and isinstance(a["n"], int) and 1.0 <= a["w"] <= 2.0
    assert a["m"] in "abc" and a["nested"][1:] == [5, "x"]
    assert base.resolve_ranges(spec, base.seeded_rng(2)) != a


def test_mesh_helpers_make_valid_closed_solids():
    b = base.box((0, 0, 1), (2, 3, 2), yaw_deg=30)
    c = base.cylinder((5, 0, 0), 0.5, 3.0, sides=8)
    p = base.prism([(0, 0), (2, 0), (2, 2), (0, 2)], 0.0, 1.0)
    for m in (b, c, p):
        assert m.faces.shape[0] > 0 and np.isfinite(m.positions).all()
    lo, hi = base.merge([b, c, p], "stone").bounds
    assert float(lo[2]) == pytest.approx(0.0, abs=1e-5) and float(hi[2]) == pytest.approx(3.0, abs=1e-5)


def test_group_by_material_and_ground_at_zero():
    a = base.box((0, 0, 3), (1, 1, 1), material="stone")
    b = base.box((2, 0, 4), (1, 1, 1), material="metal")
    c = base.box((4, 0, 3), (1, 1, 1), material="stone")
    groups = base.group_by_material([a, b, c])
    assert [g.material for g in groups] == ["stone", "metal"]
    grounded = base.ground_at_zero(groups)
    assert min(float(g.positions[:, 2].min()) for g in grounded) == pytest.approx(0.0, abs=1e-6)


def test_output_bounds_accepts_instances_and_rejects_empty():
    inst = [base.Instance(0, 0, 0, 0, 1, 0, "stone"), base.Instance(3, 4, 1, 90, 1, 1, "stone")]
    lo, hi = base.output_bounds(inst)
    assert tuple(hi - lo) == (3.0, 4.0, 1.0)
    with pytest.raises(ValueError):
        base.output_bounds([])


def test_unknown_preset_is_a_value_error():
    with pytest.raises(ValueError):
        base.load_preset("nonexistent", "nothing")
