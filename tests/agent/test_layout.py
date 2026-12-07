"""Auto-layout of the layer blocks (src/agent/layout.py): GPU-free, on the real features of the reference scene when
they are present and on a hand-built synthetic scene always."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.agent import layout as L

SLUG = "paris-after-collapse"
ROOT = Path(__file__).resolve().parents[2]
SCENE_DIR = ROOT / "scenes" / SLUG
FEATURES = SCENE_DIR / "data" / "features_local.json"
needs_reference = pytest.mark.skipif(
    not (FEATURES.exists() and (SCENE_DIR / "scene.json").exists()),
    reason=f"reference scene data not present ({FEATURES}): run `cli fetch` or use the main checkout")


# ----------------------------------------------------------------------------- the reference scene
@pytest.fixture(scope="module")
def reference():
    from src.core import scene as S
    before = S.active_slug()
    S.set_scene(SLUG)
    raw = json.loads((SCENE_DIR / "scene.json").read_text())
    feats = json.loads(FEATURES.read_text())
    cfg = L.load_scene(raw)
    patch, report = L.plan_layout(cfg, feats)
    yield {"raw": raw, "feats": feats, "cfg": cfg, "patch": patch, "report": report}
    S.set_scene(before)


@needs_reference
def test_reference_blocks_come_back(reference):
    patch, report = reference["patch"], reference["report"]
    assert report["skipped"] == [], report["skipped"]
    assert set(patch) >= {"crowds", "press", "rave", "armour", "fires", "drones", "dieselpunk", "hero_pass",
                          "horizon", "weather"}
    assert {"arena", "fronts", "streams", "runner_corridors", "marches", "bridge", "convoy", "far_masses"} <= set(patch["crowds"])
    assert 2 <= len(patch["crowds"]["marches"]) <= 4
    assert 3 <= len(patch["fires"]["large"]) <= 5
    centre = patch["rave"]["centre"]                     # a request, or the point solved with the fires known
    assert isinstance(centre, list) or "place" in centre


@needs_reference
def test_reference_everything_in_frame_and_off_the_text(reference):
    checks = reference["report"]["checks"]
    assert len(checks) >= 8
    assert [c["name"] for c in checks if not c["in_frame"]] == []
    on_text = [c["name"] for c in checks if c["on_text"] and not c["name"].startswith(("fires", "press.barricade"))]
    assert on_text == []
    # an independent recomputation with the render-side projection (src/rave/placement.project)
    from src.rave.placement import project
    cfg = reference["cfg"]
    for c in checks:
        z = float(L.Geometry(cfg, reference["feats"]).ground(*c["xy"])) + 1.5
        for t in (0.0, 4.0, 8.0, 12.0, 14.5):
            sx, sy, d = project(cfg, t, [[c["xy"][0], c["xy"][1], z]])[0]
            assert d > 0 and -0.02 < sx < 1.02 and -0.02 < sy < 1.02, (c["name"], t, sx, sy)


@needs_reference
def test_reference_arena_is_in_a_park_and_near_the_real_one(reference):
    patch, raw = reference["patch"], reference["raw"]
    a = patch["crowds"]["arena"]
    O, u, n, length = L._arena_frame(a)
    parks = [np.asarray(r, np.float32) for f in reference["feats"]["land"]
             if f["tags"].get("leisure") in ("park", "garden") for r in L._rings(f)]
    pts = [O + u * s * length for s in (0.2, 0.3, 0.4, 0.5)]
    assert any(cv2.pointPolygonTest(p, (float(x), float(y)), False) >= 0 for p in parks for x, y in pts)
    real = raw["crowds"]["arena"]
    d_origin = float(np.hypot(*(np.array(a["origin"]) - np.array(real["origin"]))))
    L_real = float(np.hypot(*(np.array(real["toward"]) - np.array(real["origin"]))))
    assert d_origin < 0.25 * L_real, d_origin
    assert abs(length / L_real - 1.0) < 0.2


@needs_reference
def test_reference_press_and_fires_are_close_to_the_authored_ones(reference):
    patch, raw = reference["patch"], reference["raw"]
    cfg = reference["cfg"]
    g = L.Geometry(cfg, reference["feats"])
    # compare in screen space (distances in frame fractions), not bit by bit
    real = raw["press"]["layout"]
    for key in ("statue", "truck", "police"):
        a = g.cam[:2] + g.fwd * patch["press"]["layout"][key][0] + g.right * patch["press"]["layout"][key][1]
        b = g.cam[:2] + g.fwd * real[key][0] + g.right * real[key][1]
        sa, sb = g.screen([a]), g.screen([b])
        assert math.hypot(sa[0][0] - sb[0][0], sa[1][0] - sb[1][0]) < 0.15, key
    assert patch["fires"]["large"][-1]["at"] == {"event": "blast_1"}


@needs_reference
def test_reference_merged_scene_validates(reference):
    from src.scene.schema import validate
    merged = L_merge(L.merge_owned_free(reference["raw"]), reference["patch"])
    err, _ = validate(merged, SCENE_DIR)
    assert err == [], err


@needs_reference
def test_proportions_file_matches_the_reference_scene(reference):
    from src.core.common import load_config
    derived = L.derive_proportions(load_config(), reference["feats"])
    assert json.loads(json.dumps(derived)) == L.load_proportions()
    blob = json.dumps(L.load_proportions()).lower()
    for word in ("paris", "eiffel", "champ", "trocad", "iena", "seine"):
        assert word not in blob


def L_merge(base, patch):
    from src.agent.patch import merge_patch
    return merge_patch(base, patch)


# ----------------------------------------------------------------------------- a small synthetic scene
def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def _way(i, coords, **tags):
    return {"id": i, "type": "way", "tags": tags, "coords": coords}


def synthetic_features(park=True, streets=True, bridge=True):
    f = {"buildings": [_way(1000 + k, _rect(x, y, x + 40, y + 40), building="yes")
                       for k, (x, y) in enumerate([(-420, -300), (-420, -200), (330, -300), (330, -150), (-300, 100)])],
         "roads": [], "land": [], "landmarks": []}
    if park:
        f["land"].append(_way(1, _rect(-110, -640, 110, -120), leisure="park", name="Test Park"))
    if streets:
        f["roads"] += [_way(10, [[-700, -330], [0, -330], [700, -330]], highway="primary", name="Cross Street"),
                       _way(11, [[70, -700], [70, -300], [70, 300]], highway="secondary", name="Long Avenue"),
                       _way(12, [[-200, -700], [-60, -450], [150, -250]], highway="tertiary", name="Diagonal Road"),
                       _way(13, [[-80, -700], [-80, -100], [-80, 300]], highway="residential", name="Side Road")]
    if bridge:
        f["roads"].append(_way(20, [[-120, -230], [0, -230], [120, -230]], highway="primary", bridge="yes",
                               name="Test Bridge"))
    return f


@pytest.fixture
def synth(tmp_path, monkeypatch):
    import cv2 as cv
    from src.agent.new_scene import create_scene
    from src.core import common
    monkeypatch.setattr(common, "terrain_height", lambda x, y: np.zeros_like(np.asarray(x, np.float64)) + 0.0)
    keys = []
    for i in range(3):
        im = np.full((1920, 1080), 255, np.uint8)
        im[400:1500, 200 + 150 * i:500 + 150 * i] = 0
        cv.imwrite(str(tmp_path / f"in{i}.png"), im)
        keys.append(str(tmp_path / f"in{i}.png"))
    res = create_scene("synth", keys, "Nowhere", latlon=(10.0, 20.0), geocoder=lambda p: {"lat": 10.0, "lon": 20.0},
                       scenes_root=tmp_path / "scenes")
    root = tmp_path / "scenes" / "synth"
    raw = json.loads((root / "scene.json").read_text())
    raw["landmarks"] = [{"id": "lm", "type": "dome", "at": {"xy": [0.0, 0.0]}, "role": "hero"}]
    raw["camera"] = {k: v for k, v in raw["camera"].items() if k not in ("lat", "lon", "look_at_lat", "look_at_lon")}
    raw["camera"]["look_at"] = {"landmark": "lm", "z_m": 40.0}
    raw["camera"]["from"] = {"bearing_deg": 180.0, "distance_m": 1000.0}
    raw["camera"]["height_m"] = 200.0
    raw["camera"]["vfov_deg"] = 40.0
    raw["camera"]["pitch_deg"] = -7.0
    raw["camera"]["drama"]["pivot"] = [0.0, 0.0, 40.0]
    return {"raw": raw, "root": root}


def _plan(synth, **feat_kw):
    cfg = L.load_scene(synth["raw"])
    return cfg, L.plan_layout(cfg, synthetic_features(**feat_kw))


def test_synthetic_scene_gets_valid_blocks(synth):
    from src.scene.schema import validate
    cfg, (patch, report) = _plan(synth)
    assert report["skipped"] == [], report["skipped"]
    assert [c["name"] for c in report["checks"] if not c["in_frame"]] == []
    arena = patch["crowds"]["arena"]
    assert abs(arena["origin"][0]) < 120 and arena["origin"][1] < -100             # the park, behind the camera side
    assert patch["crowds"]["bridge"]["osm_name_contains"] == "Test Bridge"
    names = {m["osm_names"][0] for m in patch["crowds"]["marches"]}
    assert 2 <= len(names) <= 4 and names <= {"Cross Street", "Long Avenue", "Diagonal Road", "Side Road"}
    assert patch["armour"]["fallback_path"] and patch["crowds"]["convoy"]["path"]
    merged = L_merge(L.merge_owned_free(synth["raw"]), patch)
    err, _ = validate(merged, synth["root"])
    assert err == [], err
    assert json.loads(json.dumps(patch)) == patch                                    # plain JSON


def test_synthetic_explosion_without_a_position_is_placed(synth):
    for e in synth["raw"]["timeline"]:
        if e["type"] == "explosion":
            e.pop("at")
    cfg, (patch, report) = _plan(synth)
    boom = next(e for e in patch["timeline"] if e["type"] == "explosion")
    assert "xy" in boom["at"]
    assert patch["fires"]["large"][-1]["at"] == {"event": boom["id"]}


def test_missing_prerequisites_are_skipped_not_invented(synth):
    cfg, (patch, report) = _plan(synth, park=False, streets=False, bridge=False)
    reasons = {s["layer"]: s["reason"] for s in report["skipped"]}
    for key in ("crowds.arena", "crowds.fronts", "crowds.marches", "crowds.bridge", "armour", "crowds.convoy"):
        assert key in reasons and reasons[key], key
    c = patch.get("crowds", {})
    assert not ({"arena", "fronts", "marches", "bridge", "convoy"} & set(c))
    assert "armour" not in patch or "fallback_path" not in patch["armour"]
    assert "weather" in patch and "landed" not in patch["weather"].get("leaflets", {})   # needs an arena axis


def test_cli_command_is_discovered():
    from src.agent import commands
    mod = next(m for m in commands.discover() if m.NAME == "layout")
    assert mod.NEEDS_SCENE is True and callable(mod.run)


def _explosion(raw):
    return next(e for e in raw["timeline"] if e["type"] == "explosion")


def test_fixed_explosion_out_of_frame_is_moved_to_an_in_frame_ground_point(synth):
    _explosion(synth["raw"])["at"] = {"xy": [6000.0, 6000.0]}
    cfg = L.load_scene(synth["raw"])
    patch, report = L.plan_layout(cfg, synthetic_features())
    boom = next(e for e in patch["timeline"] if e["type"] == "explosion")
    assert boom["at"].get("xy") != [6000.0, 6000.0]
    xy = boom["at"].get("xy") or [c for c in report["checks"] if c["name"] == "fires.explosion"][0]["xy"]
    g = L.Geometry(cfg, synthetic_features())
    v = g.visibility(xy, boom["t_s"])
    assert v["in_frame"] and not v["on_text"]
    assert any("explosion" in n and ("moved" in n or "solver" in n) for n in report["notes"])
    assert [c for c in report["checks"] if c["name"] == "fires.explosion"][0]["xy"] == [round(float(c), 1) for c in xy]
    assert patch["fires"]["large"][-1]["at"] == {"event": boom["id"]} or any(f.get("event") == "explosion" for f in patch["fires"]["large"])


def test_visible_explosion_is_left_alone(synth):
    cfg = L.load_scene(synth["raw"])
    g = L.Geometry(cfg, synthetic_features())
    ev = _explosion(synth["raw"])
    spot = g.pick_visible_at(ev["t_s"], g.tgt, avoid=())
    assert spot is not None
    ev["at"] = {"xy": [round(c, 1) for c in spot["xy"]]}
    patch, report = L.plan_layout(L.load_scene(synth["raw"]), synthetic_features())
    assert "timeline" not in patch or _explosion(patch)["at"]["xy"] == ev["at"]["xy"]
    assert not any("explosion" in n and "moved" in n for n in report["notes"])


def test_building_mass_between_camera_and_point_occludes_it(synth):
    cfg = L.load_scene(synth["raw"])
    feats = synthetic_features()
    g0 = L.Geometry(cfg, feats)
    p = np.asarray(g0.tgt) + (np.asarray(g0.cam[:2]) - np.asarray(g0.tgt)) * 0.3      # a point between target and camera
    t = 5.0
    cam = np.asarray(g0._common.camera_state(cfg, t / L.LOOP_S)["pos"][:2])
    mid = p + (cam - p) * 0.5
    wall = _way(900, _rect(mid[0] - 60, mid[1] - 60, mid[0] + 60, mid[1] + 60), building="yes", height="400")
    g1 = L.Geometry(cfg, {**feats, "buildings": [wall]})
    g0 = L.Geometry(cfg, {**feats, "buildings": []})
    assert g1.occluded(p, t) and not g0.occluded(p, t)


def test_report_lists_visibility_per_layer_at_key_times(synth):
    cfg = L.load_scene(synth["raw"])
    _, report = L.plan_layout(cfg, synthetic_features())
    vis = report["visibility"]
    assert vis["key_times_s"] == [k["t_s"] for k in cfg["keys"]]
    assert "fires" in vis["layers"] and vis["layers"]["fires"]["elements"] >= 3
    k = f"{vis['key_times_s'][0]:g}s"
    assert 0 <= vis["layers"]["fires"]["visible_at"][k] <= vis["layers"]["fires"]["elements"]
    assert "at_event" in vis["elements"]["fires.explosion"]["times"]
    assert json.loads(json.dumps(vis)) == vis


# ----------------------------------------------------------------------------- placement requests (fake solver)
class FakeSolver:
    """Records the requests; fails with the engine's error for the first ``fail`` calls (or always)."""

    def __init__(self, fail=0, always=False):
        self.calls, self.fail, self.always = [], fail, always

    def __call__(self, cfg, request, feats):
        self.calls.append(copy.deepcopy(request))
        if self.always or len(self.calls) <= self.fail:
            raise ValueError(f"placement {request}: no candidate ground in view")
        n = len(self.calls)
        return (200.0 * n - 400.0, -300.0 - 20.0 * n), [{"fits": True, "visible": 1.0}]


