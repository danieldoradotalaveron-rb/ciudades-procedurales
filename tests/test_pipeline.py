"""Fast, GPU-free checks of the deterministic building blocks.

    python -m pytest tests  (or)  python -m tests.test_pipeline
"""
from __future__ import annotations

import json
import math

import numpy as np

from src.core.common import ROOT, load_config, to_local, terrain_height, river_distance, camera_state, look_matrices
from src.core.scene import paths
from src.fire.fires import FireSystem
from src.smoke.plumes import plume_uniforms, _bump
from src.compositor.pixelart import build_palette, srgb_to_oklab


def _cfg():
    return load_config()


def test_config_contract():
    c = _cfg()
    o = c["output"]
    assert (o["width"], o["height"], o["fps"], o["frames"]) == (1080, 1920, 30, 450)
    lines = [c["text"][f"line{i}"]["text"] for i in range(1, 5)]
    assert lines == ["SOCIETY IS COLLAPSING.", "THE GHOSTS OF AUTHORITARIANISM",
                     "ARE WAITING TO RULE", "THROUGH THEIR HEIRS."]
    assert c["text"]["safe_top"] >= 250 and c["text"]["safe_bottom"] <= 1920 - 320
    assert 6.0 <= c["smoke"]["profile_start_s"] < c["smoke"]["profile_peak_s"] < c["smoke"]["profile_end_s"] <= 9.8


def test_local_frame():
    x, y = to_local(48.85837, 2.29448)
    assert abs(x) < 1e-6 and abs(y) < 1e-6
    # Tour Montparnasse is ~2.7 km SE of the tower
    mx, my = to_local(48.8421, 2.3219)
    assert 2500 < math.hypot(mx, my) < 2900 and mx > 0 and my < 0


def test_terrain_and_river():
    assert river_distance(-200, 150) == 0.0                 # inside the Seine by the tower
    assert terrain_height(-200, 150) < 0.0                  # channel below the water plane
    assert 5.0 < terrain_height(0, 0) < 10.0                # Champ de Mars just above the quays
    assert terrain_height(-650, 560) > 30.0                 # Trocadero hill
    xs = np.linspace(-3000, 2000, 50); ys = np.linspace(-2000, 5000, 50)
    h = terrain_height(xs[None, :], ys[:, None])
    assert np.isfinite(h).all() and h.shape == (50, 50)


def test_camera_is_slow_and_looks_at_tower():
    c = _cfg()
    a, b = camera_state(c, 0.0), camera_state(c, 1.0)
    assert np.linalg.norm(b["pos"] - a["pos"]) < 60.0        # extremely slow dolly over 15 s
    view, proj, fwd, right, up = look_matrices(a["pos"], a["yaw"], a["pitch"], a["vfov"], 1080 / 1920, 2, 14000)
    q = proj @ view @ np.array([0.0, 0.0, 150.0, 1.0]); q /= q[3]
    assert abs(q[0]) < 0.25                                  # tower horizontally centred
    assert -0.6 < q[1] < 0.6


def test_fires_deterministic_and_in_frame():
    c = _cfg()
    feats = json.loads(paths().features.read_text())
    cam = camera_state(c, 0.0)
    f1 = FireSystem(c, feats["roads"], cam["pos"][:2], cam["yaw"])
    f2 = FireSystem(c, feats["roads"], cam["pos"][:2], cam["yaw"])
    assert [(f["x"], f["y"]) for f in f1.medium] == [(f["x"], f["y"]) for f in f2.medium]
    assert len(f1.large) == len(c["fires"]["large"]) and len(f1.medium) == c["fires"]["medium_count"]
    # the explosion fire is off before its event and spikes right after it
    boom = next(f for f in f1.large if f.get("event") == "explosion")
    assert f1.intensity(boom, 8.0) < 0.05 and f1.intensity(boom, 8.75) > f1.intensity(boom, 11.0) > f1.intensity(boom, 14.9)
    for ex in c["fires"].get("exclude_zones", []):
        for f in f1.medium + f1.small:
            assert math.hypot(f["x"] - ex[0], f["y"] - ex[1]) >= ex[2] - 12.0   # candidates are jittered ~3 m
    # desynchronised flicker: two fires never share the same intensity curve
    t = np.linspace(0, 15, 200)
    i0 = np.array([f1.intensity(f1.medium[0], x) for x in t]); i1 = np.array([f1.intensity(f1.medium[1], x) for x in t])
    assert np.corrcoef(i0, i1)[0, 1] < 0.9
    pos, par, prof, fire, wind = plume_uniforms(c, f1, 8.0)
    assert pos.shape == (len(f1.large), 4) and prof[:, 1].max() > 0.5     # profiles active at the 8 s peak
    assert prof[:, 1].max() == 0.0 or plume_uniforms(c, f1, 4.0)[2][:, 1].max() == 0.0  # and off before 6 s
    assert _bump(8.0, 6.4, 8.0, 9.8) == 1.0


