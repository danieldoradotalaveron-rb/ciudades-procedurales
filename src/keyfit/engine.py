"""The real ``World`` of the key-fit: the clay class maps of the engine (A16).

ONE ``FrameContext(cfg, stage="viewport", res_scale=0.25)`` stays alive for the whole optimisation. Between renders only
the camera (``fc.cfg["camera"]``) and the blocking proxies (``fc.set_proxies``) change. The geometry methods (pose,
ground point, camera checks) are CPU-only and never build the context, so ``--dry`` needs no GPU.
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

import numpy as np

from .fit import Pose

RES_SCALE = 0.25
LOOP_SAMPLES = 10


class EngineWorld:
    def __init__(self, cfg: dict, keys: Sequence[Mapping], res_scale: float = RES_SCALE):
        o = cfg["output"]
        self.cfg = cfg
        self.res_scale = res_scale
        self.fps, self.frames = float(o["fps"]), int(o["frames"])
        self.loop_s = self.frames / self.fps
        self.t_norm = [float(k["t_s"]) / self.loop_s for k in keys]
        self.frame_of = [int(round(float(k["t_s"]) * self.fps)) % self.frames for k in keys]
        self.t_s = [float(k["t_s"]) for k in keys]
        px = int(o.get("pixel_scale", 1))
        W, H = o["width"] // px * int(o["supersample"]), o["height"] // px * int(o["supersample"])
        self.size = (max(16, int(W * res_scale)), max(16, int(H * res_scale)))
        self._fc = None
        self.renders = 0

    # --- geometry (CPU)
    def _with(self, camera: Mapping) -> dict:
        c = dict(self.cfg)
        c["camera"] = camera
        return c

    def pose(self, camera: Mapping, k: int) -> Pose:
        from src.core.common import camera_state, look_matrices
        c = self._with(camera)
        cam = camera_state(c, self.t_norm[k])
        o = self.cfg["output"]
        aspect = o["width"] / o["height"]
        _, _, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], aspect, cam["near"], cam["far"],
                                              roll=cam.get("roll", 0.0))
        return Pose(np.asarray(cam["pos"], np.float64), fwd, right, up, math.tan(cam["vfov"] / 2), aspect)

    def ground_point(self, camera: Mapping, k: int, u: float, v: float):
        from src.core.placement import unproject
        P = unproject(self._with(camera), self.t_norm[k], u, v)[0]
        return None if not np.all(np.isfinite(P)) else P

    def camera_checks(self, camera: Mapping) -> dict:
        from src.core.common import camera_state, terrain_height
        c = self._with(camera)
        ts = np.linspace(0.0, 1.0, LOOP_SAMPLES, endpoint=False)
        under = 0
        for t in ts:
            pos = camera_state(c, float(t))["pos"]
            if pos[2] < float(terrain_height(np.float64(pos[0]), np.float64(pos[1]))) + 3.0:
                under += 1
        a, b = camera_state(c, 0.0)["pos"], camera_state(c, 1.0 - 1e-6)["pos"]
        return {"under_ground": under / len(ts), "loop_gap_m": float(np.linalg.norm(a - b))}

    def text_band(self, k: int):
        """Rows (frame fractions) of the statement at the key time: from ``block_top`` down the lines shown then."""
        txt = self.cfg.get("text") or {}
        if "block_top" not in txt:
            return None
        o = self.cfg["output"]
        t = self.t_s[k]
        size = 0.0
        for name, line in txt.items():
            if name.startswith("line") and isinstance(line, Mapping) and "size" in line:
                if float(line.get("in_s", 0.0)) <= t <= float(txt.get("out_s", 1e9)):
                    size += float(line["size"]) * 1.25
        if size <= 0:
            return None
        v0 = float(txt["block_top"]) / o["height"]
        return v0, min(v0 + size / o["height"], 1.0)

    # --- rendering (GPU)
    def context(self):
        if self._fc is None:
            from src.render_frame import FrameContext
            self._fc = FrameContext(dict(self.cfg), stage="viewport", res_scale=self.res_scale)   # own top level: the camera key is swapped
        return self._fc

    def render(self, k: int, camera: Mapping, proxies: Sequence[Mapping]) -> np.ndarray:
        fc = self.context()
        fc.cfg["camera"] = dict(camera)
        fc.set_proxies(list(proxies) if proxies else None)
        _, cm = fc.render_classes(self.frame_of[k])
        self.renders += 1
        return cm


def load_world(slug: str, free_fn=None) -> tuple[EngineWorld, dict, dict, list[dict], str]:
    """(world, resolved cfg, raw scene, keys, brief text) for ``scenes/<slug>`` (the engine is set to the scene)."""
    import json
    from pathlib import Path
    from src.agent.camera_fit import load_keys
    from src.core.common import _lines_from_translations
    from src.core.scene import paths, set_scene
    from src.scene.resolve import resolve
    set_scene(slug)
    p = paths(slug)
    raw = json.loads(p.scene_json.read_text())
    cfg = resolve(json.loads(p.scene_json.read_text()))
    _lines_from_translations(cfg, p.scene_json.with_name("translations.json"))
    keys = load_keys(cfg, p.scene_json.parent)
    brief_p = Path(p.scene_json).with_name("brief.md")
    brief = brief_p.read_text() if brief_p.exists() else ""
    return EngineWorld(cfg, keys), cfg, raw, keys, brief