def _plan_with(synth, solver, **kw):
    cfg = L.load_scene(synth["raw"])
    return cfg, L.plan_layout(cfg, synthetic_features(**kw), solver=solver)


def test_fires_blast_and_rave_are_requests_with_moments_and_heights(synth):
    for e in synth["raw"]["timeline"]:
        if e["type"] == "explosion":
            e.pop("at", None)
    solver = FakeSolver()
    cfg, (patch, report) = _plan_with(synth, solver)
    keys = [k["t_s"] for k in cfg["keys"]]
    boom = next(e for e in patch["timeline"] if e["type"] == "explosion")
    assert "xy" in boom["at"]                                          # the timeline schema takes no request: solved here
    req = next(c for c in solver.calls if c.get("see_height_m") == 30.0)
    assert req["at_s"] == [boom["t_s"], boom["t_s"] + 0.5, boom["t_s"] + 1.0]
    fixed = [f for f in patch["fires"]["large"] if "place" in f.get("at", {})]
    assert fixed, "the fires carry placement requests"
    for f in fixed:
        assert f["at"]["place"]["at_s"] == keys and 20 <= f["at"]["place"]["see_height_m"] <= 40
        assert "x" not in f and "y" not in f
    assert set(keys) <= set(solver.calls[-1]["at_s"])                  # the rave: the key times (and the event)
    assert patch["rave"]["centre"] == [round(c, 1) for c in patch["rave"]["centre"]]      # the fires are requests: a solved point
    assert json.loads(json.dumps(patch)) == patch


