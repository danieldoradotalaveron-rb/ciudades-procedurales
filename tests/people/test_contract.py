"""Contract every people kind and preset must pass, plus behaviours, palettes, LOD and bad input."""
import math
import re
from pathlib import Path

import numpy as np
import pytest

from src import people
from src.people import base

ROOT = Path(__file__).resolve().parents[2]
KINDS = people.discover()

POLY = {"polygon": [[0, 0], [70, 0], [70, 45], [0, 45]], "exclusions": [[[25, 15], [40, 15], [40, 30], [25, 30]]]}
CORRIDOR = {"path": [[0, 0], [40, 0], [70, 25], [110, 25]], "path_width_m": 9.0,
            "exclusions": [[[55, 10], [62, 10], [62, 16], [55, 16]]]}
REGIONS = {"polygon": POLY, "corridor": CORRIDOR}
CASES = [(k, p) for k, m in KINDS.items() for p in people.list_presets(k)]


def test_at_least_twelve_kinds_and_three_presets_each():
    assert len(KINDS) >= 12
    for k in KINDS:
        assert len(people.list_presets(k)) >= 3, k
    expected = {"individual", "small_group", "queue", "dense_mass", "exodus", "mourning_group", "rubble_clearing",
                "patrol", "children", "elderly", "lantern_bearers", "seated"}
    assert expected <= set(KINDS)


def _inside(region, pts):
    return Regionless(region).contains_many(np.asarray(pts))


def Regionless(region):
    return base.Region(region)


@pytest.mark.parametrize("kind,preset", CASES)
@pytest.mark.parametrize("rname", list(REGIONS))
def test_preset_contract(kind, preset, rname):
    region = REGIONS[rname]
    spec = people.load_preset(kind, preset)
    assert spec["_sources"] and spec["_notes"]
    a = people.build(kind, preset, 7, region)
    b = people.build(kind, preset, 7, region)
    assert a == b, "not deterministic"
    c = people.build(kind, preset, 8, region)
    assert a != c, "not seed sensitive"
    assert len(a) >= 1
    reg = base.Region(region)
    pal = base.palettes()
    table = base.poses()
    for i in a:
        assert isinstance(i, people.PersonInstance) and i.kind == kind
        assert i.age in base.AGES and i.behaviour in base.BEHAVIOURS
        lo, hi = base.STATURE_M[i.age]
        assert lo <= i.height_m <= hi
        if i.age == "child":
            assert 0.9 <= i.height_m <= 1.4
        else:
            assert 1.5 <= i.height_m <= 1.9
        pose = table[i.pose]
        if pose["name"] == "seated" and i.age != "child":
            assert 1.0 <= i.figure_height_m <= 1.3
        assert abs(i.scale - i.figure_height_m / 1.8) < 1e-3
        assert 0 <= i.silhouette < base.SILHOUETTES and 0 <= i.phase < 1
        assert set(i.accessories) <= set(base.ACCESSORIES)
        assert list(i.accessories) == sorted(i.accessories)
        assert i.palette in pal and len(i.clothing) == 3
        for role, col in zip(("top", "bottom", "accent"), i.clothing):
            assert list(col) in pal[i.palette][role]
    pts = np.array([[i.x, i.y] for i in a])
    assert reg.contains_many(pts).all(), "rest position outside region or inside an exclusion"
    for t in (0.0, 1.7, 5.3, 11.9):
        q = np.array([people.position_at(i, t)[:2] for i in a])
        assert reg.contains_many(q).all(), f"moved outside the region at t={t}"


@pytest.mark.parametrize("kind", list(KINDS))
def test_kind_specific_heights(kind):
    for preset in people.list_presets(kind):
        out = people.build(kind, preset, 3, POLY)
        if kind == "children":
            assert all(i.age == "child" for i in out)
        if kind == "elderly":
            assert all(i.age == "elder" for i in out)
        if kind == "seated":
            assert all(base.poses()[i.pose]["name"] == "seated" for i in out)
        if kind == "lantern_bearers":
            assert all("lantern" in i.accessories for i in out)


def test_behaviour_periodic_and_bounded():
    seen = set()
    for kind, preset in CASES:
        for i in people.build(kind, preset, 5, POLY):
            seen.add(i.behaviour)
            assert i.period_s > 0 and i.amp_m >= 0
            for t in (0.0, 0.9, 3.1, 7.7):
                p0 = np.array(people.position_at(i, t))
                p1 = np.array(people.position_at(i, t + i.period_s))
                assert np.allclose(p0, p1, atol=1e-6), (kind, preset, i.behaviour)
                d = math.hypot(p0[0] - i.x, p0[1] - i.y)
                assert d <= i.amp_m + 1e-9
                assert 0.0 <= people.visibility_at(i, t) <= 1.0
                assert -1.0 <= people.walk_phase_at(i, t) <= 1.0
                assert 0 <= people.pose_at(i, t) < len(base.poses())
            if i.behaviour in ("stand", "sit"):
                assert people.position_at(i, 3.3) == (i.x, i.y, i.z)
    assert {"wait", "wander", "flee", "dig", "carry", "sit", "walk", "shuffle"} <= seen