def test_palette_is_restrained():
    pal, groups = build_palette()
    lab = srgb_to_oklab(pal)
    L = lab[..., 0]
    assert (L < 0.55).mean() > 0.6                            # most entries are dark
    # no purple/magenta neons: hue of saturated entries stays warm or cold-blue
    chroma = np.hypot(lab[..., 1], lab[..., 2])
    hue = np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360
    sat = chroma > 0.08
    assert not np.any(sat & (hue > 290) & (hue < 345))        # magenta band empty
    assert 110 <= len(pal) < 200                              # the fine-grained 540x960 budget (ramps x1.9)
    # the only greens are the rave laser ramp, the drone nav light and the yellow-green vest
    green = sat & (hue > 100) & (hue < 200)
    assert set(groups[green].tolist()) <= {"laser", "nav", "hivis"}, set(groups[green].tolist())


def test_events_loop_and_audio():
    from src.events import tower_light_level, blackout, flare_state, flash_amount
    from src.audio.synth import build
    c = _cfg()
    assert tower_light_level(2.0) == 1.0 and tower_light_level(7.8) == 0.0 and 0.0 < tower_light_level(12.0) < 1.0
    assert blackout(1.0)[1] == 1.0 and blackout(7.5)[1] == 0.0 and blackout(12.0)[0] == 0.0
    assert flare_state(2.0, (0.0, 0.0)) is None                      # not launched yet
    p1, i1, _ = flare_state(3.4, (0.0, 0.0)); p2, i2, _ = flare_state(4.4, (0.0, 0.0))
    assert i2 > 0.5 and p2[2] > p1[2]                                # climbing and lit
    assert flash_amount(c, 8.65) > 0.3 and flash_amount(c, 12.0) == 0.0
    # closed camera path: the last frame lands on the first
    a, b = camera_state(c, 0.0), camera_state(c, 1.0)
    assert np.linalg.norm(a["pos"] - b["pos"]) < 1e-6
    mix = build(c, 1830)
    mix = mix[0] if isinstance(mix, tuple) else mix          # newer synth returns (mix, report)
    n = int(round(c["output"]["frames"] / c["output"]["fps"] * 48000))
    assert mix.shape == (n, 2) and np.abs(mix).max() <= 0.9
    # the ends sit at the same level for the loop crossfade (the rebuilt documentary soundscape is noise-based,
    # so sample-wise equality of the ends is not meaningful; the old "explosion is the loudest moment" check no
    # longer applies to the distant, muted blast of the new mix)
    r0 = float(np.sqrt((mix[:4800] ** 2).mean())); r1 = float(np.sqrt((mix[-4800:] ** 2).mean()))
    assert r0 > 0.01 and 0.65 < r0 / r1 < 1.55, (r0, r1)


_CROWD = {}


def _crowd_and_armour():
    """Built once (CPU only): the flow-field crowd and the armour column."""
    if not _CROWD:
        from src.architecture.city import load_features
        from src.crowds.agents import CrowdSystem
        from src.armour.column import ArmourSystem
        c = _cfg()
        feats = load_features()
        cam = camera_state(c, 0.0)
        fires = FireSystem(c, feats["roads"], cam["pos"][:2], cam["yaw"])
        arm = ArmourSystem(c, feats, cam)
        _CROWD["cfg"] = c; _CROWD["cam"] = cam; _CROWD["arm"] = arm
        _CROWD["crowd"] = CrowdSystem(c, feats, fires, cam["pos"][:2], cam["yaw"], armour=arm)
    return _CROWD["crowd"], _CROWD["arm"], _CROWD["cam"], _CROWD["cfg"]


def test_crowd_count_and_vertices():
    from src.crowds.agents import G_NEAR, G_POLICE, G_MARCH
    crowd, arm, cam, c = _crowd_and_armour()
    n = crowd.n
    assert 9000 <= n <= 18000, n                                  # groups on dark ground, not a carpet
    assert (crowd.group == G_NEAR).sum() >= 2500 and (crowd.group == G_POLICE).sum() >= 300
    assert (crowd.group == G_MARCH).sum() >= 1200
    assert float(crowd.represents.sum()) > n                      # LOD billboards stand for 2-3 people
    _, _, fwd, right, _ = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], 1080 / 1920, 2, 14000)
    V = crowd.vertices(3.0, right, fwd)
    assert V.dtype == np.float32 and V.shape[1] == 12 and len(V) >= n * 6 and not np.isnan(V).any()
    mats = set(np.unique(np.rint(V[:, 8]).astype(int)).tolist())
    assert {9, 22, 23, 70, 71, 72}.issubset(mats), mats           # people, police, phones, flags, projectiles


def test_crowd_really_moves():
    """Near-mass agents must travel: mean displacement over one second well above a shuffle."""
    from src.crowds.agents import G_NEAR
    crowd, _, _, _ = _crowd_and_armour()
    m = crowd.group == G_NEAR
    for t in (2.0, 8.0, 12.0):
        xa, ya = crowd.positions(t)
        xb, yb = crowd.positions(t + 1.0)
        d = np.hypot(xa - xb, ya - yb)
        assert d[m].mean() > 0.8, (t, d[m].mean())
        # it is not a uniform slide: a wide spread of per-agent speeds
        assert np.percentile(d[m], 90) > 2.0 * np.percentile(d[m], 10) + 0.3, t
    # walk cycle is visible in p0 and changes frame to frame
    _, _, fwd, right, _ = look_matrices(_CROWD["cam"]["pos"], _CROWD["cam"]["yaw"], _CROWD["cam"]["pitch"],
                                        _CROWD["cam"]["vfov"], 1080 / 1920, 2, 14000)
    p0a = crowd.vertices(2.0, right, fwd)[::6, 10]; p0b = crowd.vertices(2.0 + 1 / 30, right, fwd)[::6, 10]
    assert (np.abs(p0a - p0b) > 0.02).mean() > 0.5