def test_unresolvable_request_is_relaxed_in_bounded_steps(synth):
    solver = FakeSolver(fail=2)
    cfg, (patch, report) = _plan_with(synth, solver)
    assert any("relaxed 2 step" in n for n in report["notes"])
    first = solver.calls[0]
    third = solver.calls[2]                                            # the first request that resolved
    assert third["x"][0] < first["x"][0] and third["x"][1] > first["x"][1]
    assert third["see_height_m"] < first["see_height_m"]
    written = patch["fires"]["large"][0]["at"]["place"]
    assert written != first and written == third


def test_nothing_resolves_means_fixed_fires_and_no_rave_not_a_broken_request(synth):
    solver = FakeSolver(always=True)
    cfg, (patch, report) = _plan_with(synth, solver)
    assert len(solver.calls) <= (L.MAX_RELAX + 1) * 12                 # bounded: per request, MAX_RELAX + 1 attempts
    assert "rave" not in patch or "centre" not in patch.get("rave", {})
    assert any(s["layer"] == "rave" and s["reason"] for s in report["skipped"])
    for f in patch["fires"]["large"]:
        assert "place" not in f.get("at", {}) and ("x" in f or "event" in f.get("at", {}))
    assert "place" not in json.dumps(patch.get("timeline", []))               # never a request in the timeline


