from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from src.agent.new_scene import NewSceneError, create_scene, nominatim_geocode


def _key(path, x0=300, w=300, h=1920, W=1080):
    im = np.full((h, W), 255, np.uint8)
    im[400:1500, x0:x0 + w] = 0
    cv2.imwrite(str(path), im)
    return str(path)


@pytest.fixture
def keys(tmp_path):
    return [_key(tmp_path / f"in{i}.png", x0=200 + 150 * i) for i in range(3)]


def geo(_place):
    return {"lat": 35.0, "lon": 10.0, "display_name": "Somewhere, Testland"}


def test_creates_a_valid_scene(tmp_path, keys):
    root = tmp_path / "scenes"
    res = create_scene("demo", keys, "Somewhere", brief="a prompt", geocoder=geo, scenes_root=root)
    assert res["errors"] == [], res["errors"]
    d = root / "demo"
    for f in ("scene.json", "translations.json", "brief.md", "keys/k1.png", "keys/k2.png", "keys/k3.png"):
        assert (d / f).exists()
    s = json.loads((d / "scene.json").read_text())
    assert s["version"] == 2 and s["place"]["origin"] == {"lat": 35.0, "lon": 10.0}
    assert [k["t_s"] for k in s["keys"]] == [2.5, 8.6, 12.4]
    assert next(e for e in s["timeline"] if e["id"] == "blast_1")["t_s"] == 8.6                      # the explosion follows key 2
    assert s["camera"]["look_at"]["xy"] == [0.0, 0.0] and s["camera"]["from"]["distance_m"] > 0
    assert s["place"]["relief"]["type"] == "dem" and s["landmarks"] == []
    assert "_new_scene" not in s
    b = (d / "brief.md").read_text()
    assert "a prompt" in b and "Somewhere" in b and "Pending decisions" in b and "proposed" in b


def test_latlon_skips_geocoder_and_times_are_used(tmp_path, keys):
    def boom(_):
        raise AssertionError("geocoder called")
    res = create_scene("demo", keys, "", times=[3.0, 7.0, 11.0], latlon=(-12.0, 77.0), geocoder=boom,
                       scenes_root=tmp_path)
    assert res["errors"] == []
    assert [k["t_s"] for k in res["scene"]["keys"]] == [3.0, 7.0, 11.0]


def test_region_and_look_extend(tmp_path, keys):
    res = create_scene("demo", keys, "x", latlon=(1.0, 2.0), region="lisbon", scenes_root=tmp_path)
    assert res["scene"]["extends"] == ["looks/collapse-noir-pixel", "regions/lisbon", "deliver/ig_story_reel"]
    assert res["errors"] == []


def test_bad_key_stops_and_leaves_nothing(tmp_path, keys):
    cv2.imwrite(keys[1], np.full((1920, 1080), 255, np.uint8))          # no silhouette at all
    with pytest.raises(NewSceneError, match="rejected"):
        create_scene("demo", keys, "x", latlon=(1.0, 2.0), scenes_root=tmp_path)
    assert not (tmp_path / "demo").exists()


def test_needs_exactly_three_keys_and_known_presets(tmp_path, keys):
    with pytest.raises(NewSceneError, match="exactly 3"):
        create_scene("demo", keys[:2], "x", latlon=(1.0, 2.0), scenes_root=tmp_path)
    with pytest.raises(NewSceneError, match="no such preset"):
        create_scene("demo", keys, "x", latlon=(1.0, 2.0), region="atlantis", scenes_root=tmp_path)
    with pytest.raises(NewSceneError, match="slug"):
        create_scene("Bad Slug", keys, "x", latlon=(1.0, 2.0), scenes_root=tmp_path)


def test_rejects_keys_too_close_in_time(tmp_path, keys):
    res = create_scene("demo", keys, "x", times=[2.0, 3.0, 12.0], latlon=(1.0, 2.0), scenes_root=tmp_path)
    assert any("closer than" in e for e in res["errors"])


def test_existing_scene_is_not_overwritten(tmp_path, keys):
    create_scene("demo", keys, "x", latlon=(1.0, 2.0), scenes_root=tmp_path)
    with pytest.raises(NewSceneError, match="already exists"):
        create_scene("demo", keys, "x", latlon=(1.0, 2.0), scenes_root=tmp_path)