def _art_grid(c):
    """(art_w, art_h) of the pixel grid: output size / pixel_scale (540x960 at pixel_scale 2)."""
    o = c["output"]
    px = int(o.get("pixel_scale", 1))
    return o["width"] // px, o["height"] // px


def _project_art(c, x, y, z, t):
    """World points -> art-pixel coordinates (art grid of the config) of the film camera at time t."""
    aw, ah = _art_grid(c)
    cam = camera_state(c, (t / 15.0) % 1.0)
    view, proj, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], 1080 / 1920, 2, 14000)
    P = np.stack([x, y, z, np.ones_like(x)], 1) @ (proj @ view).T
    P = P[:, :3] / P[:, 3:4]
    return (P[:, 0] * 0.5 + 0.5) * aw, (0.5 - P[:, 1] * 0.5) * ah


def test_crowd_is_grouped_with_empty_ground():
    """The composition breathes: distinct groups, marches as blocks, and dark ground between them."""
    crowd, _, _, c = _crowd_and_armour()
    kinds = [g["kind"] for g in crowd.groups]
    blobs = [g for g in crowd.groups if g["kind"].startswith(("blob", "field", "knot")) and g["n"] >= 40]
    assert len(blobs) >= 8, kinds                                 # >= 8 real group centres (40-1500 people each)
    assert sum(k == "knot" for k in kinds) == 3                   # one contact knot per police front
    marches = [g for g in crowd.groups if g["kind"] == "march"]
    assert len(marches) >= 4 and all(25 <= g["block_len"] <= 40 and 15 <= g["gap"] <= 30 for g in marches)
    # group centres are spread (blue noise): no two blob centres closer than 12 m
    P = np.array([(g["x"], g["y"]) for g in blobs])
    D = np.hypot(P[:, None, 0] - P[None, :, 0], P[:, None, 1] - P[None, :, 1]) + np.eye(len(P)) * 1e9
    assert D.min() > 12.0, D.min()
    # at least ~45 % of the lower third of the frame is empty ground (cells of 3x3 px on the 270x480 grid,
    # i.e. 6x6 at 540x960, with no agent)
    aw, ah = _art_grid(c)
    cell = 3 * ah // 480
    for t in (0.0, 241 / 30, 11.0):
        x, y = crowd.positions(t)
        sx, sy = _project_art(c, x, y, crowd.z + 0.9, t)
        y0 = ah * 2 // 3
        m = (sx >= 0) & (sx < aw) & (sy >= y0) & (sy < ah)
        H, _, _ = np.histogram2d(sy[m], sx[m], bins=[np.arange(y0, ah + cell, cell), np.arange(0, aw + cell, cell)])
        empty = (H == 0).mean()
        assert 0.45 <= empty <= 0.85, (t, empty)
        assert m.sum() > 4000, m.sum()                            # ...but it is not empty either
    # torch light islands: far fewer light cells than the old 66-cell carpet, all of them real clusters
    lp, lc = crowd.torch_lights(0.0, max_n=1000)
    assert 12 <= len(lp) <= 48, len(lp)
    assert lc[:, 0].max() > 2.0


def test_crowd_exclusion_zones():
    """Nobody on the statue of Marianne or in the rave (a dark island: no torch / phone light near it)."""
    crowd, _, _, c = _crowd_and_armour()
    cc = c["crowds"]
    st = cc["statue_centre"]; rv = crowd.rave_c
    assert crowd.rave_r >= 40 and crowd.rave_light_r >= crowd.rave_r
    lit = crowd.torch_b | (crowd.kind == 70)
    assert not (np.hypot(crowd.x0 - rv[0], crowd.y0 - rv[1]) < crowd.rave_light_r)[lit].any()
    for t in (0.0, 3.5, 8.03, 12.0, 14.9):
        x, y = crowd.positions(t)
        assert (np.hypot(x - st[0], y - st[1]) < 28.0).sum() == 0, t
        assert (np.hypot(x - rv[0], y - rv[1]) < crowd.rave_r).sum() == 0, t
        for ex, ey, er in cc["exclusion_zones"]:
            inside = np.hypot(x - ex, y - ey) < er
            assert inside.mean() < 0.002, (t, ex, ey, inside.sum())
    # a loose ring may stand round the statue (30-45 m), never on it
    ring = np.hypot(crowd.x0 - st[0], crowd.y0 - st[1])
    assert ((ring > 30) & (ring < 46)).sum() >= 10
    # a clear no-man's-land in front of each wall except at the contact knot
    from src.crowds.agents import G_NEAR
    for fr in crowd.fronts:
        rel = np.stack([crowd.x0 - fr.c[0], crowd.y0 - fr.c[1]], axis=1)
        along = rel @ fr.f; across = rel @ fr.g
        strip = (crowd.group == G_NEAR) & (along > 2) & (along < 6) & (np.abs(across) < fr.half_w)
        assert strip.sum() <= 3, (fr.fid, strip.sum())
        knot = (crowd.group == G_NEAR) & (along > 7) & (along < 30) & (np.abs(across) < fr.half_w)
        assert knot.sum() >= 40, (fr.fid, knot.sum())