def test_relaxation_sequence_only_loosens(synth):
    lay = L.Layout(L.load_scene(synth["raw"]), synthetic_features())
    req = {"x": [0.4, 0.6], "y": [0.5, 0.6], "see_height_m": 30.0, "dark": True, "far_from": {"fires": 80}}
    seq = list(lay.relaxations(req))
    assert len(seq) == L.MAX_RELAX + 1 and seq[0] == req
    for a, b in zip(seq, seq[1:]):
        assert b["x"][0] <= a["x"][0] and b["x"][1] >= a["x"][1] and b["see_height_m"] <= a["see_height_m"]
    assert "dark" not in seq[-1] and "far_from" not in seq[-1]


def test_street_grid_without_parks_gets_a_street_arena_and_valid_crowds(synth):
    from src.scene.schema import validate
    cfg, (patch, report) = _plan(synth, park=False)                        # streets, no park or plaza
    assert report["arena"] == "street_fallback"
    assert any("arena: street_fallback" in n for n in report["notes"])
    assert not [s for s in report["skipped"] if s["layer"] in ("crowds.arena", "crowds.fronts")]
    crowds = patch["crowds"]
    assert {"arena", "fronts"} <= set(crowds)
    O, T = np.asarray(crowds["arena"]["origin"]), np.asarray(crowds["arena"]["toward"])
    assert np.hypot(*(T - O)) >= L.STREET_ARENA_MIN_LEN_M
    g = L.Geometry(cfg, synthetic_features(park=False))
    assert g.in_frame(O, L.CROWD)[0] and g.in_frame(T, L.FRAME)[0]
    # the origin lies on one of the synthetic streets, between the camera and the landmark
    streets = [(-700, -330, 700, -330), (70, -700, 70, 300), (-80, -700, -80, 300), (-200, -700, -60, -450), (-60, -450, 150, -250)]
    def d(seg):
        x0, y0, x1, y1 = seg
        p = np.array([x1 - x0, y1 - y0], float); q = O - (x0, y0)
        t = np.clip(q @ p / (p @ p), 0, 1)
        return float(np.hypot(*(q - t * p)))
    assert min(d(s) for s in streets) < 15.0, O
    for f in crowds["fronts"]:
        assert f["half_width_m"] > 0
    assert report["scale"]["arena"] == pytest.approx(
        float(np.clip(np.hypot(*(T - O)) / L.load_proportions()["ref"]["arena_len_m"], *L.CLAMP_K)), abs=1e-2)
    merged = L_merge(L.merge_owned_free(synth["raw"]), patch)
    err, _ = validate(merged, synth["root"])
    assert err == [], err
    assert json.loads(json.dumps(patch)) == patch
    assert [c["name"] for c in report["checks"] if not c["in_frame"]] == []


