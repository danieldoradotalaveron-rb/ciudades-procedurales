"""The declarative timeline: references resolve, and moving an event moves what hangs off it (GPU-free)."""
from __future__ import annotations

import copy
import json

import pytest

from src.core.scene import paths
from src.scene.resolve import resolve
from src.timeline import Timeline


def _raw():
    return json.loads(paths("paris-after-collapse").scene_json.read_text())


def _blast_fire(cfg):
    return next(f for f in cfg["fires"]["large"] if f.get("event") == "explosion")


def test_paris_references_resolve_to_the_authored_numbers():
    c = resolve(_raw())
    f = _blast_fire(c)
    assert (f["x"], f["y"], f["grow_start_s"], f["grow_end_s"]) == (-135, 465, 8.6, 9.1)
    assert c["camera"]["drama"]["kicks"][0]["t_s"] == 8.6
    tl = Timeline(c["timeline"])
    assert tl["wave"]["return_s"] == 8.6 and tl["tower_fail"]["return_s"] == 8.6


def test_moving_the_blast_moves_fire_kick_flash_and_returns():
    raw = _raw()
    moved = copy.deepcopy(raw)
    e = next(e for e in moved["timeline"] if e["id"] == "blast_1")
    e["t_s"] = 10.0
    e["at"] = {"xy": [200.0, -50.0]}
    c = resolve(moved)
    f = _blast_fire(c)
    assert (f["x"], f["y"], f["grow_start_s"], f["grow_end_s"]) == (200.0, -50.0, 10.0, 10.5)
    assert c["camera"]["drama"]["kicks"][0]["t_s"] == 10.0
    tl = Timeline(c["timeline"])
    assert tl["wave"]["return_s"] == 10.0
    from src.events import flash_amount
    assert flash_amount(c, 10.1) > 0.1 and flash_amount(resolve(raw), 10.1) == 0.0


def test_bad_references_are_reported():
    raw = _raw()
    raw["camera"]["drama"]["kicks"][0]["t_s"] = {"event": "nope"}
    with pytest.raises(ValueError, match="nope"):
        resolve(raw)
    with pytest.raises(ValueError, match="unknown type"):
        Timeline([{"id": "x", "type": "earthquake", "t_s": 1.0}])



def test_place_requests_resolve_through_the_solver():
    raw = _raw()
    raw["rave"]["centre"] = {"place": {"band": "low", "x": [0.55, 0.92], "on": "open", "distance_m": [350, 800]}}
    raw["landmarks"].append({"id": "extra", "type": "eiffel", "at": {"place": {"band": "mid", "on": "road"}}})
    c = resolve(raw)
    assert isinstance(c["rave"]["centre"], list) and len(c["rave"]["centre"]) == 2
    lm = c["landmarks"][-1]
    assert "at" not in lm and isinstance(lm["x"], float)


def test_layers_can_point_at_an_event_placed_by_the_solver():
    raw = _raw()
    e = next(e for e in raw["timeline"] if e["id"] == "blast_1")
    e["at"] = {"place": {"band": "mid", "x": [0.55, 0.75], "on": "road"}}
    c = resolve(raw)
    blast = next(e for e in c["timeline"] if e["id"] == "blast_1")
    f = _blast_fire(c)
    assert "xy" in blast["at"] and (f["x"], f["y"]) == tuple(blast["at"]["xy"])
    unsolved = resolve(raw, places=False)
    assert "place" in next(e for e in unsolved["timeline"] if e["id"] == "blast_1")["at"]
