"""``cli layout --refine`` (src/agent/layout.py): detection of the point elements that cover the focus or the text and
the bounded re-layout of only those layers. GPU-free: the image step is injected, geometry is the evaluation."""
from __future__ import annotations

import json

import pytest

from src.agent import layout as L
from test_layout import synth, synthetic_features      # noqa: F401  (fixture)


@pytest.fixture
def scene(synth):
    cfg = L.load_scene(synth["raw"])
    feats = synthetic_features()
    return cfg, feats, L.Geometry(cfg, feats)


def _check(g, name, xy, radius=10.0):
    return {"name": name, "xy": list(xy), "radius_m": radius}


def test_element_in_front_of_the_landmark_covers_the_focus(scene):
    cfg, feats, g = scene
    # camera south of the landmark looking north: a point halfway covers it, one far to the side does not
    found = L.detect_covering(g, cfg, [_check(g, "press.truck", (0.0, -60.0), radius=40.0), _check(g, "press.police", (300.0, -60.0), radius=40.0)])
    assert [(f["evidence"]["element"], f["evidence"]["metric"], f["severity"]) for f in found
            if f["evidence"]["metric"] == "focus_covered"] == [("press.truck", "focus_covered", "alta")]


def test_element_behind_the_landmark_does_not_cover_it(scene):
    cfg, feats, g = scene
    found = L.detect_covering(g, cfg, [_check(g, "press.truck", (0.0, 300.0))])
    assert not [f for f in found if f["evidence"]["metric"] == "focus_covered"]


def test_fires_and_barricades_under_the_type_are_medium_not_high(scene):
    cfg, feats, g = scene
    patch, report = L.plan_layout(cfg, feats, geometry=g)
    for f in L.detect_covering(g, cfg, report["checks"]):
        if f["evidence"]["metric"] == "text_covered" and f["evidence"]["element"].startswith(L.TOLERATED_ON_TEXT):
            assert f["severity"] == "media"


def test_ban_moves_only_the_banned_layer(scene):
    cfg, feats, g = scene
    p0, r0 = L.plan_layout(cfg, feats, geometry=g)
    truck = next(c for c in r0["checks"] if c["name"] == "press.truck")
    p1, r1 = L.plan_layout(cfg, feats, geometry=g, ban={"press": [(*truck["xy"], 60.0)]})
    t1 = next(c for c in r1["checks"] if c["name"] == "press.truck")
    assert t1["xy"] != truck["xy"]
    assert p1["fires"] == p0["fires"] and p1["armour"] == p0["armour"]


class _Fake:
    """detect_covering that reports the truck as covering until it has moved away from where it first was."""

    def __init__(self, start_xy):
        self.start, self.calls = start_xy, 0

    def __call__(self, g, cfg, checks, times=None, frames_total=450):
        self.calls += 1
        truck = next((c for c in checks if c["name"] == "press.truck"), None)
        if truck is None or truck["xy"] != self.start:
            return []
        return [{"time_range_s": [0, 1], "component": "layers", "finding": "truck covers", "severity": "alta",
                 "evidence": {"metric": "focus_covered", "frames": [0, 10], "element": "press.truck", "layer": "press"}}]


def test_refine_moves_only_the_offending_layer_and_stops_clean(scene, monkeypatch):
    cfg, feats, g = scene
    p0, r0 = L.plan_layout(cfg, feats, geometry=g)
    start = next(c for c in r0["checks"] if c["name"] == "press.truck")["xy"]
    fake = _Fake(start)
    monkeypatch.setattr(L, "detect_covering", fake)
    patch, report = L.refine_layout(cfg, feats)
    rf = report["refine"]
    assert rf["clean"] and rf["stop"] == "clean" and len(rf["rounds"]) == 2
    assert rf["rounds"][0]["moved"] == ["press"] and rf["rounds"][0]["ban"]["press"]
    assert next(c for c in report["checks"] if c["name"] == "press.truck")["xy"] != start
    assert patch["fires"] == p0["fires"] and patch["armour"] == p0["armour"] and patch["weather"] == p0["weather"]
    assert patch["press"] != p0["press"]
    assert patch["crowds"]["exclusion_zones"] != p0["crowds"]["exclusion_zones"]       # derived from the moved props
    assert json.loads(json.dumps(patch)) == patch


def test_refine_budget_rounds(scene, monkeypatch):
    cfg, feats, g = scene

    def always(g_, cfg_, checks, times=None, frames_total=450):
        return [{"time_range_s": [0, 1], "component": "layers", "finding": "x", "severity": "alta",
                 "evidence": {"metric": "focus_covered", "frames": [0, 1], "element": "press.truck", "layer": "press"}}]
    monkeypatch.setattr(L, "detect_covering", always)
    _, report = L.refine_layout(cfg, feats, max_rounds=2)
    rf = report["refine"]
    assert not rf["clean"] and rf["stop"] == "max_rounds" and len(rf["rounds"]) == 3        # 2 fix rounds + the last look
    assert sum(1 for r in rf["rounds"] if r.get("moved")) == 2
    assert rf["budget"] == {"max_rounds": 2, "max_seconds": L.REFINE_SECONDS}


def test_refine_budget_seconds(scene, monkeypatch):
    cfg, feats, g = scene
    ticks = iter(range(0, 1000, 100))                                                       # each clock() call: +100 s

    def always(g_, cfg_, checks, times=None, frames_total=450):
        return [{"time_range_s": [0, 1], "component": "layers", "finding": "x", "severity": "alta",
                 "evidence": {"metric": "focus_covered", "frames": [0, 1], "element": "press.truck", "layer": "press"}}]
    monkeypatch.setattr(L, "detect_covering", always)
    _, report = L.refine_layout(cfg, feats, max_seconds=150, clock=lambda: next(ticks))
    assert report["refine"]["stop"] == "max_seconds" and not report["refine"]["clean"]


def test_refine_passes_the_image_findings_through_the_injected_step(scene):
    cfg, feats, g = scene
    seen = []

    def evaluate_fn(patch, rnd):
        seen.append((rnd, "press" in patch))
        return [{"component": "focus", "severity": "alta", "finding": "occluded",
                 "evidence": {"metric": "focus_visible", "frames": [10, 20]}}]
    _, report = L.refine_layout(cfg, feats, evaluate_fn=evaluate_fn)
    assert seen and seen[0] == (1, True)
    assert report["refine"]["rounds"][0]["image_findings"] == 1


def test_blocking_evaluator_skips_the_render_when_the_gpu_is_busy(synth):
    fn = L.blocking_evaluator(synth["raw"], frames=99, free_fn=lambda: False)
    assert fn({}, 1) == []


def test_command_has_the_refine_flags():
    from src.agent import commands
    import argparse
    mod = next(m for m in commands.discover() if m.NAME == "layout")
    p = argparse.ArgumentParser()
    mod.add_arguments(p)
    a = p.parse_args(["--refine", "--rounds", "2", "--max-seconds", "30", "--render", "--frames", "12"])
    assert (a.refine, a.rounds, a.max_seconds, a.render, a.frames) == (True, 2, 30.0, True, 12)
