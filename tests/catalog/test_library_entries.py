from __future__ import annotations

import json

import pytest

from src import catalog, events_lib, people, planes_lib
from src import details as details_pkg
from src.catalog import library


@pytest.fixture(scope="module")
def items():
    return catalog.entries(thumbnails=False)


def _kind(items, k):
    return [e for e in items if e["kind"] == k]


def test_counts_follow_registries(items):
    n_det = sum(len(details_pkg.list_presets(g)) for g in details_pkg.discover())
    n_ppl = sum(len(people.list_presets(k)) for k in people.discover())
    assert len(_kind(items, "detail")) == n_det > 0
    assert len(_kind(items, "people")) == n_ppl > 0
    assert len(_kind(items, "event")) == len(events_lib.names())
    assert len(_kind(items, "plane")) == len(planes_lib.list_recipes())
    assert len(_kind(items, "atmosphere")) >= 5


def test_existing_kinds_unchanged(items):
    for k in ("module", "layer", "region", "landmark", "look", "deliver", "scene"):
        assert k in catalog.KINDS
    assert catalog.KINDS[:7] == ("module", "layer", "region", "landmark", "look", "deliver", "scene")


def test_entry_fields(items):
    d = next(e for e in _kind(items, "detail") if e["id"] == "wrecked_vehicle/bus_burnt_out")
    assert d["generator"] == "wrecked_vehicle" and len(d["size_m"]) == 3 and d["materials"]
    ev = _kind(items, "event")[0]
    assert ev["engine_type"] in events_lib.ENGINE_TYPES and "waits for" in ev["summary"]
    pl = next(e for e in _kind(items, "plane") if e["id"] == "fg_exodus_road")
    assert pl["plane"] == "fg" and pl["uses"]["details"] and pl["summary"].startswith("foreground")
    assert all(e["path"] and e["summary"] for e in items if e["kind"] in library_kinds())


def library_kinds():
    return ("detail", "people", "event", "atmosphere", "plane")


def test_deterministic(items):
    again = catalog.entries(thumbnails=False)
    assert json.dumps(again, sort_keys=True, default=str) == json.dumps(items, sort_keys=True, default=str)


def test_rank_and_kind_filter(items):
    hits = catalog.rank([e for e in items if e["kind"] == "detail"], "burnt bus wreck", 3)
    assert hits and hits[0]["id"].startswith("wrecked_vehicle/")
    hits = catalog.rank(items, "dust at dawn", 20)
    assert any(h["kind"] == "atmosphere" and h["id"] == "dust_dawn" for h in hits)


def test_build_writes_new_kinds(tmp_path):
    (tmp_path / "presets/atmospheres").mkdir(parents=True)
    (tmp_path / "presets/atmospheres/thin.json").write_text(json.dumps(
        {"_description": "Thin haze", "now": {"atmosphere": {}}, "stack": [{"kind": "haze"}]}))
    catalog.build(tmp_path, thumbnails=False)
    out = tmp_path / "catalog"
    assert json.loads((out / "atmospheres.json").read_text())[0]["id"] == "thin"
    assert (out / "details.json").exists() and (out / "people.json").exists() and (out / "planes.json").exists()
    assert "## plane (" in (out / "index.md").read_text()
