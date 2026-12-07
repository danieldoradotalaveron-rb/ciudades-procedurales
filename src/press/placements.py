"""Where the press layer lives in the film, and the single entry point for integration.

    build_press_layer(feats, cam_xy, view_dir, seed) -> {
        "statue":     static verts (upload once, name "press_statue"),
        "barricades": static verts (upload once, name "press_barricades"),
        "props":      static verts (water-cannon truck; upload once, name "press_props"),
        "crowd_quads": callable(t, cam_pos, right) -> per-frame verts (people, vests, torches, climbers, flag),
        "fx":         callable(t, cam_pos, right) -> billboard quads (kinds 30/31 flames, 37 gas, 38 spark, 39 jet),
        "lights":     callable(t) -> (pos[N,4], col[N,4]) barricade fires + torches + the truck strobe,
        "anchors":    dict name -> (x, y) for debugging / the check script,
    }

Anchors are derived from the camera (distance along the view axis + lateral offset) so the
layer sits where the film camera looks; barricades are then snapped to the nearest real road
(features_local.json, highway tags) within 60 m. The anchors are scene data, scene.json::press.layout:

    "layout": {"statue": [dist, lateral], "truck": [dist, lateral], "police": [dist, lateral],
               "barricades": [[dist, lateral], ...]}          (metres; lateral +right of the view axis)

Without a layout (or without its statue / truck / police anchors) the layer is empty. Example: in the
Paris film the ground is only visible beyond ~505 m (camera 200 m up, -7.2 deg pitch), so everything
lives between 555 and 760 m and the statue base projects at ~0.90 of the frame height, left of the
Champ de Mars axis.

Check:  python -m src.press.placements            (prints screen coordinates at t = 0 and t = 7.8 s)
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE
from src.core.common import camera_state, look_matrices
from src.core.ground import ground_height as terrain_height   # the shared rendered ground (src/core/ground.py)
from src.press.barricades import barricade_fx, barricade_light, barricade_verts
from src.press.geom import cat
from src.press.statue import StatueCrowd, statue_height, statue_verts
from src.press.teargas import TearGas, WaterCannon

EMPTY = np.zeros((0, STRIDE), np.float32)

STATUE_SCALE = 1.5
STATUE_FACE_OFFSET_DEG = 18.0          # 3/4 view: the vest text still reads, the raised arm clears the head
ROAD_CLASSES = {"primary", "secondary", "tertiary", "residential", "unclassified", "pedestrian", "living_street", "service"}


def _anchor(cam_xy, view_dir, dist, lateral):
    f = np.array([math.cos(view_dir), math.sin(view_dir)])
    r = np.array([f[1], -f[0]])
    return np.asarray(cam_xy, np.float64) + f * dist + r * lateral


def _snap_to_road(feats, p, max_d=60.0):
    """Nearest point on a road centreline (and the road direction); returns (point, yaw, name) or None."""
    best = None
    for f in feats.get("roads", []):
        t = f.get("tags", {})
        if f.get("type") != "way" or t.get("highway") not in ROAD_CLASSES or t.get("bridge") == "yes":
            continue
        c = np.asarray(f["coords"], np.float64)
        if len(c) < 2 or np.min(np.hypot(*(c - p).T)) > max_d + 200:
            continue
        for i in range(len(c) - 1):
            a, b = c[i], c[i + 1]
            d = b - a; L2 = float(d @ d)
            if L2 < 1e-6:
                continue
            u = float(np.clip((p - a) @ d / L2, 0, 1))
            q = a + d * u
            dist = float(np.hypot(*(q - p)))
            if dist < max_d and (best is None or dist < best[0]):
                best = (dist, q, math.atan2(d[1], d[0]), t.get("name", "?"))
    return None if best is None else best[1:]


def _scene_layout():
    """scene.json::press.layout of the active scene ({} when absent)."""
    from src.core.scene import context
    return context().cfg.get("press", {}).get("layout", {})


def _empty_layer(statue_scale):
    def none(*_a):
        return EMPTY

    def no_lights(t):
        return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)

    return {"statue": EMPTY, "barricades": EMPTY, "props": EMPTY, "crowd_quads": none, "fx": none, "lights": no_lights,
            "anchors": {}, "road_names": {}, "statue_yaw": 0.0, "statue_scale": statue_scale, "objects": {}}


def build_press_layer(feats, cam_xy, view_dir, seed: int = 1830, statue_scale: float = STATUE_SCALE, layout=None):
    """`layout`: the press.layout block (see module doc); None reads it from the active scene."""
    layout = _scene_layout() if layout is None else layout
    if not all(k in layout for k in ("statue", "truck", "police")):
        return _empty_layer(statue_scale)
    cam_xy = np.asarray(cam_xy, np.float64)
    anchors = {k: _anchor(cam_xy, view_dir, *layout[k]) for k in ("statue", "truck", "police")}
    bar_keys = []
    for i, v in enumerate(layout.get("barricades", [])):
        bar_keys.append(f"barricade{i}")
        anchors[bar_keys[-1]] = _anchor(cam_xy, view_dir, *v)
    # ---- the statue, facing the camera (3/4)
    sp = anchors["statue"]
    to_cam = math.atan2(cam_xy[1] - sp[1], cam_xy[0] - sp[0])
    s_yaw = to_cam + math.radians(STATUE_FACE_OFFSET_DEG)
    statue = statue_verts(sp, s_yaw, statue_scale, seed=0.37)
    crowd = StatueCrowd(sp, s_yaw, statue_scale, seed=seed)
    # ---- barricades on real roads
    bars = []
    names = {}
    for i, key in enumerate(bar_keys):
        p = anchors[key]
        snap = _snap_to_road(feats, p)
        if snap is not None:
            p, yaw, name = snap
        else:
            yaw, name = view_dir + math.pi / 2, "(lawn)"
        anchors[key] = p
        names[key] = name
        bars.append(dict(pos=(float(p[0]), float(p[1])), yaw=float(yaw), size=1.0 + 0.25 * (i == 1), seed=seed + 11 * i,
                         intensity=1.0 - 0.15 * i))
    barricades = cat([barricade_verts(b["pos"], b["yaw"], b["size"], b["seed"]) for b in bars])
    # ---- water cannon + tear gas, the police side (right of the statue), firing towards the crowd
    tp = anchors["truck"]
    t_yaw = math.atan2(sp[1] - tp[1], sp[0] - tp[0])
    truck = WaterCannon(tp, t_yaw, seed=0.42, t_on=5.0, t_off=9.0, reach=float(np.hypot(*(sp - tp))) * 0.8)
    gas = TearGas(seed, anchors["police"], sp + (anchors["police"] - sp) * 0.25, fire_xy=bars[0]["pos"] if bars else None)
    haze = _StatueHaze(sp, statue_scale, seed)

    def crowd_quads(t, cam_pos, right):
        return crowd.vertices(t, right)

    def fx(t, cam_pos, right):
        parts = [barricade_fx(b["pos"], t, right, b["size"], b["seed"], intensity=b["intensity"]) for b in bars]
        parts.append(gas.quads(t, cam_pos, right))
        parts.append(truck.quads(t, cam_pos, right))
        parts.append(haze.quads(t, cam_pos, right))
        return cat(parts)

    def lights(t):
        P, C = [], []
        for b in bars:
            p, c = barricade_light(b["pos"], t, b["size"], b["seed"], intensity=b["intensity"]); P.append(p); C.append(c)
        p, c = crowd.lights(t); P.append(p); C.append(c)
        p, c = truck.lights(t); P.append(p); C.append(c)
        return np.concatenate(P).astype(np.float32), np.concatenate(C).astype(np.float32)

    return {"statue": statue, "barricades": barricades, "props": truck.verts(), "crowd_quads": crowd_quads,
            "fx": fx, "lights": lights, "anchors": anchors, "road_names": names, "statue_yaw": s_yaw,
            "statue_scale": statue_scale, "objects": {"crowd": crowd, "gas": gas, "truck": truck, "barricades": bars, "haze": haze}}


class _StatueHaze:
    """Persistent grey haze around the monument (the reference photo): a dozen large, slow,
    low-alpha puffs circling the pedestal on a 15 s period so the loop closes."""

    def __init__(self, pos_xy, scale, seed, n=8):
        from src.core.common import rng
        r = rng(seed, 83)
        self.pos = np.asarray(pos_xy, np.float64)
        self.gz = float(terrain_height(*self.pos))
        self.s = scale
        self.ang = r.uniform(0, 2 * math.pi, n)
        self.rad = r.uniform(5.0, 11.0, n) * scale
        self.h = r.uniform(0.0, 9.0, n) * scale
        self.size = r.uniform(7.0, 13.0, n) * scale
        self.seed = r.random(n)
        self.spin = r.uniform(-1, 1, n)

    def quads(self, t, cam_pos, right):
        from src.fx.billboards import _quads
        from src.press.materials import KIND_GAS
        w = 2 * math.pi / 15.0
        a = self.ang + self.spin * 0.25 * math.sin(w * t)
        px = self.pos[0] + np.cos(a) * self.rad + 1.5 * np.sin(w * t + self.seed * 6.0)
        py = self.pos[1] + np.sin(a) * self.rad + 1.5 * np.cos(w * t + self.seed * 6.0)
        pz = self.gz + self.h + 0.6 * np.sin(w * 2 * t + self.seed * 9.0)
        alpha = 0.07 + 0.025 * np.sin(w * t * 3 + self.seed * 20.0)
        C = np.stack([px, py, pz], axis=1)
        return _quads(C, self.size, self.size * 0.75, right, [KIND_GAS] * len(C), self.seed, alpha.astype(np.float32),
                      np.full(len(C), 0.15, np.float32), anchor_bottom=False)


# --------------------------------------------------------------------------- check script
def project(points, cam, aspect):
    """World points (N,3) -> (sx, sy) in 0..1 (y from the top), depth."""
    view, proj, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], aspect, cam["near"], cam["far"])
    P = np.concatenate([np.asarray(points, np.float64).reshape(-1, 3), np.ones((len(points), 1))], axis=1)
    c = (proj @ view @ P.T).T
    ndc = c[:, :3] / c[:, 3:4]
    return 0.5 + 0.5 * ndc[:, 0], 0.5 - 0.5 * ndc[:, 1], -(view @ P.T).T[:, 2]


def main():
    from src.architecture.city import load_features
    from src.core.common import load_config
    cfg = load_config()
    feats = load_features()
    aspect = cfg["output"]["width"] / cfg["output"]["height"]
    cam0 = camera_state(cfg, 0.0)
    layer = build_press_layer(feats, cam0["pos"][:2], cam0["yaw"])
    art_h = cfg["output"]["height"] // cfg["output"].get("pixel_scale", 1)
    print(f"camera ({cam0['pos'][0]:.0f},{cam0['pos'][1]:.0f},{cam0['pos'][2]:.0f}) yaw {math.degrees(cam0['yaw']):.1f} deg, art grid {cfg['output']['width'] // cfg['output'].get('pixel_scale', 1)}x{art_h}")
    for label, t_norm in (("t=0.0 s", 0.0), ("t=7.8 s", 7.8 / 15.0)):
        cam = camera_state(cfg, t_norm)
        print(f"--- {label}")
        for k, p in layer["anchors"].items():
            gz = float(terrain_height(p[0], p[1]))
            sx, sy, d = project([(p[0], p[1], gz)], cam, aspect)
            extra = f"  road: {layer['road_names'].get(k, '')}" if k in layer["road_names"] else ""
            print(f"  {k:11s} ({p[0]:6.0f},{p[1]:6.0f}) ground {gz:4.1f} m  dist {d[0]:5.0f} m  screen x={sx[0]:.3f} y={sy[0]:.3f}{extra}")
        sp = layer["anchors"]["statue"]; gz = float(terrain_height(*sp)); H = statue_height(layer["statue_scale"])
        sx, sy, d = project([(sp[0], sp[1], gz), (sp[0], sp[1], gz + H)], cam, aspect)
        px = (sy[0] - sy[1]) * art_h
        print(f"  statue: {H:.1f} m tall (scale {layer['statue_scale']}), base y={sy[0]:.3f} top y={sy[1]:.3f} -> {px:.1f} art px ({(sy[0]-sy[1])*100:.1f} % of frame)")


if __name__ == "__main__":
    main()