def test_nominatim_cache_and_user_agent(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = []

    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps([{"lat": "1.5", "lon": "2.5", "display_name": "X"}]).encode()

    def opener(req, timeout):
        calls.append(req)
        return Resp()
    a = nominatim_geocode("Some Place", cache_dir=tmp_path, opener=opener)
    b = nominatim_geocode("some place ", cache_dir=tmp_path, opener=opener)
    assert a == b and a["lat"] == 1.5 and len(calls) == 1
    assert "pac-scene-generator" in calls[0].get_header("User-agent")


def test_cli_new(tmp_path, keys, monkeypatch, capsys):
    monkeypatch.setattr("src.core.scene.SCENES", tmp_path)
    from src.cli import main
    assert main(["new", "demo", "--keys", ",".join(keys), "--latlon", "10.0,20.0"]) == 0
    assert "OK" in capsys.readouterr().out
    assert main(["new", "demo2", "--keys", ",".join(keys[:2]), "--latlon", "10.0,20.0"]) == 2


def test_landmark_preset_sets_landmark_and_look_at(tmp_path, keys):
    res = create_scene("demo", keys, "x", latlon=(1.0, 2.0), landmark="spire_cluster/sagrada_familia",
                       scenes_root=tmp_path)
    s = res["scene"]
    assert [m["preset"] for m in s["landmarks"]] == ["sagrada_familia"] and s["landmarks"][0]["role"] == "hero"
    assert s["camera"]["look_at"]["landmark"] == "sagrada_familia"
    assert res["errors"] == [], res["errors"]
    with pytest.raises(NewSceneError, match="landmark"):
        create_scene("demo2", keys, "x", latlon=(1.0, 2.0), landmark="dome/nope", scenes_root=tmp_path)


def test_template_enables_heights_and_floods_the_hero(tmp_path, keys):
    res = create_scene("demo", keys, "Somewhere", latlon=(35.0, 10.0), scenes_root=tmp_path / "a")
    assert res["errors"] == [] and res["scene"]["place"]["heights"] == {"enabled": True}
    assert res["scene"]["landmarks"] == []                      # no hero: no floodlight to give
    res = create_scene("demo2", keys, "Somewhere", latlon=(35.0, 10.0), landmark="dome/mausoleum_onion_on_square_plinth",
                       scenes_root=tmp_path / "b")
    assert res["errors"] == [], res["errors"]
    hero = res["scene"]["landmarks"][0]
    assert hero["role"] == "hero" and 1 <= hero["floodlight"] <= 2


# ----------------------------------------------------------------------------------------------- generic region fallback
def test_generic_region_profile_is_data_and_valid():
    import json
    from src.agent.new_scene import PRESETS
    prof = json.loads((PRESETS / "regions" / "generic.json").read_text())
    schema = json.loads((PRESETS / "regions" / "region.schema.json").read_text())
    assert set(schema["required"]) <= set(prof) and prof["id"] == "generic"
    try:
        import jsonschema
    except ImportError:
        jsonschema = None
    if jsonschema:
        jsonschema.validate(prof, schema)

    def sources(v):
        if isinstance(v, dict):
            for k, c in v.items():
                if k == "_sources":
                    yield from c
                else:
                    yield from sources(c)
    assert set(sources(prof)) == {"production_convention"} and "production_convention" in prof["source_catalog"]


def test_cli_new_uses_generic_region_only_when_none_given_and_file_exists(tmp_path, monkeypatch, keys):
    from src.agent import new_scene as ns
    res = ns.create_scene("g1", keys, "p", latlon=(1.0, 2.0), water_finder=lambda a, b: None, scenes_root=tmp_path / "s")
    assert "regions/generic" in res["scene"]["extends"] and any("neutral profile" in n for n in res["notes"])
    res = ns.create_scene("g2", keys, "p", latlon=(1.0, 2.0), water_finder=lambda a, b: None, region="madrid",
                          scenes_root=tmp_path / "s")
    assert "regions/madrid" in res["scene"]["extends"] and "regions/generic" not in res["scene"]["extends"]
    monkeypatch.setattr(ns, "GENERIC_REGION", "no_such_profile")                  # file missing: the old behaviour
    res = ns.create_scene("g3", keys, "p", latlon=(1.0, 2.0), water_finder=lambda a, b: None, scenes_root=tmp_path / "s")
    assert not any(e.startswith("regions/") for e in res["scene"]["extends"])
