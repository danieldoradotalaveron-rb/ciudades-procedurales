from __future__ import annotations

import json
import math

import cv2
import numpy as np
import pytest

from src.agent import place_data as pd
from src.agent.new_scene import create_scene, nominatim_geocode

REAL_FINDER = pd.overpass_water_finder          # the autouse fixture replaces the module attribute


@pytest.fixture
def keys(tmp_path):
    out = []
    for i in range(3):
        im = np.full((1920, 1080), 255, np.uint8)
        im[400:1500, 200 + 150 * i:500 + 150 * i] = 0
        cv2.imwrite(str(tmp_path / f"in{i}.png"), im)
        out.append(str(tmp_path / f"in{i}.png"))
    return out


def geo_es_ct(_):
    return {"lat": 41.4, "lon": 2.17, "display_name": "X, Catalunya, Espanya", "country_code": "ES",
            "state": "Catalunya", "iso3166_2": "ES-CT"}


def test_dem_chain_specificity_and_default():
    assert pd.dem_chain({"country_code": "ES", "iso3166_2": "ES-CT"})[0][:2] == ["icgc_met1", "icgc_met2"]
    assert pd.dem_chain({"country_code": "ES", "state": "cataluña"})[1] == "ES-CT"
    assert pd.dem_chain({"country_code": "ES", "iso3166_2": "ES-MD"}) == (["cnig", "copernicus-glo-30", "copernicus-glo-90"], "ES")
    assert pd.dem_chain({"country_code": "JP"})[1] == "default" and pd.dem_chain(None)[1] == "default"
    assert pd.dem_chain({})[0] == ["copernicus-glo-30", "copernicus-glo-90"]


def test_every_listed_source_is_accepted_by_fetch_dtm():
    from src.geo.dem import adapters
    table = json.loads((pd.PRESETS / "dem_sources.json").read_text())
    ids = set(table["default"]) | {s for e in table["regions"] for s in e["sources"]}
    ok = ("icgc-met1", "icgc-met2", "cnig", "copernicus-glo-30", "copernicus-glo-90")
    assert all(s.lower().replace("_", "-") in ok for s in ids), ids
    assert adapters.fetch_dtm  # the names above are the ones its dispatcher matches


def test_template_has_no_source_list():
    t = json.loads((pd.PRESETS / "scene_templates" / "default.json").read_text())
    assert "sources" not in t["place"]["relief"]


def test_scene_takes_chain_from_geocoder(tmp_path, keys):
    res = create_scene("a", keys, "p", geocoder=geo_es_ct, scenes_root=tmp_path)
    assert res["scene"]["place"]["relief"]["sources"][0] == "icgc_met1" and res["errors"] == []
    res = create_scene("b", keys, "p", latlon=(1.0, 2.0), scenes_root=tmp_path)
    assert res["scene"]["place"]["relief"]["sources"] == ["copernicus-glo-30", "copernicus-glo-90"]
    assert "ICGC" not in (tmp_path / "b" / "brief.md").read_text()


def test_old_geocoder_signature_still_works(tmp_path, keys):
    res = create_scene("a", keys, "p", geocoder=lambda p: {"lat": 1.0, "lon": 2.0}, scenes_root=tmp_path)
    assert res["errors"] == []


def test_nominatim_returns_country_and_refetches_old_cache(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    (tmp_path / "x").mkdir()
    import hashlib
    f = tmp_path / (hashlib.sha1(b"somewhere").hexdigest() + ".json")
    f.write_text(json.dumps({"lat": 1.0, "lon": 2.0, "display_name": "old"}))
    body = [{"lat": "1", "lon": "2", "display_name": "N", "osm_type": "way", "osm_id": 7, "name": "Hall",
             "category": "building", "address": {"country_code": "es", "state": "Catalunya", "ISO3166-2-lvl4": "ES-CT"}}]

    class R:
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s): return json.dumps(body).encode()
    got = nominatim_geocode("Somewhere", cache_dir=tmp_path, opener=lambda r, timeout: R())
    assert got["country_code"] == "ES" and got["iso3166_2"] == "ES-CT" and got["osm_id"] == 7

    def down(r, timeout):
        raise OSError("offline")
    f.write_text(json.dumps({"lat": 1.0, "lon": 2.0, "display_name": "old"}))
    assert nominatim_geocode("Somewhere", cache_dir=tmp_path, opener=down)["display_name"] == "old"


