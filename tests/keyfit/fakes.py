"""A synthetic ``World`` for the key-fit tests: no engine, no GPU. A pinhole camera built from the same parameters
the real search uses (bearing, distance, height, look-at height, vfov) looks at the origin; the scene is a tower box
(class landmark) standing on a wide low mass (class building); proxies are drawn as the bounding rectangles of their
boxes. The class maps are what the engine would give (src/pipeline/classes.py ids)."""
from __future__ import annotations

import math

import numpy as np

from src.keyfit.fit import Pose, project
from src.pipeline.classes import CLASS_ID

ASPECT = 9 / 16


class SynthWorld:
    def __init__(self, keys_t=(2.0, 6.0, 10.0), size=(108, 192), tower=(14.0, 150.0), mass=(520.0, 40.0), extra=None,
                 mass_class="building"):
        self.size = size
        self.keys_t = list(keys_t)
        self.tower, self.mass, self.mass_class = tower, mass, mass_class
        self.extra = extra or {}                 # key index -> list of extra solid boxes (x, y, z, w, h, class)
        self.renders = 0
        self.calls = []

    def pose(self, camera, k):
        f = camera["from"]
        b = math.radians(float(f["bearing_deg"]))
        pos = np.array([f["distance_m"] * math.cos(b), f["distance_m"] * math.sin(b), float(camera["height_m"])])
        target = np.array([0.0, 0.0, float((camera.get("look_at") or {}).get("z_m", 0.0))])
        fwd = target - pos
        fwd /= np.linalg.norm(fwd)
        right = np.cross(fwd, [0, 0, 1.0])
        right /= np.linalg.norm(right)
        up = np.cross(right, fwd)
        yaw = math.radians(float(camera.get("yaw_offset_deg", 0.0)))
        right, fwd = right * math.cos(yaw) + fwd * math.sin(yaw), fwd * math.cos(yaw) - right * math.sin(yaw)
        return Pose(pos, fwd, right, up, math.tan(math.radians(float(camera["vfov_deg"])) / 2), ASPECT)

    def _rect(self, cm, pose, cx, cy, z0, w, h, depth, cls):
        pts = np.array([[cx + sx * w / 2, cy + sy * depth / 2, z0 + sz * h] for sx in (-1, 1) for sy in (-1, 1) for sz in (0, 1)])
        sx, sy, z = project(pose, pts)
        if (z <= 1.0).any():
            return
        W, H = self.size
        x0, x1 = int(max(sx.min() * W, 0)), int(min(math.ceil(sx.max() * W), W))
        y0, y1 = int(max(sy.min() * H, 0)), int(min(math.ceil(sy.max() * H), H))
        if x1 > x0 and y1 > y0:
            cm[y0:y1, x0:x1] = CLASS_ID[cls]

    def render(self, k, camera, proxies):
        self.renders += 1
        self.calls.append((k, len(proxies)))
        W, H = self.size
        pose = self.pose(camera, k)
        cm = np.full((H, W), CLASS_ID["sky"], np.uint8)
        # ground below the horizon of the camera: a half-plane fill
        _, hy, _ = project(pose, np.array([[pose.pos[0] + pose.fwd[0] * 20000.0, pose.pos[1] + pose.fwd[1] * 20000.0, 0.0]]))
        cm[int(min(max(hy[0] * H, 0), H)):, :] = CLASS_ID["ground"]
        self._rect(cm, pose, 0.0, 0.0, 0.0, self.mass[0], self.mass[1], 300.0, self.mass_class)
        self._rect(cm, pose, 0.0, 0.0, 0.0, self.tower[0], self.tower[1], self.tower[0], "landmark")
        for (x, y, z, w, h, cls) in self.extra.get(k, []):
            self._rect(cm, pose, x, y, z, w, h, w, cls)
        for p in proxies:
            w = p.get("w_m", 2 * p.get("radius_m", 5.0))
            h = p.get("h_m", p.get("height_m", 10.0))
            self._rect(cm, pose, p["x"], p["y"], p["z"], w, h, w, p["class"])
        return cm

    def ground_point(self, camera, k, u, v):
        pose = self.pose(camera, k)
        from src.keyfit.fit import ray
        d = ray(pose, u, v)
        if d[2] >= -1e-6:
            return None
        t = -pose.pos[2] / d[2]
        return pose.pos + d * t

    def camera_checks(self, camera):
        return {"under_ground": 0.0, "loop_gap_m": 0.0}

    def text_band(self, k):
        return None


def base_cfg(camera=None, seed=7):
    cam = camera or {"from": {"bearing_deg": 180.0, "distance_m": 520.0}, "height_m": 70.0, "look_at": {"z_m": 60.0},
                     "vfov_deg": 28.0, "yaw_offset_deg": 0.0}
    return {"seed": seed, "camera": cam, "output": {"width": 1080, "height": 1920, "fps": 30, "frames": 450},
            "landmarks": [{"id": "hero", "type": "tower", "preset": "p", "role": "hero", "height_m": 150.0, "x": 0.0, "y": 0.0}]}


def keys_from(world, camera, ids=("k1", "k2", "k3")):
    """Key masks (True = black) as the world draws them from ``camera``: what a user's silhouettes would be."""
    from src.pipeline.classes import CLASS_ID as C
    out = []
    for k, (kid, t) in enumerate(zip(ids, world.keys_t)):
        cm = world.render(k, camera, [])
        out.append({"id": kid, "t_s": t, "mask": np.isin(cm, [C["landmark"], C["building"], C["smoke"], C["detail"], C["people"], C["vehicle"]])})
    world.renders = 0
    world.calls = []
    return out
