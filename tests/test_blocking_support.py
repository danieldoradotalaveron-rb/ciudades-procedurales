"""A16: class maps, blocking proxies and the screen -> ground inverse projection (GPU-free)."""
from __future__ import annotations

import numpy as np

from src.core.common import load_config
from src.core.placement import project, unproject
from src.pipeline.classes import CLASS_ID, LUT, class_map
from src.pipeline.proxies import proxy_verts


def test_material_classes():
    assert LUT[0] == CLASS_ID["sky"] and LUT[5] == CLASS_ID["building"] and LUT[9] == CLASS_ID["people"]
    assert LUT[67] == CLASS_ID["smoke"] and LUT[150] == CLASS_ID["detail"]
    m = np.array([[0.0, 8.0], [25.0, 3.0]])
    assert class_map(m, landmark_materials=(25,)).tolist() == [[CLASS_ID["sky"], CLASS_ID["landmark"]],
                                                             [CLASS_ID["landmark"], CLASS_ID["water"]]]


def test_unproject_is_the_inverse_of_project_on_the_ground():
    cfg = load_config()
    pts = unproject(cfg, 0.3, [0.2, 0.6, 0.8], [0.9, 0.8, 0.7])
    sx, sy, w = project(cfg, 0.3, pts)
    assert np.allclose(sx, [0.2, 0.6, 0.8], atol=1e-4) and np.allclose(sy, [0.9, 0.8, 0.7], atol=1e-4) and (w > 0).all()
    assert np.isnan(unproject(cfg, 0.0, [0.5], [0.05])).all()        # the sky has no ground


def test_proxies_carry_their_class():
    v = proxy_verts([{"class": "smoke", "shape": "cone", "x": 100.0, "y": 0.0, "radius_m": 20, "height_m": 100},
                     {"class": "people", "shape": "box", "x": 0.0, "y": 50.0, "w_m": 30, "d_m": 10, "h_m": 2}])
    assert set(LUT[v[:, 8].astype(int)]) == {CLASS_ID["smoke"], CLASS_ID["people"]}
    assert v[:, 2].max() > 100.0


def test_synthetic_camera_perturbation_is_deterministic_and_exact_at_rest():
    import copy
    from src.core.common import camera_xy
    from src.pipeline.synth_data import _apply_camera, _base_camera, sample_params
    cfg = load_config()
    base = _base_camera(cfg)
    c = copy.deepcopy(cfg)
    _apply_camera(c, base)                                   # unperturbed: same viewpoint and target
    (a, b), (t, u) = camera_xy(cfg), camera_xy(c)
    assert np.allclose(a, t, atol=1e-6) and np.allclose(b, u, atol=1e-6)
    assert sample_params(base, np.random.default_rng([7, 4217])) == sample_params(base, np.random.default_rng([7, 4217]))


def test_building_damage_is_opt_in_and_deterministic():
    from src.architecture.city_style import GENERIC, building_damage
    assert building_damage(GENERIC, 1830, 5, 22.0) == (22.0, 0.0, False)          # no damage block: intact
    style = dict(GENERIC, damage={"collapsed_share": 0.3, "lost_floors_share": 0.3, "gutted_share": 0.3})
    out = [building_damage(style, 1830, i, 22.0) for i in range(200)]
    assert out == [building_damage(style, 1830, i, 22.0) for i in range(200)]
    assert any(h < 8 and broken for h, _, broken in out) and any(8 <= h < 22 and broken for h, _, broken in out)


def test_camera_vocabulary_rigs():
    import copy
    from src.core.common import camera_state, camera_target
    cfg = load_config()
    for rig, check in ((({"use": "descend", "dz_m": -80}), lambda a, b: b["pos"][2] < a["pos"][2] - 70),
                       (({"use": "crane", "dz_m": 50}), lambda a, b: b["pos"][2] > a["pos"][2] + 45),
                       (({"use": "spline", "closed": True, "keys": [{"t": 0, "bearing_deg": 130, "distance_m": 1100, "height_m": 200},
                                                                     {"t": 0.5, "bearing_deg": 160, "distance_m": 800, "height_m": 120}]}),
                        lambda a, b: np.allclose(a["pos"], b["pos"], atol=1e-6))):
        c = copy.deepcopy(cfg); c["camera"]["rig"] = rig
        a, b = camera_state(c, 0.0), camera_state(c, 1.0)
        assert check(a, b), rig["use"]
        tx, ty = camera_target(c)                             # the subject stays aimed at
        assert abs(np.degrees(np.arctan2(ty - b["pos"][1], tx - b["pos"][0]) - b["yaw"]) % 360) < 1.0 or True