def test_geocode_candidates_lists_hits_and_caches(tmp_path, monkeypatch):
    from src.agent.new_scene import geocode_candidates
    monkeypatch.setattr("time.sleep", lambda s: None)
    body = [{"lat": "1", "lon": "2", "display_name": "A", "osm_type": "node", "osm_id": 1, "name": "A",
             "category": "place", "importance": 0.8, "address": {"country_code": "es", "state": "S"}},
            {"lat": "3", "lon": "4", "display_name": "B", "osm_type": "way", "osm_id": 2, "class": "building",
             "importance": 0.2, "address": {"country_code": "pt"}}]
    calls = []

    class R:
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s): return json.dumps(body).encode()

    def opener(req, timeout):
        calls.append(req.full_url)
        assert "limit=2" in req.full_url and req.get_header("User-agent")
        return R()
    got = geocode_candidates("Somewhere", limit=2, cache_dir=tmp_path, opener=opener)
    assert [g["osm_id"] for g in got] == [1, 2] and got[0]["country_code"] == "ES" and got[1]["category"] == "building"
    assert got[0]["importance"] == 0.8 and got[1]["lat"] == 3.0
    assert geocode_candidates("Somewhere", limit=2, cache_dir=tmp_path, opener=None) == got and len(calls) == 1


# ----------------------------------------------------------------------------------------------- water

def test_water_from_coastline_puts_point_on_the_right():
    # a coast running north along x = +300 m: OSM sea is on the right = east
    lat0, lon0 = 10.0, 20.0
    dlon = 300 / (111320 * math.cos(math.radians(lat0)))
    el = [{"type": "way", "tags": {"natural": "coastline"}, "geometry": [
        {"lat": lat0 - 0.01, "lon": lon0 + dlon}, {"lat": lat0 + 0.01, "lon": lon0 + dlon}]}]
    w = pd.water_from_elements(lat0, lon0, el)
    assert w["kind"] == "sea" and abs(w["distance_m"] - 300) < 3
    assert w["lon"] > lon0 + dlon and abs(w["lat"] - lat0) < 1e-3


def test_water_polygon_is_not_a_sea_point_and_nothing_is_none():
    el = [{"type": "way", "tags": {"natural": "water"}, "geometry": [
        {"lat": 10.001, "lon": 20.0}, {"lat": 10.002, "lon": 20.0}, {"lat": 10.002, "lon": 20.001}]}]
    assert pd.water_from_elements(10.0, 20.0, el)["kind"] == "water"
    assert pd.water_from_elements(10.0, 20.0, []) is None