def test_crowd_and_armour_loop_closure():
    crowd, arm, _, c = _crowd_and_armour()
    T = c["output"]["frames"] / c["output"]["fps"]
    xa, ya = crowd.positions(0.0); xb, yb = crowd.positions(T)
    assert np.abs(xa - xb).max() < 1e-3 and np.abs(ya - yb).max() < 1e-3
    assert np.allclose(arm.vertices(0.0), arm.vertices(T), atol=1e-3)
    # the ease at the loop point: last frame -> first frame is an ordinary step
    x1, y1 = crowd.positions(T - 1 / 30)
    assert np.median(np.hypot(x1 - xa, y1 - ya)) < 0.5


def test_armour_on_road_and_in_frame():
    crowd, arm, cam, c = _crowd_and_armour()
    assert arm.enabled and arm.path.L > 150
    seen = 0
    for t in (0.0, 3.0, 7.0, 11.0, 14.9):
        vs = arm.vehicles(t)
        assert any(v["veh"].kind == "tank" for v in vs) and any(v["veh"].kind == "apc" for v in vs)
        for v in vs:
            d, _ = arm.path.distance(np.array([v["x"]]), np.array([v["y"]]))
            assert d[0] < 6.0, (t, d[0])
        seen += len(vs)
    assert seen >= 5 * 6
    V = arm.vertices(7.0)
    mats = set(np.unique(np.rint(V[:, 8]).astype(int)).tolist())
    assert {73, 74, 75, 76, 77, 78, 79}.issubset(mats), mats
    lp, lc = arm.lights(7.0)
    assert len(lp) >= 6 and (lc[:, :3] > 0).any()
    # the crowd keeps a clear lane for the column
    x, y = crowd.positions(7.0)
    d, _ = arm.path.distance(x, y)
    near = d < arm.lane_clear_m * 0.6
    assert near.mean() < 0.01, near.mean()


def _project(points, cam, aspect=1080 / 1920):
    """World points (N,3) -> (sx, sy) in 0..1, y from the top."""
    view, proj, *_ = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], aspect, cam["near"], cam["far"])
    P = np.concatenate([np.asarray(points, np.float64).reshape(-1, 3), np.ones((len(points), 1))], axis=1)
    c = (proj @ view @ P.T).T
    ndc = c[:, :3] / c[:, 3:4]
    return 0.5 + 0.5 * ndc[:, 0], 0.5 - 0.5 * ndc[:, 1]


def test_flights_in_frame_at_7s():
    """Dieselpunk layer: at t = 7 s both bombers, the fighter vic and the airship are on screen, above the tower
    top band, with the remapped material ids; the airship closes its loop; the light/spot contribution is bounded."""
    from src.dieselpunk.flights import FlightSystem
    from src.dieselpunk.materials import MATERIALS_DP
    c = _cfg()
    cam = camera_state(c, 0.0)
    _, _, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], 1080 / 1920, 2, 14000)
    fs = FlightSystem(c, cam, fwd, right, up, 1080 / 1920)
    V = fs.vertices(7.0)
    assert V.dtype == np.float32 and V.shape[1] == 12 and 2000 < len(V) < 20000 and not np.isnan(V).any()
    mats = set(np.unique(np.rint(V[:, 8]).astype(int)).tolist())
    assert MATERIALS_DP["prop_disc"] == 61 and 50 not in mats, mats          # 50 is the press bronze
    assert {40, 42, 44, 45, 46, 61}.issubset(mats), mats
    ships = {k for k, *_ in fs._ships(7.0)}
    assert {"bomber_1", "bomber_2", "fighters", "airship"}.issubset(ships), ships
    cam7 = camera_state(c, 7.0 / 15.0)
    for k in ("bomber_1", "bomber_2", "fighters", "airship"):
        sx, sy = _project([fs.state(k, 7.0)["pos"]], cam7)
        assert 0.0 < sx[0] < 1.0 and 0.08 < sy[0] < 0.30, (k, sx[0], sy[0])
    sx, sy = _project([fs.state("airship", 7.0)["pos"]], cam7)
    tower_sx, _ = _project([(0.0, 0.0, 150.0)], cam7)
    assert tower_sx[0] + 0.1 < sx[0] < 0.85, (sx[0], tower_sx[0])               # over the Trocadero, right of the tower
    # (the dramatic camera yaws ~2.5 deg towards the rave at 7 s, so the world-fixed airship reads nearer the centre)
    air = FlightSystem(c, cam, fwd, right, up, 1080 / 1920, enabled={"airship"})
    assert np.allclose(air.vertices(0.0), air.vertices(15.0), atol=1e-3)       # the airship closes its loop
    for k in ("bomber_1", "bomber_2", "fighters", "west_wing", "flying_wing"):   # everything else is off screen at the ends
        for t in (0.0, 449 / 30.0):
            st = fs.state(k, t)
            if st["visible"]:
                sx, sy = _project([st["pos"]], camera_state(c, t / 15.0))
                assert not (-0.02 < sx[0] < 1.02 and -0.02 < sy[0] < 1.02), (k, t, sx[0], sy[0])
    assert "west_wing" not in ships and "flying_wing" not in ships              # WEST wave only after the profile peak
    for t in (0.0, 4.0, 7.0, 9.6, 12.0, 14.9):
        lp, lc = fs.lights(t); sp, sd, sc = fs.spotlights(t)
        assert len(lp) <= 12 and len(sp) == 2 and lp.shape[1] == 4 and sd.shape[1] == 4


