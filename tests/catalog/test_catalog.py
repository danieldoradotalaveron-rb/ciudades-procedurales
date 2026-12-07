from __future__ import annotations

import json

import numpy as np
import pytest

from src import catalog
from src.catalog import search, thumbs
from src.procgen.mesh import Mesh


def _write(p, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc) if not isinstance(doc, str) else doc, encoding="utf-8")


@pytest.fixture
def tree(tmp_path):
    _write(tmp_path / "presets/regions/zed.json", {"id": "zed", "label": "Zed", "locale": "xx-XX",
           "architecture": {"block_styles": ["courtyard"], "roof_styles": ["flat_terrace"], "facade_materials": ["brick"]}})
    _write(tmp_path / "presets/regions/region.schema.json", {})
    _write(tmp_path / "presets/looks/dusk.json", {"_description": "Warm dusk look with heavy bloom", "grading": {}})
    _write(tmp_path / "presets/deliver/vert.json", {"name": "vert", "description": "vertical reel",
                                                    "video": {"width": 1080, "height": 1920}})
    _write(tmp_path / "presets/landmarks/bridge/arch.json", {"_notes": "stone arch bridge over a river"})
    _write(tmp_path / "scenes/s1/scene.json", {"place": {"name": "Somewhere"}})
    _write(tmp_path / "scenes/s1/brief.md", "# Burning harbour\nA harbour crane falls at night.\n")
    _write(tmp_path / "scenes/s1/notes.md", "keep the crane readable")
    _write(tmp_path / "scenes/s1/versions/v001/version.json", {"created": "2026-01-01T00:00:00"})
    _write(tmp_path / "scenes/s1/versions/v001/notes.md", "first blocking")
    return tmp_path


def test_preset_and_scene_entries(tree):
    items = catalog.entries(tree, thumbnails=False)
    by = {(e["kind"], e["id"]): e for e in items}
    assert ("region", "zed") in by and ("region", "region.schema") not in by
    assert by[("look", "dusk")]["summary"].startswith("Warm dusk")
    assert by[("deliver", "vert")]["size"] == "1080x1920"
    assert by[("landmark", "bridge/arch")]["generator"] == "bridge"
    s = by[("scene", "s1")]
    assert s["summary"] == "Burning harbour" and s["versions"][0]["notes"] == "first blocking"
    assert s["notes"] == "keep the crane readable"


def test_engine_entries_have_docstring_ids_and_groups():
    layers = {e["id"]: e for e in catalog.layer_entries()}
    assert layers
    some = next(iter(layers.values()))
    assert {"materials", "fx_kinds", "groups", "summary"} <= some.keys()
    mods = catalog.module_entries()
    assert mods and all(e["id"].count("/") == 1 and "schema" in e for e in mods)


def test_build_writes_files(tree):
    items = catalog.build(tree, thumbnails=False)
    out = tree / "catalog"
    assert (out / "index.md").read_text().startswith("# Catalog")
    index = json.loads((out / "index.json").read_text())
    assert len(index) == len(items) and all("schema" not in e for e in index)
    assert json.loads((out / "regions.json").read_text())[0]["id"] == "zed"
    assert (out / "layers.json").exists() and (out / "modules.json").exists()
    first = (out / "index.md").read_text()
    catalog.build(tree, thumbnails=False)
    assert (out / "index.md").read_text() == first


def test_rank_tfidf():
    docs = [{"kind": "look", "id": "a", "title": "a", "summary": "warm dusk bloom", "text": ""},
            {"kind": "look", "id": "b", "title": "b", "summary": "cold winter fog", "text": ""},
            {"kind": "layer", "id": "c", "title": "c", "summary": "crowd of people dusk", "text": ""}]
    hits = search.rank(docs, "Dusk with bloom")
    assert [h["id"] for h in hits] == ["a", "c"] and hits[0]["score"] > hits[1]["score"]
    assert search.rank(docs, "zzz") == [] and search.rank(docs, "") == []
    assert search.tokens("Árbol, ÁRBOL!") == ["arbol", "arbol"]


