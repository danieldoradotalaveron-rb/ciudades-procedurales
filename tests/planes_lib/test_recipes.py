"""Plane recipes (presets/planes/*.json) and src.planes_lib: validity, determinism, seed/density behaviour, variety."""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from itertools import combinations
from pathlib import Path

import pytest

from src import planes_lib as pl

ROOT = Path(__file__).resolve().parents[2]
NAMES = pl.recipe_names()
def _smoke_scene():
    """A smoke scene (read-only): this checkout's, else the main checkout's (scenes are not in git)."""
    common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    for base in (ROOT, (ROOT / common).resolve().parent):
        found = sorted((base / "scenes").glob("smoke-*/scene.json"))
        if found:
            return found[0]
    return None


SMOKE = [p for p in [_smoke_scene()] if p]
# place names that must never appear in recipes (written in pieces so this file stays clean for the same grep)
PLACE_WORDS = tuple("".join(w) for w in (("barce", "lona"), ("sagr", "ada"), ("eixa", "mple"), ("cibe", "les"), ("mad", "rid"),
                                          ("pa", "ris"), ("eif", "fel"), ("manhat", "tan"), ("to", "kyo"), ("lis", "bon"),
                                          ("yo", "rk")))


def _total(x, key="count"):
    return sum(g[key] for g in x["details"]["groups"])


def test_at_least_fifteen_recipes_and_three_per_plane():
    assert len(NAMES) >= 15
    for plane in pl.PLANES:
        assert len(pl.list_recipes(plane)) >= 3, plane


def test_private_fixtures_are_not_listed():
    assert not [n for n in NAMES if n.startswith("_")]


@pytest.mark.parametrize("name", NAMES)
def test_recipe_is_valid_and_documented(name):
    r = pl.load_recipe(name)
    assert r["_description"].strip() and "\n" not in r["_description"]
    assert r["_plane"] in pl.PLANES
    assert name.startswith(r["_plane"] + "_")
    assert pl.validate_recipe(name) == []
    text = (ROOT / "presets" / "planes" / f"{name}.json").read_text().lower()
    assert not [w for w in PLACE_WORDS if w in text]


def test_validate_catches_bad_references():
    base = {"_description": "x", "_plane": "fg", "details": [{"generator": "rubble_heap", "preset": "small_concrete_heap",
                                                              "count": [1, 2]}]}
    assert pl.validate_recipe(base) == []
    for patch, needle in (({"_plane": "mid2"}, "_plane"), ({"_description": ""}, "_description"),
                          ({"nope": 1}, "unknown top-level"),
                          ({"details": [{"generator": "nope", "preset": "a", "count": [1, 2]}]}, "generator"),
                          ({"details": [{"generator": "rubble_heap", "preset": "nope", "count": [1, 2]}]}, "preset"),
                          ({"details": [{"generator": "rubble_heap", "preset": "small_concrete_heap", "count": [5, 2]}]}, "count"),
                          ({"people": [{"kind": "nope", "preset": "a"}]}, "kind"),
                          ({"events": [{"recipe": "nope", "t_frac": [0, 1]}]}, "event recipe"),
                          ({"pair_atmosphere": "nope"}, "pair_atmosphere"),
                          ({"layers": {"nope": {}}}, "layers")):
        bad = {**copy.deepcopy(base), **patch}
        assert any(needle in e for e in pl.validate_recipe(bad)), (patch, pl.validate_recipe(bad))


@pytest.mark.parametrize("name", NAMES)
def test_expansion_is_deterministic(name):
    assert pl.expand_recipe(name, 11, 0.8) == pl.expand_recipe(name, 11, 0.8)


@pytest.mark.parametrize("name", NAMES)
def test_expansion_is_seed_sensitive(name):
    outs = {json.dumps(pl.expand_recipe(name, s), sort_keys=True) for s in range(5)}
    assert len(outs) >= 4, "the same recipe with another seed must differ"


@pytest.mark.parametrize("name", NAMES)
def test_density_scales_counts_monotonically(name):
    for seed in (1, 2, 3):
        prev = None
        for d in (0.0, 0.25, 0.5, 0.75, 1.0):
            x = pl.expand_recipe(name, seed, d)
            cur = (_total(x), sum(p.get("patches", 0) for p in x["people"]), len(x["events"]))
            if prev:
                assert all(a <= b for a, b in zip(prev, cur)), (name, seed, d, prev, cur)
            prev = cur
    assert _total(pl.expand_recipe(name, 1, 0.0)) == 0
    assert pl.expand_recipe(name, 1, 0.0)["people"] == []


