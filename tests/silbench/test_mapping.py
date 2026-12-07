import json

import pytest

from src.silbench import mapping
from src.silbench.pack import load_pack
from src.silgen.families import EVENTS_NEW, EVENTS_V1, FAMILIES


def test_mapping_is_valid_against_the_repository():
    assert mapping.validate_mapping() == []


def test_every_pack_sequence_has_a_plan():
    for seq in load_pack():
        p = mapping.plan_for(seq)
        assert p.on_theme == seq.on_theme
        assert p.key_times_s == [2.5, 8.6, 12.4]


def test_off_theme_heroes_are_unreachable_by_design():
    seqs = {s.scene_id: s for s in load_pack()}
    p = mapping.plan_for(seqs["city_012_orbitals"])
    assert not p.on_theme and not p.reachable and p.landmark is None


def test_good_plan_needs_no_gap():
    p = mapping.plan_for({"family": "gothic", "hero": "cathedral", "event": "smoke_rise"})
    assert p.reachable and p.gaps == [] and p.landmark == {"type": "spire_cluster", "preset": "gothic_cathedral_notre_dame"}
    assert p.timeline == ["smoke_column_born"] and p.layers == ["fires"]


def test_gaps_are_assigned_to_someone():
    gaps = mapping.library_gaps()
    assert gaps and all(g.ask in {"G", "E", "B"} and g.text for g in gaps)
    assert {"pagoda", "ship", "moon_rise", "flood_rise"} <= {g.name for g in gaps}
    assert not any(g.name in ("orbital", "crystal") for g in gaps)       # off-theme: not a gap of the library


def test_city_style_is_scene_ready():
    cs = mapping.city_style("collapsed_city")
    assert cs["damage"]["collapsed_share"] > mapping.city_style("gothic")["damage"]["collapsed_share"]
    assert "damage" not in mapping.city_style("science_fiction")
    assert sum(cs["heights"]["p"]) == pytest.approx(1.0)


def test_camera_beats_follow_the_generator():
    el = mapping.camera_beats("elevation")
    assert [b["beat"] for b in el] == ["ESTABLISH", "APPROACH", "REVEAL"]
    assert el[0]["distance_scale"] == 1.0 and el[2]["distance_scale"] < el[1]["distance_scale"] < 1.0
    assert el[2]["shift"] > el[0]["shift"]
    pe = mapping.camera_beats("perspective")
    assert pe[2]["height_scale"] < pe[1]["height_scale"] < 1.0 and pe[2]["distance_scale"] < 0.5
    assert mapping.camera_beats("elevation", flip=-1)[0]["shift"] == -el[0]["shift"]


def test_spline_rig_closes_the_loop():
    r = mapping.spline_rig("perspective", 200.0, 900.0, 140.0, [2.5, 8.6, 12.4])
    assert r["use"] == "spline" and r["closed"] and len(r["keys"]) == 3
    ts = [k["t"] for k in r["keys"]]
    assert ts == sorted(ts) and 0 < ts[0] and ts[-1] < 1
    assert r["keys"][2]["distance_m"] < r["keys"][0]["distance_m"]
    from src.core.camera_rigs import Spline
    Spline.Params(**{k: v for k, v in r.items() if k != "use"})        # validates against the engine's rig schema


def test_new_scene_args():
    p = mapping.plan_for({"family": "gothic", "hero": "cathedral", "event": "moon_rise"})
    a = mapping.new_scene_args(p, "bench-x", ["a.png", "b.png", "c.png"])
    assert a["times"] == "2.5,8.6,12.4" and a["region"] == "paris" and a["look"] == "blue-night"
    assert any(g.name == "moon_rise" for g in p.gaps)


def test_no_place_names_in_the_code():
    import re
    src = (mapping.ROOT / "src" / "silbench" / "mapping.py").read_text()
    assert not re.search(r"paris|madrid|tokyo|barcelona|lisbon|new_york", src, re.I)