def test_a_park_still_wins_over_the_street_fallback(synth):
    cfg, (patch, report) = _plan(synth)
    assert report["arena"] == "open_space" and abs(patch["crowds"]["arena"]["origin"][0]) < 120


def test_no_street_either_still_skips_the_arena(synth):
    cfg, (patch, report) = _plan(synth, park=False, streets=False, bridge=False)
    assert report["arena"] is None and "no street" in next(s["reason"] for s in report["skipped"] if s["layer"] == "crowds.arena")


def test_street_width_from_tags():
    assert L.street_width({"width": "12.5 m"}) == 12.5
    assert L.street_width({"lanes": "4"}) == pytest.approx(13.2)
    assert L.street_width({"highway": "primary"}) == L.STREET_WIDTH_M["primary"]
    assert L.street_width({"highway": "weird"}) == 6.0


def test_cli_layout_without_fetch_exits_2_with_a_message(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from src.agent import commands
    import src.core.scene as core
    mod = next(m for m in commands.discover() if m.NAME == "layout")
    monkeypatch.setattr(core, "paths", lambda slug: SimpleNamespace(root=tmp_path))
    rc = mod.run(SimpleNamespace(slug="x", refine=False, proportions=None, write=False, out=None))
    assert rc == 2 and "run `cli fetch x` first" in capsys.readouterr().err
