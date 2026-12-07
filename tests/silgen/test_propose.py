import json

import pytest

from src.scene.keys import check_key_image
from src.silgen.propose import KeySet, propose_keys


def test_default_proposals_are_distinct_on_theme_and_valid(tmp_path):
    sets = propose_keys(n=5, seed=1)
    assert len(sets) == 5 and len({s.family for s in sets}) == 5
    assert all(s.on_theme and s.suggestion and len(s.pngs) == 3 for s in sets)
    for s in sets:
        for p in s.save(tmp_path / s.id):
            assert check_key_image(p, 540 / 960) == []
        assert json.loads((tmp_path / s.id / "propose.json").read_text())["suggestion"] is True


def test_deterministic_and_seed_changes_the_offer():
    a, b, c = propose_keys(n=3, seed=2), propose_keys(n=3, seed=2), propose_keys(n=3, seed=3)
    assert [s.pngs for s in a] == [s.pngs for s in b]
    assert [s.pngs for s in a] != [s.pngs for s in c]


def test_intent_steers_family_event_and_tone():
    sets = propose_keys("una catedral entre columnas de humo, melancólica", n=3)
    assert sets[0].family == "gothic" and sets[0].tone == "melancholic"
    assert all(s.event in ("smoke_columns", "smoke_rise") for s in sets)
    assert propose_keys("derrumbe épico", n=1)[0].family == "collapsed_city"


def test_explicit_family_and_perspective():
    sets = propose_keys(family="fallen_bridges", n=2, view="perspective")
    assert {s.family for s in sets} == {"fallen_bridges"} and all(s.view == "perspective" for s in sets)


def test_progressions_differ():
    a = propose_keys(family="gothic", n=1, progression="approach")[0]
    b = propose_keys(family="gothic", n=1, progression="pull_back")[0]
    assert a.pngs[::-1] == b.pngs and a.pngs[0] != a.pngs[2]
    h = propose_keys(family="gothic", n=1, progression="hold")[0]
    assert len(h.pngs) == 3


def test_stress_families_only_on_request():
    assert all(s.on_theme for s in propose_keys(n=20))
    assert any(not s.on_theme for s in propose_keys(n=40, allow_stress=True))


def test_gaps_are_disclosed():
    s = propose_keys(family="port", n=3)
    assert all(isinstance(x, KeySet) for x in s)
    pag = propose_keys(family="asian_futurist", n=1)[0]
    assert any("pagoda" in g for g in pag.gaps)


def test_bad_arguments():
    with pytest.raises(ValueError):
        propose_keys(tone="angry")
    with pytest.raises(ValueError):
        propose_keys(family="nope")
    with pytest.raises(ValueError):
        propose_keys(progression="spin")
