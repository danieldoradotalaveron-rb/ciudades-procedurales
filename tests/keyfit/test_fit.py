"""K1 fitter on a synthetic world (tests/keyfit/fakes.py): no engine, no GPU."""
from __future__ import annotations

import copy
import json

import numpy as np
import pytest

pytest.importorskip("cv2")

from src.keyfit.fit import DISTINCT_MIN, key_fit, pick_distinct
from src.keyfit.report import UNREACHABLE, build_report
from tests.keyfit.fakes import SynthWorld, base_cfg, keys_from

TRUE_CAM = {"from": {"bearing_deg": 180.0, "distance_m": 520.0}, "height_m": 70.0, "look_at": {"z_m": 60.0}, "vfov_deg": 28.0,
            "yaw_offset_deg": 0.0}
START_CAM = {"from": {"bearing_deg": 205.0, "distance_m": 700.0}, "height_m": 55.0, "look_at": {"z_m": 40.0}, "vfov_deg": 33.0,
             "yaw_offset_deg": 2.0}


def run(world, keys, cam=START_CAM, **kw):
    cfg = base_cfg(copy.deepcopy(cam))
    res = key_fit(world, cfg, keys, evals=kw.pop("evals", 240), **kw)
    return res, cfg, build_report(res, cfg, cfg, keys, "synth")


@pytest.fixture
def keys():
    return keys_from(SynthWorld(), TRUE_CAM)


def test_iou_improves_from_a_perturbed_start(hero_stub, keys):
    w = SynthWorld()
    res, cfg, rep = run(w, keys)
    sol = rep["solutions"][0]
    assert sol["mean_iou_before"] < 0.55
    assert sol["mean_iou_after"] > sol["mean_iou_before"] + 0.2 and sol["mean_iou_after"] >= 0.6
    assert all(k["iou_after"] > k["iou_before"] for k in sol["keys"])
    assert rep["evaluations"] <= 240 and rep["renders"] <= 3 * 240 + 12
    # the patch is camera parameters of the procedural engine only: the proxies are not written
    assert set(sol["patch"]) <= {"camera", "details"}
    assert "proxies" not in json.dumps(sol["patch"])
    json.dumps(rep)                                          # the report is JSON-able


def test_same_seed_same_result_other_seed_may_differ(hero_stub, keys):
    a = run(SynthWorld(), keys, evals=90, seed=11)[2]
    b = run(SynthWorld(), keys, evals=90, seed=11)[2]
    assert a["solutions"][0]["patch"] == b["solutions"][0]["patch"]
    assert a["solutions"][0]["score"] == b["solutions"][0]["score"]


def test_the_assignment_report_names_hero_mass_and_classes(hero_stub, keys):
    rep = run(SynthWorld(), keys, evals=30)[2]
    for k in rep["keys"]:
        labels = {a["label"]: a for a in k["assignments"]}
        assert any(a["hero"] and a["class"] == "landmark" for a in k["assignments"])
        assert labels["mass_low_wide"]["class"] == "building" and labels["mass_low_wide"]["element"] is None
        assert set(k["counted_classes"]) == {"landmark", "building"}


def test_an_element_the_scene_lacks_gets_a_proxy_that_covers_it(hero_stub):
    true_world = SynthWorld(extra={2: [(0.0, 60.0, 110.0, 40.0, 70.0, "smoke")]})      # a plume only in the third key
    keys = keys_from(true_world, TRUE_CAM)
    res, cfg, rep = run(SynthWorld(), keys, cam=TRUE_CAM, evals=200)
    assert [p["key"] for p in rep["proxies"]] == ["k3"] and rep["proxies"][0]["class"] == "smoke"
    sol = rep["solutions"][0]
    k3 = sol["keys"][2]
    assert k3["iou_after"] > k3["iou_after_real"] + 0.02            # the stand-in covers what the scene does not draw
    req = sol["layout_requests"][0]
    assert req["key"] == "k3" and req["at_s"] == [10.0] and req["place"]["at_s"] == [10.0]
    assert req["class"] == "smoke" and req["element"] and req["place"]["distance_m"][0] < req["place"]["distance_m"][1]
    # each key renders with the proxies of its own blobs only
    w = SynthWorld()
    run(w, keys, cam=TRUE_CAM, evals=40)
    assert {n for k, n in w.calls if k in (0, 1)} == {0} and any(n == 1 for k, n in w.calls if k == 2)


def test_unreachable_key_is_reported_with_the_nearest_alternative(hero_stub):
    keys = keys_from(SynthWorld(), TRUE_CAM)
    gap = keys[1]["mask"].copy()
    gap[100:, 45:] = False                                   # a gap the clay city cannot open: the scene draws it
    keys[1] = {**keys[1], "mask": gap}
    rep = run(SynthWorld(), keys, cam=TRUE_CAM, evals=120)[2]
    sol = rep["solutions"][0]
    bad = sol["keys"][1]
    assert not bad["meets"] and UNREACHABLE in bad
    u = bad[UNREACHABLE]
    assert u["best_iou"] == bad["iou_after"] and u["nearest_alternative"]["iou"] == bad["iou_after"]
    assert u["scene_draws_outside_key"] and u["suggestions"]
    assert all(UNREACHABLE not in k for k in (sol["keys"][0], sol["keys"][2]))


def test_n_returns_distinct_solutions_sorted_by_score(hero_stub, keys):
    res, cfg, rep = run(SynthWorld(), keys, evals=240, n=3)
    sols = rep["solutions"]
    assert 2 <= len(sols) <= 3
    assert [s["score"] for s in sols] == sorted((s["score"] for s in sols), reverse=True)
    pb = res["problem"]
    xs = [s["x"] for s in res["solutions"]]
    lo = np.array([b[0] for b in pb.bounds])
    span = np.array([b[1] - b[0] for b in pb.bounds])
    for i in range(len(xs)):
        for j in range(i):
            d = np.sqrt(np.mean(((xs[i] - xs[j]) / span) ** 2))
            assert d >= DISTINCT_MIN - 1e-9
    assert len({json.dumps(s["patch"], sort_keys=True) for s in sols}) == len(sols)


def test_pick_distinct_prefers_score_and_skips_neighbours():
    b = [(0.0, 1.0)] * 3
    cands = [(0.9, np.array([0.5, 0.5, 0.5])), (0.89, np.array([0.51, 0.5, 0.5])), (0.5, np.array([0.1, 0.9, 0.1]))]
    assert pick_distinct(cands, b, 2) == [0, 2]


def test_dry_run_renders_nothing(hero_stub, keys):
    w = SynthWorld()
    res = key_fit(w, base_cfg(copy.deepcopy(START_CAM)), keys, dry=True)
    assert w.renders == 0 and res["problem"] is None and res["solutions"] == []
    rep = build_report(res, base_cfg(), base_cfg(), keys)
    assert rep["dry"] and rep["keys"][0]["assignments"]


def test_render_budget_is_capped(hero_stub, keys):
    w = SynthWorld()
    res = key_fit(w, base_cfg(copy.deepcopy(START_CAM)), keys, evals=400, max_renders=150)
    assert res["renders"] <= 150 + 6 and w.renders <= 150 + 12