def test_press_statue_screen_position():
    """Press layer: the statue stands on the Champ de Mars lawn left of the axis, in the lower band, 30-45 art px
    tall, with the press ids registered as thin materials and exactly 5 extra lights."""
    from src.architecture.city import load_features
    from src.core.common import terrain_height
    from src.press.placements import build_press_layer
    from src.press.statue import statue_height
    from src.compositor.pixelart import THIN_MATS, ARCH_MATS
    c = _cfg()
    feats = load_features()
    cam = camera_state(c, 0.0)
    L = build_press_layer(feats, cam["pos"][:2], cam["yaw"], seed=c["seed"])
    sp = L["anchors"]["statue"]; gz = float(terrain_height(*sp)); H = statue_height(L["statue_scale"])
    art_h = c["output"]["height"] // c["output"]["pixel_scale"]
    for t_norm in (0.0, 0.25, 0.52, 0.75):
        camt = camera_state(c, t_norm)
        sx, sy = _project([(sp[0], sp[1], gz), (sp[0], sp[1], gz + H)], camt)
        tower_sx, _ = _project([(0.0, 0.0, 150.0)], camt)
        # left of the tower axis and inside the frame: the dramatic camera (45 m slide + 3 deg yaw towards the rave)
        # carries the statue out to sx ~0.13 around 4 s and back
        assert 0.03 < sx[0] < min(0.5, tower_sx[0]), (t_norm, sx[0], tower_sx[0])
        assert 0.80 <= sy[0] <= 0.97 and 0.74 <= sy[1] <= 0.91, (t_norm, sy)   # base / top in the lower band
        assert 30.0 <= (sy[0] - sy[1]) * 480 <= 45.0                       # 30-45 px on a 270x480 grid = 60-90 at 540x960
        assert sy[1] * c["output"]["height"] > c["text"]["block_top"] + 320   # clear of the four-line block
    for key in ("statue", "barricades", "props"):
        V = L[key]; assert V.dtype == np.float32 and V.shape[1] == 12 and len(V) > 0 and not np.isnan(V).any()
    mats = set(np.unique(np.rint(L["statue"][:, 8]).astype(int)).tolist())
    assert {50, 51, 53}.issubset(mats), mats
    assert {50, 51, 52, 55, 56}.issubset(THIN_MATS) and {53, 57, 58, 59, 60}.issubset(ARCH_MATS)
    assert {40, 41, 42, 43, 44, 46, 47, 61}.issubset(THIN_MATS) and {45, 48, 49}.issubset(ARCH_MATS)
    lp, lc = L["lights"](7.8)
    assert lp.shape == (5, 4) and lc.shape == (5, 4) and (lc[:, :3] > 0).any()
    _, _, fwd, right, _ = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], 1080 / 1920, 2, 14000)
    fx = L["fx"](7.8, cam["pos"], right)
    kinds = set(np.unique(np.rint(fx[:, 8]).astype(int)).tolist())
    assert {37, 39}.issubset(kinds), kinds                                    # tear gas + water jet at 7.8 s


def _rave():
    """The rave layer as render_frame builds it (centre / yaw from config)."""
    if "rave" not in _CROWD:
        from src.rave.crowd import RaveCrowd
        from src.rave.stage import RaveStage
        c = _cfg()
        cam = camera_state(c, 0.0)
        centre = tuple(float(v) for v in c["rave"]["centre"])
        yaw = math.radians(float(c["rave"]["yaw_deg"]))
        _CROWD["rave"] = (RaveCrowd(c, centre), RaveStage(c, centre, yaw, cam_dist_m=float(np.linalg.norm(cam["pos"][:2] - np.array(centre)))))
    return _CROWD["rave"]


