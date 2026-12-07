"""Agent C, task C3: atmosphere stacks and the new melancholic looks (data only, no GL)."""
import copy
import itertools
import json
import math
import re
from pathlib import Path

import pytest

from src.scene.resolve import merge, resolve
from src.scene.schema import validate

ROOT = Path(__file__).resolve().parents[2]
PARIS = ROOT / "scenes/paris-after-collapse"
# files starting with "_" are private test fixtures of the engine, not library presets
ATMS = sorted(p for p in (ROOT / "presets/atmospheres").glob("*.json") if not p.name.startswith("_"))
NEW_LOOKS = sorted(p for p in (ROOT / "presets/looks").glob("*.json")
                   if json.loads(p.read_text()).get("_extends") == "collapse-noir-pixel")
ALL_LOOKS = sorted((ROOT / "presets/looks").glob("*.json"))
NOW_BLOCKS = {"atmosphere", "smoke", "weather"}
ATM_KEYS = {"haze_density", "haze_height_falloff", "haze_color", "sky_zenith", "sky_horizon", "ash_density", "ember_density"}
CITY = re.compile(r"paris|barcelona|lisbon|tokyo|york|eiffel|sagrada", re.I)


def load(p):
    return json.loads(p.read_text())


def _in(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def test_counts():
    assert len(ATMS) >= 8 and len(NEW_LOOKS) >= 6


@pytest.mark.parametrize("p", ATMS, ids=lambda p: p.stem)
def test_atmosphere_shape_and_now_validates(p):
    d = load(p)
    assert isinstance(d["_description"], str) and d["_description"]
    assert "A13" in d["_notes"]
    assert not CITY.search(p.read_text())
    assert set(d["now"]) <= NOW_BLOCKS
    a = d["now"]["atmosphere"]
    assert set(a) == ATM_KEYS
    assert _in(a["haze_density"], 0, 0.002) and _in(a["haze_height_falloff"], 0.001, 0.02)
    assert _in(a["ash_density"], 0, 3) and _in(a["ember_density"], 0, 4)
    for k in ("haze_color", "sky_zenith", "sky_horizon"):
        assert len(a[k]) == 3 and all(_in(c, 0, 1) for c in a[k])
    s = d["now"]["smoke"]
    assert _in(s["density"], 0, 3) and _in(s["wind_speed"], 0, 6) and len(s["wind"]) == 2
    w = d["now"]["weather"]
    assert _in(w["rain_strength"], 0, 3)
    # the stack (A13 format)
    assert d["stack"]
    for layer in d["stack"]:
        assert isinstance(layer["kind"], str) and layer["kind"]
        lo, hi = layer["depth_m"]
        assert 0 <= lo < hi <= 20000
        assert _in(layer["density"], 0, 1)
        assert len(layer["colour"]) == 3 and all(_in(c, 0, 1) for c in layer["colour"])
    # apply the patch to a copy of the reference scene and validate it (the scene file is never written)
    raw = load(PARIS / "scene.json")
    patched = merge(copy.deepcopy(raw), d["now"])
    err, _ = validate(patched, PARIS)
    assert err == [], err
    r = resolve(copy.deepcopy(patched))
    assert r["atmosphere"]["haze_density"] == a["haze_density"]
    assert r["weather"]["rain_strength"] == w["rain_strength"]


def test_atmospheres_differ_pairwise():
    def vec(d):
        a, s, w = d["now"]["atmosphere"], d["now"]["smoke"], d["now"]["weather"]
        v = [math.log10(a["haze_density"] / 1e-4) / 1.2, a["haze_height_falloff"] * 100, a["ash_density"], a["ember_density"] / 2,
             s["density"], s["wind_speed"] / 2, w["rain_strength"]]
        for k in ("haze_color", "sky_zenith", "sky_horizon"):
            v += list(a[k])
        return v
    vs = {p.stem: vec(load(p)) for p in ATMS}
    for (a, va), (b, vb) in itertools.combinations(vs.items(), 2):
        assert math.dist(va, vb) > 0.25, (a, b)
    kinds = [tuple(sorted({l["kind"] for l in load(p)["stack"]})) for p in ATMS]
    assert len(set(kinds)) >= 6


def grade_vec(d):
    g, px = d["grading"], d["pixel_art"]
    v = [math.log2(g["exposure"] / 0.9) * 2, g["saturation"], g["contrast"] - 1, g["warm_bias"] * 5, g["s_curve"], g["vignette"] * 2,
         g["shadow_lift"] * 20, g["bloom_amount"] * 5, g["bloom_threshold"] / 2, g["matrix"]["tint_strength"] * 5,
         px["palette_size"] / 64]
    for k in ("bloom_tint", "halation_tint", "shadow_tint"):
        v += list(g[k])
    return v


@pytest.mark.parametrize("p", NEW_LOOKS, ids=lambda p: p.stem)
def test_look_derives_from_base_and_is_valid(p):
    import tests.presets.test_looks as base_checks
    base_checks.test_look_has_required_blocks_and_ranges(p)
    d, b = load(p), load(ROOT / "presets/looks/collapse-noir-pixel.json")
    assert d["_description"] and d["_notes"] and "Atmospheres:" in d["_notes"]
    atm_names = set(re.findall(r"[a-z_]+", d["_notes"].split("Atmospheres:")[1]))
    assert atm_names & {a.stem for a in ATMS}
    assert d["grading"]["mobile"] == b["grading"]["mobile"]           # readability block inherited as is
    assert d["pixel_art"]["cluster_sizes"] == b["pixel_art"]["cluster_sizes"]
    assert d["grading"]["exposure"] <= 1.25 and d["grading"]["saturation"] <= 1.0   # melancholic: never bright or vivid
    assert not CITY.search(p.read_text())
    # a scene extending it validates and gets exactly these blocks
    raw = load(PARIS / "scene.json")
    raw["extends"] = [f"looks/{p.stem}"]
    for k in ("grading", "pixel_art"):
        raw.pop(k)
    r = resolve(copy.deepcopy(raw))
    assert r["grading"]["exposure"] == d["grading"]["exposure"]
    err, _ = validate(raw, PARIS)
    assert err == [], err


def test_looks_measurably_different():
    vs = {p.stem: grade_vec(load(p)) for p in ALL_LOOKS}
    worst = min((math.dist(va, vb), a, b) for (a, va), (b, vb) in itertools.combinations(vs.items(), 2)
                if {a, b} & {p.stem for p in NEW_LOOKS})
    assert worst[0] > 0.35, worst
