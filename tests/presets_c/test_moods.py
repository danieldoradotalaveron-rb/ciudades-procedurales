"""Damage levels, camera moves and moods (data only, no GL)."""
import copy
import itertools
import json
import re
from pathlib import Path

import pytest

from src.agent import mood as M
from src.scene.resolve import merge, resolve
from src.scene.schema import validate

ROOT = Path(__file__).resolve().parents[2]
DAMAGE = sorted((ROOT / "presets/damage").glob("*.json"))
CAMERAS = sorted((ROOT / "presets/cameras").glob("*.json"))
MOODS = sorted((ROOT / "presets/moods").glob("*.json"))
CITY = re.compile(r"barcelona|sagrada|eixample|cibeles|madrid|paris|eiffel|manhattan|tokyo|lisbon|york", re.I)
CHEERFUL = re.compile(r"cheerful|festive|party|celebrat|joyful|sunny|happy|carnival|\brave\b", re.I)
BASE = {"version": 1, "seed": 11,
        "place": {"name": "Example", "origin": {"lat": 0.0, "lon": 0.0},
                  "relief": {"type": "dem", "sources": ["copernicus-glo-30"], "res_m": 10.0}},
        "output": {"width": 1080, "height": 1920, "fps": 30, "frames": 450, "pixel_scale": 2},
        "camera": {"height_m": 140, "vfov_deg": 30}}


def load(p):
    return json.loads(p.read_text())


def test_counts():
    assert 6 <= len(DAMAGE) <= 8 and 8 <= len(CAMERAS) <= 10 and 8 <= len(MOODS) <= 10


@pytest.mark.parametrize("p", DAMAGE, ids=lambda p: p.stem)
def test_damage_in_engine_ranges(p):
    from src.architecture.city_style import building_damage, city_style
    d = load(p)
    assert d["_description"] and d["_notes"] and not CITY.search(p.read_text())
    dm = d["damage"]
    assert set(dm) == {"collapsed_share", "lost_floors_share", "max_lost_floors", "gutted_share"}
    for k in ("collapsed_share", "lost_floors_share", "gutted_share"):
        assert 0.0 <= dm[k] <= 1.0
    assert dm["collapsed_share"] + dm["lost_floors_share"] <= 1.0 and isinstance(dm["max_lost_floors"], int) \
        and dm["max_lost_floors"] >= 1
    style = city_style({"city_style": {"damage": dm}})
    n = 2000
    res = [building_damage(style, 7, i, 30.0) for i in range(n)]
    low = sum(1 for h, _, b in res if b and h < 30.0) / n
    # the engine really applies it: the share of shortened buildings is about collapsed + lost
    assert abs(low - (dm["collapsed_share"] + dm["lost_floors_share"])) < 0.05
    gutted = sum(1 for _, g, _ in res if g >= 0.9) / n
    assert gutted >= dm["gutted_share"] - 0.05


def test_damage_levels_increase_in_severity():
    from src.architecture.city_style import building_damage, city_style
    lv = sorted((load(p) for p in DAMAGE), key=lambda d: d["_severity"])
    assert [d["_severity"] for d in lv] == list(range(1, len(lv) + 1))

    def lost(d):                            # mean height lost, by the engine's own function
        style = city_style({"city_style": {"damage": d["damage"]}})
        return sum(30.0 - building_damage(style, 3, i, 30.0)[0] for i in range(1500)) / 1500
    vals = [lost(d) for d in lv]
    assert vals == sorted(vals), vals
    assert vals[-1] > 4 * vals[0]


@pytest.mark.parametrize("p", CAMERAS, ids=lambda p: p.stem)
def test_camera_validates_and_closes(p):
    d = load(p)
    assert d["_description"] and d["_notes"] and d["_suits"] and d["_warnings"] and not CITY.search(p.read_text())
    assert d["_loop"] in ("loop", "closed")
    cfg = copy.deepcopy(BASE)
    cfg["camera"]["rig"] = d["rig"]
    errors, _ = validate(cfg, ROOT / "scenes" / "__none__")
    assert errors == []
    rig = d["rig"]
    if d["_loop"] == "loop":
        assert rig["use"] in ("move", "descend", "crane", "orbit", "dolly") and rig["ease"] == "loop"
    else:
        assert rig["use"] == "spline" and rig["closed"] is True and rig["keys"][0]["t"] == 0.0


@pytest.mark.parametrize("p", CAMERAS, ids=lambda p: p.stem)
def test_camera_pose_closes_numerically(p):
    import numpy as np
    from src.modules import get
    d = load(p)
    rig = d["rig"]
    cam_cfg = {"rig": {**rig, "shake": {}}, "look_at": {"z_m": 40.0}}
    ev = get("camera.rig", rig["use"]).evaluate
    pos = np.array([-300.0, -800.0, 140.0])
    args = dict(yaw=1.2, pitch=-0.1, fwd=np.array([0.3, 0.9, 0.0]), right=np.array([0.9, -0.3, 0.0]), gz=0.0)
    a = ev(cam_cfg, 0.0, pos, args["yaw"], args["pitch"], args["fwd"], args["right"], 0.0, (0.0, 0.0))
    b = ev(cam_cfg, 1.0, pos, args["yaw"], args["pitch"], args["fwd"], args["right"], 0.0, (0.0, 0.0))
    for x, y in zip(a, b):
        assert np.allclose(x, y, atol=1e-6)
    mid = ev(cam_cfg, 0.5, pos, args["yaw"], args["pitch"], args["fwd"], args["right"], 0.0, (0.0, 0.0))
    assert not np.allclose(mid[0], a[0], atol=0.5) or d["_loop"] == "loop" and rig.get("dz_m", 0) == 4