def test_light_and_spot_budget():
    """All light sources together stay under the lighting-pass caps (192 lights, 4 spots) at every sampled time."""
    from src.render_frame import MAX_SPOTS
    from src.layers.builtin import TORCH_CELLS
    from src.events import flare_light
    from src.dieselpunk.flights import FlightSystem
    from src.press.placements import build_press_layer
    from src.architecture.city import load_features
    crowd, arm, cam, c = _crowd_and_armour()
    rcrowd, rstage = _rave()
    _, _, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], 1080 / 1920, 2, 14000)
    fires = FireSystem(c, load_features()["roads"], cam["pos"][:2], cam["yaw"])
    fs = FlightSystem(c, cam, fwd, right, up, 1080 / 1920)
    press = build_press_layer(load_features(), cam["pos"][:2], cam["yaw"], seed=c["seed"])
    for t in list(np.arange(0.0, 15.0, 0.5)) + [112 / 30, 232 / 30, 337 / 30]:
        n = sum(len(x[0]) for x in (fires.lights(t), crowd.torch_lights(t, max_n=TORCH_CELLS), flare_light(t, c["smoke"]["wind"]),
                                    crowd.convoy_lights(t), arm.lights(t), crowd.clash_lights(t), press["lights"](t),
                                    rstage.lights(t), fs.lights(t)))
        assert n <= 192, (t, n)
        assert len(rstage.lights(t)[0]) <= 15 and len(rstage.spotlights(t)[0]) == 1
        assert 1 + 1 + 1 + len(arm.spotlights(t)[0]) >= MAX_SPOTS           # drone B + airship + rave + tanks fill the slots


def test_ground_function_consistency():
    """One ground function for everybody: the raster (used by the dense mesh and gbuffer), the crowd GroundProbe,
    rave placement.ground_height and the redirected terrain_height of statue / fires / barricades all agree to a few
    centimetres inside the detailed region, and the kerb step / lawn raise exist where OSM says road / lawn."""
    from src.core.ground import ground_map, ground_height, inside_region, detail_region, KERB_M, LAWN_RAISE_M, CLS_ASPHALT, CLS_LAWN
    from src.rave import placement
    from src.press.statue import terrain_height as th_statue
    from src.fire.fires import terrain_height as th_fire
    from src.crowds.flow import GroundProbe
    gm = ground_map()
    assert gm.height(np.array([0.0]), np.array([0.0])).shape == (1,)
    rng = np.random.default_rng(3)
    REGION = detail_region()
    xs = rng.uniform(REGION[0] + 5, REGION[2] - 5, 400); ys = rng.uniform(REGION[1] + 5, REGION[3] - 5, 400)
    assert inside_region(xs, ys).all()
    ref = gm.height(xs, ys)
    assert np.abs(ground_height(xs, ys) - ref).max() < 1e-4
    assert np.abs(placement.ground_height(xs, ys) - ref).max() < 1e-4
    assert np.abs(np.array([th_statue(x, y) for x, y in zip(xs, ys)]) - ref).max() < 1e-4
    assert np.abs(np.array([th_fire(x, y) for x, y in zip(xs, ys)]) - ref).max() < 1e-4
    c = load_config(); feats = json.loads(paths().features.read_text())
    probe = GroundProbe(feats)
    assert np.abs(probe(xs, ys) - ref).max() < 1e-4
    # relief exists and is bounded: undulation + kerbs + lawn beds, no cliffs
    z = gm.z
    base = np.array([[terrain_height(x, y) for x in np.arange(gm.x0, gm.x1, 1.0)[::8]] for y in np.arange(gm.y0, gm.y1, 1.0)[::8]])
    rel = z[::8, ::8][: base.shape[0], : base.shape[1]] - base
    assert 0.4 < float(rel.max() - rel.min()) < 3.0            # undulation + beds + kerbs, not a flat plane, no cliffs
    assert np.abs(np.diff(z, axis=1)).max() < 0.6 and np.abs(np.diff(z, axis=0)).max() < 0.6
    k = gm.cls
    asphalt = k == CLS_ASPHALT; lawn = k == CLS_LAWN
    assert asphalt.mean() > 0.03 and lawn.mean() > 0.01
    # a kerb: the pavement right beside a carriageway stands a step above the asphalt beside it (compared locally,
    # 15 m windows, so the terrain's fall to the river does not bias the mean)
    from scipy.ndimage import uniform_filter
    from src.core.ground import CLS_PAVEMENT
    dr = gm.d_road
    kerb = (dr > 1.5) & (dr < 3.0) & (k == CLS_PAVEMENT)
    road_edge = (dr < -1.5) & (dr > -3.0) & asphalt
    assert kerb.sum() > 1000 and road_edge.sum() > 1000
    S = lambda f: uniform_filter(f.astype(np.float64), 15)
    nk, nr = S(kerb), S(road_edge); m = (nk > 0.01) & (nr > 0.01)
    step = float((S(np.where(kerb, z, 0.0))[m] / nk[m] - S(np.where(road_edge, z, 0.0))[m] / nr[m]).mean())
    assert KERB_M * 0.6 < step < KERB_M * 1.6, step


