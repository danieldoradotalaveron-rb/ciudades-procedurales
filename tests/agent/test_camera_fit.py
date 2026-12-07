"""Camera fit from the three keys (src/agent/camera_fit.py). GPU-free: synthetic tower, keys rendered from a known pose."""
from __future__ import annotations

import copy

import numpy as np
import pytest

from src.agent import camera_fit as CF
from src.agent import layout as L
from src.agent.patch import merge_patch
from test_layout import synth  # noqa: F401  (fixture)

TOWER_H = 120.0


@pytest.fixture
def world(synth):
    cfg = L.load_scene(synth["raw"])
    cfg["landmarks"][0]["height_m"] = TOWER_H
    cfg["camera"]["height_m"] = 150.0
    cfg["camera"]["look_at"]["z_m"] = 60.0
    cfg["camera"].pop("pitch_deg", None)
    cfg["camera"]["drama"] = {"enabled": True, "dolly_m": 10.0, "crane_m": 20.0, "lateral_m": 40.0, "pivot": [0.0, 0.0, 60.0]}
    cfg["camera"]["rig"] = {"use": "orbit_pivot"}
    cfg["text"] = {}
    hero = CF.Hero(CF.box_mesh(TOWER_H, 30.0), 0.0, 0.0, 0.0, 20.0, "test box")
    return cfg, hero


def _keys(cfg, hero, times=(2.5, 8.6, 12.4)):
    pb = CF.Problem(cfg, [{"id": f"k{i}", "t_s": t, "mask": np.zeros((192, 108), bool)} for i, t in enumerate(times)], hero)
    return [{"id": k["id"], "t_s": k["t_s"], "mask": CF.silhouette(cfg, hero, k["t"], pb.size)} for k in pb.keys]


def _perturbed(cfg):
    p = {"camera": {"from": {"bearing_deg": cfg["camera"]["from"]["bearing_deg"] + 25, "distance_m": 1250},
                    "vfov_deg": 46.0, "height_m": 190}}
    return merge_patch(cfg, p)


def test_recovers_a_pose_from_a_perturbed_start(world):
    truth, hero = world
    keys = _keys(truth, hero)
    start = _perturbed(truth)
    patch, rep = CF.fit_camera(start, keys, hero=hero, budget=700)
    assert rep["ok"] and rep["evaluations"] <= 700
    assert rep["mean_before"] < 0.7 and rep["mean_after"] >= 0.85 and rep["min_after"] >= 0.85
    assert rep["landmark_in_frame"] and rep["above_terrain"]
    assert patch["camera"]                                  # only camera values, plain JSON
    assert "loop_close" not in str(patch) and "modifiers" not in patch["camera"]


def test_deterministic(world):
    truth, hero = world
    keys = _keys(truth, hero)
    a = CF.fit_camera(_perturbed(truth), keys, hero=hero, budget=150)
    b = CF.fit_camera(_perturbed(truth), keys, hero=hero, budget=150)
    assert a[0] == b[0] and a[1]["keys"] == b[1]["keys"]


def test_unreachable_key_is_reported_not_raised(world):
    truth, hero = world
    keys = _keys(truth, hero)
    keys[1]["mask"] = np.zeros_like(keys[1]["mask"])
    keys[1]["mask"][:20, :30] = True                        # a corner blob: a tower cannot make it
    patch, rep = CF.fit_camera(_perturbed(truth), keys, hero=hero, budget=120)
    assert rep["ok"]
    row = rep["keys"][1]
    assert row["iou_after"] < CF.UNREACHABLE_IOU and "unreachable" in row and not row["meets"]


def test_empty_key_and_missing_landmark_do_not_crash(world):
    truth, hero = world
    keys = _keys(truth, hero)
    keys[0]["mask"] = np.zeros_like(keys[0]["mask"])
    _, rep = CF.fit_camera(truth, keys, hero=hero, budget=40)
    assert "the key has no black pixels" in rep["keys"][0].get("unreachable", "")
    cfg = copy.deepcopy(truth)
    cfg["landmarks"] = []
    patch, rep = CF.fit_camera(cfg, keys, budget=10)
    assert patch == {} and not rep["ok"] and rep["notes"]