def _box_mesh():
    v = np.array([[x, y, z] for x in (0, 2) for y in (0, 1) for z in (0, 4)], float)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]])
    return Mesh(v, np.tile([0, 0, 1.0], (8, 1)), f, "stone")


def test_projection_keeps_aspect_and_base():
    xy = thumbs.project(_box_mesh().positions, 100)
    w, h = np.ptp(xy[:, 0]), np.ptp(xy[:, 1])
    assert h == pytest.approx(2 * w)             # 4 m tall, 2 m wide
    assert xy[:, 1].max() < 100 and xy[:, 1].min() > 0


def test_silhouette_png(tmp_path):
    pytest.importorskip("PIL")
    img = thumbs.silhouette(_box_mesh(), 64)
    a = np.asarray(img)
    assert set(np.unique(a)) <= {0, 255} and (a == 0).any() and (a == 255).any()
    assert a[32, 32] == 0 and a[2, 2] == 255


def test_real_landmark_thumbnails(tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("skimage")
    from src.core.scene import ROOT
    items = catalog.landmark_entries(ROOT, tmp_path / "thumbs")
    assert items and all(e["thumbnail"] for e in items), [e.get("thumbnail_note") for e in items]
    assert (tmp_path / "thumbs" / items[0]["generator"]).is_dir()


def test_missing_dependency_degrades(tree, monkeypatch):
    monkeypatch.setattr(thumbs, "landmark_mesh", lambda g, d: None)
    items = catalog.landmark_entries(tree, tree / "catalog/thumbs")
    assert items[0]["thumbnail"] is None and "thumbnail_note" in items[0]


def test_cli_command(tree, monkeypatch, capsys):
    from src.agent import commands
    mod = next(m for m in commands.discover() if m.NAME == "catalog")
    assert mod.NEEDS_SCENE is False
    monkeypatch.setattr(catalog, "ROOT", tree)
    real = catalog.build
    monkeypatch.setattr(catalog, "build", lambda thumbnails=True: real(tree, thumbnails=False))
    import argparse
    p = argparse.ArgumentParser()
    mod.add_arguments(p)
    assert mod.run(p.parse_args(["--for", "harbour crane", "--kind", "scene", "--json"])) == 0
    hits = json.loads(capsys.readouterr().out)
    assert hits[0]["id"] == "s1"


# ----------------------------------------------------------------------------------------------- synonym fallback
def _real_landmarks():
    from src.core.scene import ROOT
    return catalog.landmark_entries(ROOT, thumbnails=False)


@pytest.mark.parametrize("brief,family", [
    ("a city of golden cúpulas and drifting dust under a red sky", "dome"),      # no TF-IDF word in common
    ("old stupa temple in a mountain valley, prayer flags", "dome"),
    ("la ciudad de los minaretes", "dome"),
    ("鉄橋の街", None),
])
def test_synonym_fallback_when_text_has_no_match(brief, family):
    entries = _real_landmarks()
    if family is None:                                   # CJK label for bridge matched as a substring
        hits = search.rank_with_synonyms(entries, "橋の街", 5)
        assert hits and all(h["id"].startswith("bridge/") for h in hits)
        return
    hits = search.rank_with_synonyms(entries, brief, 5)
    assert hits and hits[0]["id"].split("/")[0] == family
    assert all(h["match"] == "synonym" and h["score"] == search.SYNONYM_SCORE and h["concepts"] for h in hits)


def test_text_match_wins_over_synonyms_and_nothing_stays_empty():
    entries = _real_landmarks()
    hits = search.rank_with_synonyms(entries, "stone arch bridge", 3)
    assert hits and "match" not in hits[0] and hits[0]["id"].startswith("bridge/")
    assert search.rank_with_synonyms(entries, "zzz qqq", 3) == []


def test_cli_says_the_match_is_by_synonym(capsys):
    from types import SimpleNamespace
    from src.agent import commands
    mod = next(m for m in commands.discover() if m.NAME == "catalog")
    rc = mod.run(SimpleNamespace(brief="stupa temple valley", kind="landmark", top=3, no_thumbs=True, json=False))
    out = capsys.readouterr().out
    assert rc == 0 and "SYNONYM" in out and "no matches" not in out