def test_rave_layer():
    """Rave: dancers / dogs / beams / dots present with ids 80-85, hiding in the dark pocket back-right (x 0.68-0.93,
    y 0.74-0.85 over the loop, 650-1100 m out), >= 60 m from the statue and >= 40 m from the barricade fire, the armour
    lane passes BELOW it on screen (no tank ever crosses in front of the floor), no torch / phone light inside the
    island, strobes on frames 56-57 / 112-113 / 232-233 / 281-282 / 337-338 only, and everything closes the loop."""
    from src.rave.stage import strobe_level
    from src.rave.placement import project, ground_height
    from src.compositor.pixelart import THIN_MATS, ARCH_MATS, build_palette
    crowd, arm, cam, c = _crowd_and_armour()
    rcrowd, rstage = _rave()
    T = c["output"]["frames"] / c["output"]["fps"]
    cx, cy = c["rave"]["centre"]
    sx_, sy_ = c["crowds"]["statue_centre"]
    assert math.hypot(cx - sx_, cy - sy_) >= 60.0
    assert math.hypot(cx - 310.0, cy + 290.0) >= 40.0                       # the barricade fire (310, -290)
    assert tuple(crowd.rave_c) == (float(cx), float(cy))                   # the crowd excludes the same centre
    d, _ = arm.path.distance(np.array([cx]), np.array([cy]))
    assert d[0] >= arm.lane_clear_m + 20.0                                 # the dance floor is off the armour lane
    z = float(ground_height(cx, cy))
    assert 650.0 <= math.hypot(cam["pos"][0] - cx, cam["pos"][1] - cy) <= 1100.0
    for t in np.arange(0.0, 15.0, 0.5):
        s = project(c, t, np.array([[cx, cy, z + 1.0]]))[0]
        assert 0.68 <= s[0] <= 0.93 and 0.74 <= s[1] <= 0.85, (t, s)
        # every vehicle of the column sits lower on screen than the dance floor: nothing drives in front of it
        pxy = arm.positions_xy(t)
        if len(pxy):
            lane = project(c, t, np.column_stack([pxy, [float(ground_height(x, y)) + 1.0 for x, y in pxy]]))
            vis = (lane[:, 0] > -0.1) & (lane[:, 0] < 1.1)
            assert not vis.any() or lane[vis, 1].min() >= s[1] + 0.05, (t, lane[vis, 1].min(), s[1])
    _, _, fwd, right, _ = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], 1080 / 1920, 2, 14000)
    V = rcrowd.vertices(3.0, right, fwd); D = rstage.dynamic_vertices(3.0, right); S = rstage.static
    for arr in (V, D, S):
        assert arr.dtype == np.float32 and arr.shape[1] == 12 and len(arr) > 0 and not np.isnan(arr).any()
    assert {80, 81} <= set(np.unique(np.rint(V[:, 8]).astype(int)).tolist())
    assert 83 in set(np.unique(np.rint(D[:, 8]).astype(int)).tolist())      # beams (ground dots only when a short beam lands)
    assert {82, 85} <= set(np.unique(np.rint(S[:, 8]).astype(int)).tolist())
    assert {80, 81, 83, 84, 85} <= THIN_MATS and 82 in ARCH_MATS
    _, groups = build_palette()
    assert {"laser", "strobe"} <= set(groups.tolist())
    # dancers stay on the floor, the floor stays out of the fire
    dx, dy = V[::6, 0], V[::6, 1]
    assert np.hypot(dx - cx, dy - cy).max() <= c["rave"]["floor_m"] + 4.0
    assert np.hypot(dx - 310.0, dy + 290.0).min() >= 18.0
    # a dark island: no torch / phone light of the crowd within rave_light_clear_m
    lit = crowd.torch_b | (crowd.kind == 70)
    assert not (np.hypot(crowd.x0 - cx, crowd.y0 - cy) < crowd.rave_light_r)[lit].any()
    # strobes: ten frames, five pops on the 128 BPM grid
    on = [f for f in range(450) if strobe_level(f / 30.0) > 0]
    assert on == [56, 57, 112, 113, 232, 233, 281, 282, 337, 338], on
    # loop closure
    assert np.allclose(rcrowd.vertices(0.0, right, fwd), rcrowd.vertices(T, right, fwd), atol=1e-3)
    assert np.allclose(rstage.dynamic_vertices(0.0, right), rstage.dynamic_vertices(T, right), atol=1e-3)
    assert np.allclose(rstage.lights(0.0)[0], rstage.lights(T)[0], atol=1e-3)
    a0, b0, n0 = rstage.beam_segments(0.0); a1, b1, n1 = rstage.beam_segments(T)
    assert n0 == n1 > 0 and np.allclose(a0, a1, atol=1e-3) and np.allclose(b0, b1, atol=1e-3)
    fx0 = rstage.fx_vertices(0.0, cam["pos"], right)
    assert len(fx0) > 0 and {40} <= set(np.unique(np.rint(fx0[:, 8]).astype(int)).tolist())


def test_multilingual_text_layer():
    """Frames 0 and 449 are text-free, the block stays inside the safe area, and at 10 s the statement is in a
    non-Latin script (Japanese) with real non-ASCII ink; the clamp is a no-op with the configured block_top."""
    from src.typography.multilingual import MultilingualTextLayer
    c = _cfg()
    L = MultilingualTextLayer(c)
    assert L.block_shift == 0, L.block_shift
    blank = np.zeros((c["output"]["height"], c["output"]["width"], 3), np.uint8)
    for t in (0.0, 449 / 30.0, 14.97):
        assert L.render(blank.copy(), t).max() == 0, t
    assert L.language_at(10.0) == "ja" and L.language_at(5.5) == "es" and L.language_at(14.0) == "ar"
    txt = "".join(L.tr["ja"]) + "".join(L.tr["ar"]) + "".join(L.tr["hi"]) + "".join(L.tr["ru"])
    assert any(ord(ch) > 127 for ch in txt) and all(ord(ch) < 128 or ch in "\u2014." for ch in "".join(L.tr["en"]))
    for t in (4.0, 10.0, 12.0, 13.5):
        im = L.render(blank.copy(), t)
        ink = im.max(-1) > 128
        ys = np.where(ink.any(1))[0]
        assert ink.sum() > 2000, t
        assert ys.min() >= c["text"]["safe_top"] and ys.max() <= c["text"]["safe_bottom"], (t, ys.min(), ys.max())
    # the Japanese frame is not the English raster
    assert (L.render(blank.copy(), 10.0) != L.render(blank.copy(), 4.0)).any()


