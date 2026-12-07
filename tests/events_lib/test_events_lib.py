import copy
import json
from pathlib import Path

import numpy as np
import pytest

from src import events_lib as el

ROOT = Path(__file__).resolve().parents[2]
SCENE_DIR = ROOT / "scenes" / "paris-after-collapse"
NAMES = el.names()
ENGINE = ("flash", "flare", "blackout_wave", "landmark_lights_fail", "explosion")


def test_at_least_ten_recipes():
    assert len(NAMES) >= 10


@pytest.mark.parametrize("name", NAMES)
def test_recipe_contract(name):
    r = el.load(name)
    assert r["_description"].strip() and r["_notes"].strip()
    assert r["type"] in ENGINE
    assert all(e["type"] in ENGINE for e in r["events"])
    assert r["sound"]["description"] and r["place"]["see_height_m"] >= 0
    ranges = [v for blk in ("params", "envelope") for v in r[blk].values() if isinstance(v, list)]
    assert ranges, "recipes use ranges, not fixed values"


@pytest.mark.parametrize("name", NAMES)
def test_expand_deterministic_and_seeded(name):
    a = el.expand(name, 7, 4.0, {"xy": [10.0, 20.0]})
    assert a == el.expand(name, 7, 4.0, {"xy": [10.0, 20.0]})
    assert any(a != el.expand(name, s, 4.0, {"xy": [10.0, 20.0]}) for s in range(1, 6))
    assert all(e["type"] in ENGINE and e["id"] for e in a)
    assert len({e["id"] for e in a}) == len(a)


@pytest.mark.parametrize("name", NAMES)
def test_expanded_events_validate_in_scene_copy(name):
    from src.scene.resolve import resolve
    from src.scene.schema import validate
    raw = json.loads((SCENE_DIR / "scene.json").read_text())
    base_err, _ = validate(raw, SCENE_DIR)
    ev = el.expand(name, 3, 6.0, {"xy": [-50.0, 300.0], "taken_ids": [e["id"] for e in raw["timeline"] if "id" in e]})
    raw2 = copy.deepcopy(raw)
    raw2["timeline"] += el.strip_private(ev)
    err, _ = validate(raw2, SCENE_DIR)
    assert err == base_err == []
    assert len(resolve(raw2)["timeline"]) == len(raw["timeline"]) + len(ev)
    # the private markers are rejected by the schema, hence stripped
    if any(k.startswith("_") for e in ev for k in e):
        raw3 = copy.deepcopy(raw)
        raw3["timeline"] += ev
        assert validate(raw3, SCENE_DIR)[0]


@pytest.mark.parametrize("name", NAMES)
def test_kicks_validate_as_camera_kicks(name):
    k = el.kicks(name, 2, 5.0)
    assert len(k) == (1 if el.load(name)["camera_kick"] else 0)
    for x in k:
        assert {"name", "t_s", "pos_m", "ang_deg", "decay_s", "hz"} <= set(x)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("seed", [None, 1, 2, 3])
def test_envelope_bounded_continuous(name, seed):
    ts = np.linspace(-0.5, 14.0, 14501)
    v = np.array([el.envelope(name, t, seed) for t in ts])
    assert v.min() >= 0.0 and v.max() <= 1.0
    assert v[0] == 0.0 and v[-1] == 0.0
    # continuity: the fastest recipe attacks in ~5 ms, so allow a step of one sample at that slope (no jumps)
    assert np.abs(np.diff(v)).max() < 0.35


@pytest.mark.parametrize("name", NAMES)
def test_kick_decays_to_zero(name):
    ts = np.linspace(0.0, 14.0, 7001)
    k = np.array([el.camera_kick(name, t, 4) for t in ts])
    assert np.all(k[ts > 8.0] == 0.0)
    if el.load(name)["camera_kick"]:
        assert np.abs(k).max() > 0.0
        assert np.abs(np.diff(k[:, 0])).max() < 0.2
    else:
        assert not k.any()


def test_bad_params():
    with pytest.raises(ValueError):
        el.expand("no_such_recipe", 1, 1.0)
    with pytest.raises(ValueError):
        el.expand("aftershock", 1, -1.0)
    with pytest.raises(ValueError):
        el.expand("aftershock", 1, 99.0)
    with pytest.raises(ValueError):
        el.expand("aftershock", 1.5, 1.0)
    with pytest.raises(ValueError):
        el.expand("aftershock", 1, 1.0, {"xy": [1.0]})
    with pytest.raises(ValueError):
        el.expand("aftershock", 1, "x")
    with pytest.raises(ValueError):
        el.envelope("nope", 0.0)


def test_unique_ids_with_taken():
    a = el.expand("cable_spark", 1, 2.0)
    b = el.expand("cable_spark", 1, 2.0, {"taken_ids": [e["id"] for e in a]})
    assert not {e["id"] for e in a} & {e["id"] for e in b}


def test_cli_list(capsys):
    from src.events_lib.__main__ import main
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert all(n in out for n in NAMES)


def test_no_place_names_or_engine_imports():
    import re
    bad = re.compile(r"barcelona|sagrada|eixample|cibeles|madrid|paris|eiffel|manhattan|tokyo|lisbon|york", re.I)
    files = list((ROOT / "src" / "events_lib").glob("*.py")) + list((ROOT / "presets" / "events").glob("*.json"))
    for f in files:
        txt = f.read_text()
        assert not bad.search(txt), f
        if f.suffix == ".py":
            assert "import moderngl" not in txt and "from src.rendering" not in txt