def test_rig_parameters_come_from_the_module_schema(world):
    truth, hero = world
    pb = CF.Problem(truth, _keys(truth, hero), hero)
    names = [s["name"] for s in pb.specs]
    assert {"rig.orbit_pivot.dolly_m", "rig.orbit_pivot.crane_m", "rig.orbit_pivot.lateral_m"} <= set(names)
    assert not any("roll" in n or "shake" in n or "pivot" in n.split(".")[-1] for n in names)
    assert "look_at.z_m" in names and "from.bearing_deg" in names


def test_hero_in_frame_penalty(world):
    truth, hero = world
    pb = CF.Problem(truth, _keys(truth, hero), hero)
    tight = pb.x0()
    names = [s["name"] for s in pb.specs]
    tight[names.index("vfov_deg")] = 12.0
    tight[names.index("from.distance_m")] = 600.0
    assert pb.evaluate(tight)["viol"] > 0 and pb.evaluate(pb.x0())["viol"] == 0


def _feats(n=40):
    """A ring of synthetic buildings (OSM-like features, local metres) around the origin."""
    out = []
    for i in range(n):
        a = 2 * np.pi * i / n
        cx, cy = 260 * np.cos(a), 260 * np.sin(a)
        out.append({"type": "way", "id": 100 + i, "tags": {"building": "yes", "height": str(20 + 3 * (i % 5))},
                    "coords": [[cx - 20, cy - 20], [cx + 20, cy - 20], [cx + 20, cy + 20], [cx - 20, cy + 20], [cx - 20, cy - 20]]})
    return {"buildings": out}


def test_context_mass_from_features_is_deterministic_and_projects(world):
    truth, hero = world
    ctx, note = CF.build_context(truth, _feats(), hero)
    assert ctx is not None and ctx.n == 40 and "40 OSM buildings" in note
    size = (CF.RASTER_W, 192)
    m = ctx.mask(truth, 0.2, size)
    assert m.any() and m.mean() < 0.9
    ctx2, _ = CF.build_context(truth, _feats(), hero)
    assert np.array_equal(ctx.corners, ctx2.corners)
    assert CF.build_context(truth, {"buildings": []}, hero)[0] is None       # falls back to landmark-only
    assert "landmark alone" in CF.build_context(truth, None, hero)[1]


def test_proxy_with_context_scores_hero_and_mass_and_stays_deterministic(world):
    truth, hero = world
    ctx, _ = CF.build_context(truth, _feats(), hero)
    keys = _keys(truth, hero)
    pb_a, pb_b = CF.Problem(truth, keys, hero), CF.Problem(truth, keys, hero, ctx)
    ra, rb = pb_a.evaluate(pb_a.x0()), pb_b.evaluate(pb_b.x0())
    assert rb["iou_hero"] == ra["iou_hero"]                                  # the landmark term is unchanged
    a = CF.fit_camera(_perturbed(truth), keys, hero=hero, budget=60, context=ctx, min_gain=0.0)
    b = CF.fit_camera(_perturbed(truth), keys, hero=hero, budget=60, context=ctx, min_gain=0.0)
    assert a[0] == b[0] and a[1]["proxy"]["context"] == "osm buildings as clay mass"
    assert a[1]["proxy"]["validated"] is False and "NOT validated" in a[1]["proxy"]["note"]


def test_small_proxy_gains_are_not_written(world):
    truth, hero = world
    keys = _keys(truth, hero)
    patch, rep = CF.fit_camera(truth, keys, hero=hero, budget=80)            # already at the optimum: no gain
    assert patch == {}
    patch, rep = CF.fit_camera(_perturbed(truth), keys, hero=hero, budget=700, min_gain=0.99)
    assert patch == {} and any("margin" in n for n in rep["notes"])
    patch, rep = CF.fit_camera(_perturbed(truth), keys, hero=hero, budget=700)
    assert patch and rep["proxy"]["score_after"] > rep["proxy"]["score_before"] + CF.MIN_GAIN