def test_instagram_prep_thickens_thin_laser_and_lifts_blacks():
    """Encode-time IG prep: a 1-art-px laser grows by one art pixel, a thick white block does not, near-black lifts."""
    from src.validation.ig_prep import InstagramPrep
    c = _cfg()
    prep = InstagramPrep(c)
    img = np.zeros((64, 64, 3), np.uint8)
    img[:] = (4, 5, 6)                                  # BGR near-black sky
    img[20:22, 20:22] = (40, 220, 30)                   # one art pixel of laser green
    img[20:22, 40:42] = 235                             # one art pixel of white
    img[48:56, 48:56] = 230                             # 4×4 art-px white block, already thick
    img[8, 8] = (0, 0, 255)                             # a single full-res red pixel must survive (no grid rebuild)
    out = prep.apply(img, 0)
    assert out.shape == img.shape
    assert out[20:22, 22:24, 1].mean() > 150            # green grew one art px to the right
    assert out[20:22, 42:44].min() > 150                # white grew one art px to the right
    assert out[48, 56].max() < 80                       # thick white did not gain a white neighbour
    assert out[8, 8, 2] > 240 and out[8, 8, 1] < 40     # full-res red pixel kept
    assert out[2, 2].min() >= 8                         # sky toe sits at or above the legal-black floor
    assert out[2, 2].max() < 40                         # and the sky is still a sky


def test_mobile_read_and_scrim():
    """Art-grid phone pass: sky and fire stay, laser and hi-vis step up, tower iron steps down, scrim is 0.30."""
    from src.compositor.mobile_read import mobile_read
    from src.typography.multilingual import DEFAULT_SCRIM
    c = _cfg()
    assert c["grading"]["mobile"]["enabled"] is True
    assert 0.08 <= c["grading"]["mobile"]["unsharp_amount"] <= 0.14
    assert c["output"]["pixel_scale"] == 2
    scrim = c["text"]["scrim"]
    assert scrim["opacity"] == 0.30 and scrim["feather_px"] == 60
    assert DEFAULT_SCRIM["opacity"] == 0.30 and DEFAULT_SCRIM["feather_px"] == 60
    assert DEFAULT_SCRIM["pad_px"] == [44, 30] and DEFAULT_SCRIM["radius_px"] == 40

    H, W = 96, 64
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (8, 9, 14)                                  # sky
    img[40:70, 8:28] = (78, 68, 52)                      # midtone facade against darker ground
    img[40:70, 28:48] = (30, 28, 26)
    img[12:36, 48] = (30, 200, 70)                       # one-pixel laser
    img[12:36, 49] = (18, 130, 48)
    img[80:90, 40:52] = (220, 110, 36)                   # orange fire, not hi-vis
    img[82:90, 4:12] = (230, 205, 18)                    # yellow vest
    normal = np.zeros((H * 2, W * 2, 4), np.float32)
    normal[20:80, 20:40, 3] = 8                          # art y 10:40, x 10:20
    img[10:40, 10:20] = (96, 84, 70)                     # smoke-lit iron
    img[10:40, 20:26] = (168, 142, 96)                   # brighter smoke on the rim
    off = {"grading": {"mobile": {"enabled": False}}}
    assert mobile_read(img, [None, normal], None, off) is img
    out = mobile_read(img, [None, normal], None, c)
    assert out.dtype == np.uint8 and out.shape == img.shape
    assert abs(int(out[2, 2, 0]) - int(img[2, 2, 0])) <= 1   # sky untouched
    assert int(out[3, 3].max()) < 20
    assert out[20, 48, 1] > img[20, 48, 1]                    # laser brighter than its old self
    assert out[20, 48, 1] > out[20, 47, 1] + 40               # and still brighter than the neighbour
    assert out[85, 8, 0] > out[85, 8, 1] > out[85, 8, 2]      # vest stays yellow
    assert out[85, 8, 1] >= img[85, 8, 1]                     # and does not get duller
    fire = out[85, 46].astype(int)
    assert fire[0] > fire[1] + 40 and fire[2] < 80            # fire stays orange, not pushed to yellow
    assert out[24, 14].mean() < img[24, 14].mean() - 2        # tower interior darker
    assert out[24, 19].mean() < img[24, 19].mean() - 2        # 1 px rim darker where smoke touches it
    # no global exposure lift: the sky half of the frame does not rise
    assert out[:8].mean() <= img[:8].mean() + 0.5



if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_") and callable(v):
            v(); print("ok", k)