def test_density_out_of_range_rejected():
    with pytest.raises(ValueError):
        pl.expand_recipe(NAMES[0], 0, 1.5)


@pytest.mark.parametrize("name", NAMES)
def test_expanded_groups_use_a10_keys_and_plane_band(name):
    x = pl.expand_recipe(name, 5)
    lo, hi = pl.PLANE_DEPTHS[x["plane"]]
    allowed = {"generator", "preset", "params", "count", "depth_m", "on", "scale", "material", "spacing_m", "seed", "yaw",
               "x", "y", "clear_landmark_m", "plane"}
    for g in x["details"]["groups"]:
        assert set(g) <= allowed, set(g) - allowed
        assert isinstance(g["count"], int) and g["count"] > 0
        assert lo <= g["depth_m"][0] < g["depth_m"][1] <= hi
        assert g["scale"][0] <= g["scale"][1]
        assert isinstance(g["preset"], str)          # choices are resolved


def test_depth_override_and_event_time():
    x = pl.expand_recipe("mid_collapsed_block", 4, depth_m=(300, 500), duration_s=15)
    assert all(g["depth_m"] == [300.0, 500.0] for g in x["details"]["groups"])
    assert x["events"] and all(0 <= e["t_frac"] <= 1 and abs(e["t_s"] - e["t_frac"] * 15) < 1e-2 for e in x["events"])


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.skipif(not SMOKE, reason="smoke scene not available")
def test_expanded_groups_validate_in_a_scene(name):
    from src.scene.schema import validate
    raw = json.loads(SMOKE[0].read_text())
    for seed in (1, 2):
        scene = pl.merge_into_scene(raw, pl.expand_recipe(name, seed))
        err, _ = validate(scene, SMOKE[0].parent)
        assert err == [], err


def test_recipes_of_a_plane_differ_pairwise():
    for plane in pl.PLANES:
        sig = {}
        for r in pl.list_recipes(plane):
            rec = pl.load_recipe(r["name"])
            gens = frozenset(g["generator"] for g in rec.get("details", []))
            ranges = tuple(sorted((g["generator"], json.dumps(g["count"]), json.dumps(g["scale"]))
                                  for g in rec.get("details", [])))
            people = frozenset(json.dumps(g["kind"]) for g in rec.get("people", []))
            events = frozenset(json.dumps(g["recipe"]) for g in rec.get("events", []))
            sig[r["name"]] = (gens, ranges, people, events)
        for a, b in combinations(sig, 2):
            assert sig[a][1] != sig[b][1] or sig[a][2:] != sig[b][2:], (a, b)
            assert (sig[a][0], sig[a][2], sig[a][3]) != (sig[b][0], sig[b][2], sig[b][3]), (a, b)


def test_every_plane_uses_several_libraries():
    used = {"details": set(), "people": set(), "events": set(), "atm": set()}
    for n in NAMES:
        r = pl.load_recipe(n)
        used["details"] |= {g["generator"] for g in r.get("details", [])}
        used["people"] |= {k for g in r.get("people", []) for k in pl._options(g["kind"])}
        used["events"] |= {e for g in r.get("events", []) for e in pl._options(g["recipe"])}
        used["atm"] |= set(pl._options(r.get("pair_atmosphere")))
    assert len(used["details"]) >= 8 and len(used["people"]) >= 8 and len(used["events"]) >= 8 and len(used["atm"]) >= 8


def test_cli():
    def run(*a):
        return subprocess.run([sys.executable, "-m", "src.planes_lib", *a], cwd=ROOT, capture_output=True, text=True,
                              env={"PYTHONPATH": str(ROOT), "PATH": "/usr/bin:/bin"})
    p = run("list")
    assert p.returncode == 0 and "fg_street_after" in p.stdout
    assert "xfg_" not in run("list", "--plane", "far").stdout
    assert json.loads(run("show", NAMES[0]).stdout)["_plane"]
    out = json.loads(run("expand", "fg_street_after", "--seed", "2", "--density", "0.5").stdout)
    assert out["details"]["groups"] and out["density"] == 0.5
    assert run("expand", "nope").returncode == 2