def test_loop_snap_makes_motion_loop():
    out = people.build("exodus", "road_flight", 1, CORRIDOR, overrides={"loop_s": 15.0})
    for i in out:
        k = 15.0 / i.period_s
        assert abs(k - round(k)) < 1e-9
        assert np.allclose(people.position_at(i, 0.0), people.position_at(i, 15.0))


def test_travel_hides_the_wrap():
    out = people.build("exodus", "road_flight", 2, CORRIDOR)
    i = next(i for i in out if i.amp_m > 1)
    t_wrap = (1.0 - i.phase) * i.period_s
    assert people.visibility_at(i, t_wrap) < 0.05
    assert people.visibility_at(i, t_wrap + i.period_s / 2) == 1.0


def test_dig_alternates_pose():
    out = people.build("rubble_clearing", "hand_digging", 4, POLY)
    d = next(i for i in out if i.behaviour == "dig")
    poses = {people.pose_at(d, t / 10 * d.period_s) for t in range(10)}
    assert len(poses) == 2


def test_palettes_valid_and_muted():
    pal = base.palettes()
    assert len(pal) >= 6
    for name, roles in pal.items():
        assert set(roles) == {"top", "bottom", "accent"}
        for role, cols in roles.items():
            assert cols
            for c in cols:
                assert len(c) == 3 and all(0.0 <= v <= 1.0 for v in c), (name, role, c)
                mx, mn = max(c), min(c)
                sat = 0 if mx == 0 else (mx - mn) / mx
                assert mx <= 0.8 and sat <= 0.6, f"{name}/{role} {c} is not muted"


def test_pose_table_consistent():
    names = [p["name"] for p in base.poses()]
    assert len(set(names)) == len(names)
    assert base.poses()[base.pose_index("seated")]["height_factor"] < 0.75


def test_lod_for_px_height():
    assert people.lod_for_px_height(1.0) == "dot"
    assert people.lod_for_px_height(2.99) == "dot"
    assert people.lod_for_px_height(3.0) == "blob"
    assert people.lod_for_px_height(10) == "billboard"
    assert people.lod_for_px_height(40) == "detail"
    # matches src.core.placement.figure_px's formula
    cfg = {"output": {"height": 960, "pixel_scale": 2}, "camera": {"vfov_deg": 50}}
    from src.core.placement import figure_px
    assert abs(figure_px(cfg, 100.0) - people.figure_px_height(1.8, 100.0, 50, 480)) < 1e-9


def test_billboard_record_follows_crowds_convention():
    i = people.build("individual", "lone_waiters", 1, POLY)[0]
    r = people.to_billboard(i, 2.0)
    assert r["material"] == 9
    assert abs(r["h"] - 1.8 * i.scale) < 1e-9 and abs(r["w"] - 0.6 * i.scale) < 1e-9
    assert r["p1"] in (0.0, 1.0) and -1 <= r["p0"] <= 1 and 0 <= r["seed"] < 1


def test_bad_params_raise_value_error():
    bad = [{"count": 0}, {"nope": 1}, {"palette": "zzz"}, {"behaviour": "fly"}, {"spacing_m": 0.01}, {"ages": {"alien": 1}},
           {"accessories": {"backpack": 2}}, {"accessories": {"jetpack": 0.5}}, {"amp_m": [2, 1]}, {"poses": {"moonwalk": 1}},
           {"facing": "up"}, {"group_size": [0, 3]}, {"loop_s": -1}, {"count": "many"}]
    for kind, mod in KINDS.items():
        for b in bad:
            with pytest.raises(ValueError):
                mod.Params.from_dict(b)
        assert mod.Params.from_dict({"_comment": "ignored"})


def test_bad_region_raises_value_error():
    for r in [{}, {"polygon": [[0, 0], [1, 1]]}, {"path": [[0, 0]]}, {"polygon": "x"}, {"polygon": [[0, 0], [5, 0], [5, 5]], "foo": 1},
              {"path": [[0, 0], [5, 0]], "path_width_m": 0}, {"polygon": [[0, 0], [0.1, 0], [0.1, 0.1]]}]:
        with pytest.raises(ValueError):
            people.build("individual", "lone_waiters", 1, r)
    with pytest.raises(ValueError):
        people.build("nope", "x", 1, POLY)
    with pytest.raises(ValueError):
        people.build("individual", "nope", 1, POLY)
    with pytest.raises(ValueError):
        people.build("individual", "lone_waiters", 1, None)


def test_overrides_and_polygon_only_flow():
    out = people.build("exodus", "road_flight", 1, POLY, overrides={"count": 10})
    assert 1 <= len(out) <= 10


def test_no_place_names_in_code_or_presets():
    pat = re.compile(r"barcelona|sagrada|eixample|cibeles|madrid|paris|eiffel|manhattan|tokyo|lisbon|york", re.I)
    files = list((ROOT / "src" / "people").glob("*")) + list((ROOT / "presets" / "people").rglob("*.json"))
    for f in files:
        if f.is_file() and f.suffix in (".py", ".json", ".md"):
            assert not pat.search(f.read_text(encoding="utf-8")), f
