import json

from src.deliver import scene_credits as sc

CFG = {
    "place": {"name": "Testville", "relief": {"type": "dem", "source": "Test DEM", "license": "CC BY 4.0",
                                              "attribution": "Contains Test DEM data."}},
    "extends": ["looks/x", "regions/alpha"],
    "landmarks": [{"id": "a", "preset": "landmarks/dome/one"}, {"id": "b", "type": "lattice_tower"}],
}


def test_relief_manifest_wins_and_analytic_skipped():
    m = {"relief": {"source": "Manifest DEM", "license": "L"}}
    assert sc.relief_source(CFG, m)["name"] == "Manifest DEM"
    assert sc.relief_source(CFG)["name"] == "Test DEM"
    assert sc.relief_source({"place": {"relief": {"type": "analytic"}}}) is None
    assert sc.relief_source({}) is None


def test_refs_tolerant():
    assert sc.region_names(CFG) == ["alpha"]
    assert sc.region_names({"region": {"id": "beta"}}) == ["beta"]
    assert sc.region_names({}) == []
    assert sc.landmark_refs(CFG) == ["landmarks/dome/one"]
    assert sc.landmark_refs({}) == []


def test_profile_entry_nested_sources():
    e = sc.profile_entry("p", {"_sources": ["s1"], "arch": {"_sources": ["s2", "s1"]}})
    assert e["_sources"] == ["s1", "s2"]


def test_scene_info_and_markdown():
    from src.deliver.credits import build_credits
    info = sc.scene_info(CFG, None, {"regions/alpha": {"_sources": ["src-a"]}},
                         {"landmarks/dome/one": {"_sources": ["src-l"]}},
                         [{"file": "F.ttf", "license": "OFL"}], "slug")
    md = build_credits(info)
    for s in ("Testville", "Test DEM", "Contains Test DEM data.", "src-a", "src-l", "F.ttf",
              "OpenStreetMap contributors", "work of fiction"):
        assert s in md


def test_credits_for_scene_on_disk(tmp_path, monkeypatch):
    from src.core import scene as core_scene
    d = tmp_path / "t-scene"
    d.mkdir()
    (d / "scene.json").write_text(json.dumps(CFG))
    monkeypatch.setattr(core_scene, "SCENES", tmp_path)
    md = sc.credits_for_scene("t-scene")
    assert "Test DEM" in md and "regions/alpha" in md and "landmarks/dome/one" in md
    assert "Noto" in md or "Archivo" in md


def test_missing_scene_fields_tolerated(tmp_path, monkeypatch):
    from src.core import scene as core_scene
    (tmp_path / "e").mkdir()
    (tmp_path / "e" / "scene.json").write_text("{}")
    monkeypatch.setattr(core_scene, "SCENES", tmp_path)
    assert "OpenStreetMap" in sc.credits_for_scene("e")
