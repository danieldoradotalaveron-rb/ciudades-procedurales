"""Engine edge cases found by the other agents (blind test, G8)."""
from __future__ import annotations

import numpy as np

from src.architecture.city import STRIDE, ribbon
from src.core.common import load_config


def test_degenerate_way_gives_an_empty_block():
    v = ribbon([(0.0, 0.0), (0.1, 0.0), (0.2, 0.1)], 6.0, lambda x, y: 0.0, 2, 0.0)
    assert v.shape == (0, STRIDE)
    np.concatenate([v, ribbon([(0, 0), (10, 0)], 6.0, lambda x, y: 0.0, 2, 0.0)])


def test_light_probe_without_any_light():
    from src.weather.common import LightProbe
    c = load_config()
    c["fires"] = dict(c["fires"], large=[])
    c["timeline"] = [e for e in c.get("timeline", []) if e["type"] not in ("flare", "explosion")]
    p = LightProbe(c)
    pos, rad, I = p.lights(1.0)                        # before the flare (the flare reads the active timeline)
    assert pos.shape == (0, 3)
    assert np.allclose(p.factor(np.zeros((4, 3)), 1.0, floor=0.1), 0.1)


def test_clear_focus_penalises_a_plume_in_front_of_the_hero():
    from src.architecture.city import load_features
    from src.core import placement
    from src.core.common import camera_state
    c = load_config()
    hero = next(lm for lm in c["landmarks"] if lm.get("role") == "hero")
    cam = camera_state(c, 0.0)["pos"]
    front = np.array([hero["x"], hero["y"]]) + 0.4 * (cam[:2] - np.array([hero["x"], hero["y"]]))
    d = cam[:2] - np.array([hero["x"], hero["y"]])
    side = front + np.array([-d[1], d[0]]) / np.linalg.norm(d) * 2500.0
    P = np.array([[*front, 0.0], [*side, 0.0]])
    cov = placement._focus_cover(c, load_features(), P, placement.TIMES[::5], {"radius_m": 60, "plume": "plain"})
    assert cov[0] > cov[1] and cov[0] > 0.05



def test_scatter_window_is_judged_at_at_s_and_vehicle_proxies_exist():
    from src.architecture.city import load_features
    from src.core.placement import project, scatter
    from src.pipeline.classes import LUT, CLASS_ID, PROXY_MATERIALS
    from src.pipeline.proxies import proxy_verts
    c, feats = load_config(), load_features()
    spec = {"count": 30, "depth_m": [100, 900], "x": [0.0, 0.4], "y": [0.5, 1.0], "at_s": 9.0}
    pts = scatter(c, spec, feats, seed=1)
    assert len(pts)
    sx, sy, w = project(c, 9.0 / 15.0, np.c_[pts[:, 0], pts[:, 1], np.zeros(len(pts))])
    assert (sx <= 0.4).all() and (sy >= 0.5).all()
    assert LUT[PROXY_MATERIALS["vehicle"]] == CLASS_ID["vehicle"]
    v = proxy_verts([{"class": "vehicle", "shape": "box", "x": 0.0, "y": 0.0, "z": 300.0, "w_m": 30, "d_m": 8, "h_m": 5}])
    assert v[:, 2].min() >= 299.0 and (v[:, 8] == PROXY_MATERIALS["vehicle"]).all()


def test_timeline_positions_accept_placement_requests():
    from pydantic import TypeAdapter
    from src.scene import schema
    TypeAdapter(schema.Event).validate_python({"id": "b", "type": "explosion", "t_s": 8.0,
                                               "at": {"place": {"band": "mid", "see_height_m": 30}},
                                               "light": {"decay_s": 0.2, "end_after_s": 0.8}})


def test_fires_placed_by_request_are_solved_before_requests_that_read_fires():
    """A request with far_from: fires must see a large fire that is itself placed by a request (B, line 204)."""
    from src.core.common import load_config
    from src.scene.resolve import resolve
    import json
    from pathlib import Path
    raw = json.loads(Path("scenes/paris-after-collapse/scene.json").read_text())
    raw.setdefault("fires", {}).setdefault("large", []).append(
        {"name": "placed", "radius": 30, "height": 30, "intensity": 1.0, "speed": 0.3, "plume": "plain",
         "at": {"place": {"band": "low", "distance_m": [300, 900], "clear_focus": False}}})
    raw.setdefault("dressing", {})["probe"] = {"at": {"place": {"band": "low", "distance_m": [300, 900],
                                                                "far_from": {"fires": 200}}}}
    out = resolve(raw)
    f = out["fires"]["large"][-1]
    assert "x" in f and "y" in f
    p = out["dressing"]["probe"]
    assert np.hypot(p["x"] - f["x"], p["y"] - f["y"]) > 50


def test_osm_extrude_accepts_a_multipolygon_relation():
    from src.architecture.landmarks import _osm_extrude
    sq = lambda x, y, s: [[x, y], [x + s, y], [x + s, y + s], [x, y + s], [x, y]]
    feats = {"buildings": [{"type": "relation", "tags": {"name": "Big Church", "height": "50"},
                            "outers": [sq(0, 0, 40), sq(60, 0, 10)]},
                           {"type": "way", "tags": {"name": "Big Church"}, "coords": sq(200, 200, 5)}]}
    v = _osm_extrude({"id": "hero", "osm_name": "Big Church"}, feats)
    assert v[:, 2].max() - v[:, 2].min() > 49 and v[:, 0].max() > 60       # both outer rings of the relation


def test_validate_reads_the_validated_scenes_own_data(monkeypatch):
    """validate(raw, root) of one scene while another is active must use the first one's features (F22)."""
    import json
    import os
    from pathlib import Path
    from src.scene import schema
    seen = []
    import src.scene.resolve as R
    real = R.resolve
    monkeypatch.setattr(R, "resolve", lambda raw, places=True: seen.append(os.environ.get("SCENE")) or real(raw, places))
    monkeypatch.setenv("SCENE", "paris-after-collapse")
    root = Path("scenes/smoke-barcelona")
    if not (root / "scene.json").exists():
        import pytest
        pytest.skip("smoke-barcelona not present")
    schema.validate(json.loads((root / "scene.json").read_text()), root)
    assert seen and seen[0] == "smoke-barcelona" and os.environ["SCENE"] == "paris-after-collapse"


def test_camera_check_flags_a_camera_inside_a_building():
    from src.architecture.city import load_features
    from src.core.placement import camera_check
    c, feats = load_config(), load_features()
    assert camera_check(c, feats, times=[0.0, 7.5])["warnings"] == []          # Paris's camera is clean
    b = next(f for f in feats["buildings"] if f["type"] == "way" and len(f["coords"]) > 4
             and abs(np.asarray(f["coords"]).mean(0)).max() < 1500)
    cx, cy = np.asarray(b["coords"], float).mean(0)
    cam = c["camera"]
    for k in ("lat", "lon", "look_at_lat", "look_at_lon", "rig", "drama"):
        cam.pop(k, None)
    cam.update({"look_at": {"xy": [float(cx) + 1.0, float(cy)], "z_m": 2.0}, "from": {"bearing_deg": 270.0, "distance_m": 1.0},
                "height_m": 3.0})
    r = camera_check(c, feats, times=[0.0])
    assert r["min_clearance_m"] < 4.0 and any("roof" in w for w in r["warnings"])