def test_proxy_scores_and_write_refusal_exit_code_3(world, monkeypatch, capsys):
    truth, hero = world
    keys = _keys(truth, hero)
    pb = CF.Problem(truth, keys, hero)
    worse = {"camera": {"vfov_deg": 14.0}}
    before, after = CF.proxy_scores(pb, worse)
    assert after < before
    from types import SimpleNamespace
    from src.agent.commands import camera_fit as cmd
    rep = {"ok": True, "hero": "h", "evaluations": 1, "budget": 1, "keys": [], "mean_before": 0, "mean_after": 0, "min_before": 0,
           "min_after": 0, "landmark_in_frame": True, "above_terrain": True, "notes": [],
           "proxy": {"context": "landmark only", "validated": False, "score_before": before, "score_after": after}}
    monkeypatch.setattr(CF, "fit_scene", lambda *a, **k: (worse, rep))
    code = cmd.run(SimpleNamespace(slug="x", budget=10, render=False, write=True, out=None))
    err = capsys.readouterr().err
    assert code == 3 and "REFUSED" in err and "NOT validated" in err


def test_render_check_candidate_is_the_complete_scene(synth, monkeypatch):
    """Regression: the render check used to drop fires.large, so FrameContext raised KeyError: 'large'."""
    import sys
    import types
    from src.core import scene as core_scene
    raw = copy.deepcopy(synth["raw"])
    raw["fires"] = {**raw.get("fires", {}), "large": [{"at": {"xy": [10.0, 20.0]}, "intensity": 1.0}]}
    seen = []

    class FakeCtx:
        def __init__(self, cfg, stage=None):
            seen.append(cfg)
            assert cfg["fires"]["large"]                       # what static_geometry reads
            self.cfg = cfg

        def render_viewport(self, f):
            return np.zeros((192, 108, 3), np.uint8)

    monkeypatch.setitem(sys.modules, "src.render_frame", types.SimpleNamespace(FrameContext=FakeCtx))
    monkeypatch.setattr(core_scene, "paths", lambda *a, **k: types.SimpleNamespace(scene_json=synth["root"] / "scene.json"))
    cfg = L.load_scene(raw)
    keys = [{"id": f"k{i}", "t_s": t, "mask": np.ones((192, 108), bool)} for i, t in enumerate((2.5, 8.6, 12.4))]
    rep = CF.render_check(raw, cfg, keys, {"camera": {"vfov_deg": 30.0}}, [], free_fn=lambda: True)
    assert rep["used"] and len(seen) == 2                       # start + the patch
    assert seen[1]["camera"]["vfov_deg"] == 30.0 and seen[1]["fires"]["large"]


def test_fit_solutions_returns_distinct_ranked_solutions(world):
    truth, hero = world
    keys = _keys(truth, hero)
    sols, rep = CF.fit_solutions(_perturbed(truth), keys, 3, hero=hero, budget=120)
    assert 1 <= len(sols) <= 3 and rep["solutions"] == len(sols)
    assert [s["rank"] for s in sols] == list(range(1, len(sols) + 1))
    means = [s["mean_iou"] for s in sols]
    assert means == sorted(means, reverse=True)
    for s in sols:
        assert [k["id"] for k in s["keys"]] == ["k0", "k1", "k2"] and all(0 <= k["iou"] <= 1 for k in s["keys"])
        assert isinstance(s["patch"], dict) and "x" not in s
    flat = [str(s["patch"]) for s in sols]
    assert len(set(flat)) == len(flat)                       # distinct cameras
    again, _ = CF.fit_solutions(_perturbed(truth), keys, 3, hero=hero, budget=120)
    assert again == sols                                     # deterministic
    one, _ = CF.fit_solutions(_perturbed(truth), keys, 1, hero=hero, budget=120)
    assert len(one) == 1