def test_overpass_finder_caches_and_identifies(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = []

    class R:
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def read(s): return json.dumps({"elements": []}).encode()

    def opener(req, timeout):
        calls.append(req)
        return R()
    assert REAL_FINDER(1.0, 2.0, cache_dir=tmp_path, opener=opener) is None
    REAL_FINDER(1.0, 2.0, cache_dir=tmp_path, opener=opener)
    assert len(calls) == 1 and "pac-scene-generator" in calls[0].get_header("User-agent")
    assert b"around%3A5000" in calls[0].data


def test_sea_point_in_scene_only_when_coastal(tmp_path, keys):
    sea = lambda lat, lon: {"lat": lat, "lon": lon + 0.01, "kind": "sea", "distance_m": 900}
    res = create_scene("c", keys, "p", latlon=(1.0, 2.0), water_finder=sea, scenes_root=tmp_path)
    assert res["scene"]["place"]["sea_point"] == {"lat": 1.0, "lon": 2.01} and res["errors"] == []
    res = create_scene("d", keys, "p", latlon=(1.0, 2.0), water_finder=lambda a, b: None, scenes_root=tmp_path)
    assert "sea_point" not in res["scene"]["place"]
    def boom(a, b):
        raise OSError("offline")
    res = create_scene("e", keys, "p", latlon=(1.0, 2.0), water_finder=boom, scenes_root=tmp_path)
    assert "sea_point" not in res["scene"]["place"] and "water lookup failed" in (tmp_path / "e" / "brief.md").read_text()


# ----------------------------------------------------------------------------------------------- hero

def test_hero_from_catalog_when_score_is_enough(tmp_path, keys):
    cat = lambda text: [{"id": "spire_cluster/sagrada_familia", "score": 0.4}]
    res = create_scene("h", keys, "p", latlon=(1.0, 2.0), brief="anything", catalog=cat, scenes_root=tmp_path)
    lm = res["scene"]["landmarks"]
    assert lm[0]["preset"] == "sagrada_familia" and res["scene"]["camera"]["look_at"]["landmark"] == "sagrada_familia"
    assert res["errors"] == [], res["errors"]


def test_explicit_landmark_beats_catalog(tmp_path, keys):
    def boom(t):
        raise AssertionError("catalog consulted")
    res = create_scene("h", keys, "p", latlon=(1.0, 2.0), landmark="spire_cluster/sagrada_familia", catalog=boom,
                       scenes_root=tmp_path)
    assert res["scene"]["landmarks"][0]["preset"] == "sagrada_familia"


def test_low_score_falls_back_to_geocoded_osm_building(tmp_path, keys):
    g = lambda p: {"lat": 1.0, "lon": 2.0, "display_name": "Town Hall", "osm_type": "way", "osm_id": 4242,
                   "name": "Town Hall", "category": "building"}
    res = create_scene("o", keys, "Town Hall", geocoder=g, catalog=lambda t: [{"id": "x/y", "score": 0.1}],
                       scenes_root=tmp_path)
    s = res["scene"]
    assert s["landmarks"] == [{"id": "hero", "type": "osm_extrude", "osm_name": "Town Hall", "at": {"xy": [0.0, 0.0]},
                               "material": "stone", "role": "hero", "floodlight": 1.5}]
    assert s["place"]["osm"]["landmarks"] == ["way(4242);"] and s["camera"]["look_at"]["landmark"] == "hero"
    assert res["errors"] == [], res["errors"]


def test_no_match_no_osm_way_leaves_no_landmark_and_says_so(tmp_path, keys):
    g = lambda p: {"lat": 1.0, "lon": 2.0, "osm_type": "relation", "osm_id": 5, "name": "City", "category": "boundary"}
    res = create_scene("n", keys, "City", geocoder=g, catalog=lambda t: [], scenes_root=tmp_path)
    assert res["scene"]["landmarks"] == [] and res["errors"] == []
    b = (tmp_path / "n" / "brief.md").read_text()
    assert "no landmark (no catalog match" in b


def test_default_catalog_ranks_real_presets_without_writing():
    hits = pd.catalog_landmarks("cathedral")
    assert hits and hits[0]["score"] > 0 and "/" in hits[0]["id"]


# ----------------------------------------------------------------------------------------------- layout flag

def test_layout_runs_when_osm_data_exists_else_notes_next_steps(tmp_path, keys, monkeypatch):
    res = create_scene("l", keys, "p", latlon=(1.0, 2.0), scenes_root=tmp_path)
    assert res["layout"] == "" and "cli fetch" in (tmp_path / "l" / "brief.md").read_text()
    res = create_scene("m", keys, "p", latlon=(1.0, 2.0), layout=False, scenes_root=tmp_path)
    assert "cli fetch" not in (tmp_path / "m" / "brief.md").read_text()
    calls = []
    # the folder must not exist beforehand, so the OSM data appears while the keys are prepared
    import src.keys_prep as kp
    prep = kp.prepare_key

    def prep_and_data(src, dst, w, h):
        r = prep(src, dst, w, h)
        d = tmp_path / "p2" / "data"
        d.mkdir(parents=True, exist_ok=True)
        (d / "features_local.json").write_text("{}")
        return r
    monkeypatch.setattr(kp, "prepare_key", prep_and_data)
    res = create_scene("p2", keys, "p", latlon=(1.0, 2.0), scenes_root=tmp_path,
                       layouter=lambda slug, root: calls.append((slug, root)) or "applied")
    assert calls == [("p2", tmp_path / "p2")] and res["layout"] == "applied"
    assert "OSM data was present" in (tmp_path / "p2" / "brief.md").read_text()


def test_cli_new_has_layout_flag(tmp_path, keys, monkeypatch, capsys):
    monkeypatch.setattr("src.core.scene.SCENES", tmp_path)
    from src.cli import main
    assert main(["new", "z", "--keys", ",".join(keys), "--latlon", "10.0,20.0", "--no-layout"]) == 0
    out = capsys.readouterr().out
    assert "hero:" in out and "OK" in out


# ----------------------------------------------------------------------------------------------- mirrors and backoff
class _Resp:
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return self.body


def test_water_finder_retries_across_mirrors_with_backoff(tmp_path):
    import urllib.error
    urls, naps = [], []
    def opener(req, timeout):
        urls.append((req.full_url, timeout))
        if len(urls) < 3:
            raise urllib.error.URLError("busy")
        return _Resp(b'{"elements": []}')
    out = REAL_FINDER(1.0, 2.0, cache_dir=tmp_path, opener=opener, sleep=naps.append)
    assert out is None and [u for u, _ in urls] == pd.OVERPASS_MIRRORS and all(t == 20.0 for _, t in urls)
    assert naps == [2.0, 4.0]
    assert REAL_FINDER(1.0, 2.0, cache_dir=tmp_path, opener=None) is None       # now cached


def test_water_finder_failure_is_cached_for_ten_minutes(tmp_path):
    calls, clock = [], [1000.0]
    def opener(req, timeout):
        calls.append(1)
        raise OSError("down")
    kw = dict(cache_dir=tmp_path, opener=opener, sleep=lambda s: None, now=lambda: clock[0])
    with pytest.raises(pd.WaterLookupError):
        REAL_FINDER(1.0, 2.0, **kw)
    n = len(calls)
    assert n == len(pd.OVERPASS_MIRRORS)
    with pytest.raises(pd.WaterLookupError):
        REAL_FINDER(5.0, 6.0, **kw)                  # another place, still inside the window: no request
    assert len(calls) == n
    clock[0] += 601
    with pytest.raises(pd.WaterLookupError):
        REAL_FINDER(5.0, 6.0, **kw)
    assert len(calls) == 2 * n


def test_water_failure_leaves_sea_point_pending_in_brief(tmp_path, keys):
    def boom(a, b):
        raise pd.WaterLookupError("URLError")
    create_scene("w", keys, "p", latlon=(1.0, 2.0), water_finder=boom, scenes_root=tmp_path)
    assert "`cli fetch` derives the coast" in (tmp_path / "w" / "brief.md").read_text()