def _looks_caps():
    return {p.stem: load(p)["grading"] for p in (ROOT / "presets/looks").glob("*.json")}


@pytest.mark.parametrize("p", MOODS, ids=lambda p: p.stem)
def test_mood_references_exist_and_tone_is_melancholic(p):
    d = load(p)
    assert d["_description"] and d["_notes"] and d["_palette"] and not CITY.search(p.read_text())
    assert M.validate_mood(d) == []
    assert not CHEERFUL.search(" ".join([d["_description"], d["_palette"], d["_notes"]]))
    g = _looks_caps()[d["look"]]
    # melancholic caps: never saturated, never warm, and a bright exposure only when the colour is drained
    assert g["saturation"] <= 1.0 and g.get("warm_bias", 0) <= 0.15 and g["exposure"] <= 1.25
    assert g["exposure"] * g["saturation"] <= 1.0
    assert not ({e["recipe"] for e in d["events"]} & {"green_flare"})
    assert set(d["planes"]) == set(M.PLANE_NAMES)
    for plane, rec in d["planes"].items():
        from src import planes_lib
        short = {"extreme_foreground": "xfg", "foreground": "fg", "midground": "mid", "background": "bg", "far": "far"}[plane]
        assert planes_lib.load_recipe(rec)["_plane"] == short


def _config_of(name):
    return {"extends": [f"looks/{load(ROOT / 'presets/moods' / (name + '.json'))['look']}"],
            **{k: v for k, v in M.build_patch(name, dict(BASE)).items() if k in ("planes", "timeline", "camera")}}


def test_moods_are_distinct():
    from src.metrics.distinction import descriptor, distance
    names = [p.stem for p in MOODS]
    parts = {n: load(ROOT / "presets/moods" / f"{n}.json") for n in names}
    cats = {n: {f"{k}:{parts[n][k]}" for k in ("look", "atmosphere", "damage", "camera")}
               | {f"plane:{v}" for v in parts[n]["planes"].values()} | {f"event:{e['recipe']}" for e in parts[n]["events"]}
            for n in names}
    for a, b in itertools.combinations(names, 2):
        jac = 1 - len(cats[a] & cats[b]) / len(cats[a] | cats[b])
        assert jac >= 0.45, (a, b, jac)
        assert (parts[a]["look"], parts[a]["atmosphere"], parts[a]["damage"], parts[a]["camera"]) != \
            (parts[b]["look"], parts[b]["atmosphere"], parts[b]["damage"], parts[b]["camera"])
    desc = {n: descriptor(None, _config_of(n)) for n in names}
    for a, b in itertools.combinations(names, 2):
        assert distance(desc[a], desc[b]) >= 0.25, (a, b, distance(desc[a], desc[b]))


@pytest.mark.parametrize("name", [p.stem for p in MOODS])
def test_mood_patch_validates_and_resolves(name):
    raw = merge(BASE, {"extends": ["looks/collapse-noir-pixel"], "timeline": [{"id": "x", "type": "flash", "t_s": 1.0, "dur_s": 0.3, "amp": 0.4}]})
    patch = M.build_patch(name, raw, seed=5)
    new = merge(raw, patch)
    errors, _ = validate(new, ROOT / "scenes" / "__none__")
    assert errors == []
    cfg = resolve(new)
    assert cfg["camera"]["rig"]["use"] and cfg["city_style"]["damage"] and cfg["details"]["groups"]
    assert new["extends"] == [f"looks/{load(ROOT / 'presets/moods' / (name + '.json'))['look']}"]
    assert all(not k.startswith("_") for e in new["timeline"] for k in e)
    assert any(e["id"] == "x" for e in new["timeline"])


def test_mood_is_idempotent_and_replaces_the_previous_one():
    raw = merge(BASE, {"extends": ["looks/dawn", "deliver/ig_story_reel"]})
    a = merge(raw, M.build_patch("grey_vigil", raw, seed=2))
    again = merge(a, M.build_patch("grey_vigil", a, seed=2))
    assert again == a
    b = merge(a, M.build_patch("oil_pall_sky", a, seed=2))
    assert b["extends"] == ["looks/storm", "deliver/ig_story_reel"]
    assert not any(e["id"].startswith("mood_birds") for e in b["timeline"])
    assert b["camera"]["rig"]["use"] == "crane" and "keys" not in b["camera"]["rig"]
    back = merge(b, M.build_patch("grey_vigil", b, seed=2))      # switching back restores the first mood exactly
    assert back == a


def test_density_and_seed_derive_per_plane():
    raw = dict(BASE)
    p1 = M.build_patch("amber_exodus", raw, seed=1, density=0.5)
    p2 = M.build_patch("amber_exodus", raw, seed=2)
    assert all(p1["planes"][k]["density"] == 0.5 for k in M.PLANE_NAMES) and "density" not in p2["planes"]["foreground"]
    seeds1 = {k: p1["planes"][k]["seed"] for k in M.PLANE_NAMES}
    assert len(set(seeds1.values())) == 5 and seeds1 != {k: p2["planes"][k]["seed"] for k in M.PLANE_NAMES}
    assert p1["timeline"] != p2["timeline"]


def test_unknown_mood_lists_the_available():
    with pytest.raises(M.MoodError, match="grey_vigil"):
        M.build_patch("nope", dict(BASE))
    with pytest.raises(M.MoodError):
        M.build_patch("grey_vigil", dict(BASE), density=2.0)
