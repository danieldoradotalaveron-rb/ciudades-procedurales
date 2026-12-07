"""Camera rigs (slot `camera.rig`): how the camera moves over the loop, on top of the base pose of `scene.json::camera`
(viewpoint lat/lon, height, look-at, pitch, vfov). Every rig must close the loop: the pose at t_norm = 1 equals t = 0.

The scene picks one with `camera.rig.use`; without it, `orbit_pivot` when `camera.drama` is enabled, else `circle`
(how Paris was authored).
"""
from __future__ import annotations

import math

import numpy as np
from pydantic import Field

from src.modules import Module, Params, register


class Kick(Params):
    name: str | None = None
    t_s: float = Field(description="event time (resolved from {'event': id})")
    pos_m: float = 0.0
    ang_deg: float = 0.0
    decay_s: float = 0.8
    hz: float = 5.5


class Shake(Params):
    pos_m: float = 0.0
    ang_deg: float = 0.0


@register("camera.rig", "orbit_pivot")
class OrbitPivot(Module):
    """Loop-periodic push-in / crane / lateral orbit around a pivot that keeps its t = 0 screen position, with
    handheld shake and event kicks. Params in camera.drama, e.g. {"pivot": [0, 0, 150], "dolly_m": 7, "crane_m": 25,
    "lateral_m": 45, "shake": {"pos_m": 0.15}, "kicks": [{"t_s": {"event": "blast_1"}, "pos_m": 0.9}]}"""

    class Params(Params):
        enabled: bool = True
        pivot: list[float] = Field(default=[0.0, 0.0, 150.0], min_length=3, max_length=3)
        dolly_m: float = 0.0
        crane_m: float = 0.0
        lateral_m: float = 0.0
        yaw_deg: float = 0.0
        pitch_deg: float = 0.0
        roll_deg: float = 0.0
        shake: Shake = Shake()
        kicks: list[Kick] = []

    @staticmethod
    def evaluate(cam_cfg, t_norm, pos, yaw, pitch, fwd, right, gz, target=None):
        from src.core.common import _camera_drama
        d = cam_cfg["drama"]
        if "pivot" not in d and target is not None:   # orbit the camera target by default
            d = dict(d, pivot=[target[0], target[1], float(cam_cfg.get("look_at", {}).get("z_m", 0.0))])
        return _camera_drama(d, t_norm, pos, yaw, pitch, fwd, right, gz)


@register("camera.rig", "circle")
class Circle(Module):
    """The legacy closed drift: one slow circle of camera.loop_radius_m over the loop, e.g. {"loop_radius_m": 22}."""

    class Params(Params):
        loop_radius_m: float = 0.0

    @staticmethod
    def evaluate(cam_cfg, t_norm, pos, yaw, pitch, fwd, right, gz, target=None):
        R = cam_cfg.get("loop_radius_m", 0.0)
        if R > 0:
            th = 2 * math.pi * t_norm
            pos = pos + right * (R * math.sin(th)) + fwd * (R * (1 - math.cos(th))) + np.array([0, 0, 0.25 * R * math.sin(th)])
        return pos, yaw, pitch, 0.0


def rig_name(cam_cfg) -> str:
    rig = cam_cfg.get("rig")
    if rig:
        return rig["use"]
    d = cam_cfg.get("drama")
    return "orbit_pivot" if d and d.get("enabled", True) else "circle"


# ----------------------------------------------------------------------------- the camera vocabulary
# Moves around the camera target (camera.look_at): descend, crane up, orbit, dolly in, slide. The aim is re-solved
# every frame so the subject stays framed. A move need not be periodic: the loop cross-dissolve
# (output.loop_blend_frames) closes the seam; "ease": "loop" makes it go and come back for a perfectly periodic path.

def _ease(kind, t):
    if kind == "linear":
        return t
    if kind == "loop":                                  # 0 -> 1 -> 0 over the loop
        return 0.5 - 0.5 * math.cos(2 * math.pi * t)
    return t * t * (3 - 2 * t)                          # smoothstep


def _aim(pos, target_xyz):
    v = np.asarray(target_xyz, np.float64) - pos
    return math.atan2(v[1], v[0]), math.atan2(v[2], math.hypot(v[0], v[1]))


def _target_xyz(cam_cfg, target):
    from src.core.common import terrain_height
    tx, ty = target
    return np.array([tx, ty, float(terrain_height(tx, ty)) + float(cam_cfg.get("look_at", {}).get("z_m", 0.0))])


class _MoveParams(Params):
    dz_m: float = 0.0                 # height change over the move (negative: descend)
    dolly_m: float = 0.0              # towards the target (positive: closer)
    arc_deg: float = 0.0              # orbit around the target (positive: clockwise seen from above)
    lateral_m: float = 0.0            # slide sideways, keeping the aim
    ease: str = "smoothstep"          # smoothstep | linear | loop
    shake: Shake = Shake()


def _move(cam_cfg, t_norm, pos, yaw, pitch, fwd, right, gz, target, defaults):
    from src.core.common import _shake
    p = {**defaults, **cam_cfg.get("rig", {})}
    e = _ease(p.get("ease", "smoothstep"), t_norm)
    T = _target_xyz(cam_cfg, target)
    rel = pos - T
    d0 = math.hypot(rel[0], rel[1])
    b0 = math.atan2(rel[0], rel[1])                     # bearing from north, clockwise
    b = b0 + math.radians(float(p.get("arc_deg", 0.0))) * e
    d = max(5.0, d0 - float(p.get("dolly_m", 0.0)) * e)
    new = np.array([T[0] + d * math.sin(b), T[1] + d * math.cos(b), pos[2] + float(p.get("dz_m", 0.0)) * e])
    side = np.array([math.cos(b), -math.sin(b), 0.0])
    new = new + side * float(p.get("lateral_m", 0.0)) * e
    yaw2, pitch2 = _aim(new, T)
    sh = p.get("shake") or {}
    w = 2 * math.pi * t_norm
    sp = _shake(w, float(sh.get("pos_m", 0.0))); sa = _shake(w + 1.0, float(sh.get("ang_deg", 0.0)))
    new = new + np.array([sp[0], sp[1], sp[2]])
    return new, yaw2 + math.radians(sa[0]), pitch2 + math.radians(sa[1]), math.radians(sa[2])


def _register_move(name, defaults, doc):
    cls = type(name.title().replace("_", ""), (Module,), {
        "__doc__": doc, "Params": _MoveParams,
        "evaluate": staticmethod(lambda cam_cfg, t_norm, pos, yaw, pitch, fwd, right, gz, target=None:
                                 _move(cam_cfg, t_norm, pos, yaw, pitch, fwd, right, gz, target, defaults))})
    register("camera.rig", name)(cls)


_register_move("move", {}, 'Generic move around the target: dz_m, dolly_m, arc_deg, lateral_m, ease, shake, e.g. '
               '{"use": "move", "dz_m": -60, "dolly_m": 150, "arc_deg": 12}')
_register_move("descend", {"dz_m": -60.0, "dolly_m": 80.0}, 'Slow descent towards the subject, e.g. '
               '{"use": "descend", "dz_m": -90, "dolly_m": 120}')
_register_move("crane", {"dz_m": 60.0}, 'Vertical travelling upwards revealing the city, e.g. {"use": "crane", "dz_m": 80}')
_register_move("orbit", {"arc_deg": 25.0, "ease": "linear"}, 'Orbit around the subject, e.g. {"use": "orbit", "arc_deg": 40}')
_register_move("dolly", {"dolly_m": 150.0}, 'Push in on the subject, e.g. {"use": "dolly", "dolly_m": 200}')


class _Key(Params):
    t: float = Field(ge=0.0, le=1.0)
    bearing_deg: float
    distance_m: float = Field(gt=0)
    height_m: float
    aim_z_m: float = 0.0


@register("camera.rig", "spline")
class Spline(Module):
    """Keyframed path around the target (Catmull-Rom), closed for a seamless loop or open, e.g.
    {"use": "spline", "closed": true, "keys": [{"t": 0, "bearing_deg": 200, "distance_m": 900, "height_m": 140}, ...]}"""

    class Params(Params):
        keys: list[_Key] = Field(min_length=2)
        closed: bool = True
        shake: Shake = Shake()

    @staticmethod
    def evaluate(cam_cfg, t_norm, pos, yaw, pitch, fwd, right, gz, target=None):
        from src.core.common import _shake, terrain_height
        r = cam_cfg["rig"]
        keys = sorted(r["keys"], key=lambda k: k["t"])
        closed = bool(r.get("closed", True))
        ts = [k["t"] for k in keys]
        vals = np.array([[k["bearing_deg"], k["distance_m"], k["height_m"], k.get("aim_z_m", 0.0)] for k in keys], np.float64)
        if closed:                                           # wrap: the last key flows into the first at t = 1
            ts = ts + [keys[0]["t"] + 1.0]
            vals = np.vstack([vals, vals[:1]])
        t = t_norm % 1.0 if closed else min(max(t_norm, ts[0]), ts[-1])
        i = max(0, min(len(ts) - 2, int(np.searchsorted(ts, t, side="right")) - 1))
        u = (t - ts[i]) / max(ts[i + 1] - ts[i], 1e-9)
        p0 = vals[i - 1] if i > 0 else (vals[-2] if closed else vals[i])
        p3 = vals[i + 2] if i + 2 < len(vals) else (vals[1] if closed else vals[i + 1])
        p1, p2 = vals[i], vals[i + 1]
        v = 0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u * u + (-p0 + 3 * p1 - 3 * p2 + p3) * u ** 3)
        b, d, h, az = math.radians(v[0]), v[1], v[2], v[3]
        tx, ty = target
        new = np.array([tx + d * math.sin(b), ty + d * math.cos(b), 0.0])
        new[2] = float(terrain_height(new[0], new[1])) + h
        T = np.array([tx, ty, float(terrain_height(tx, ty)) + az])
        yaw2, pitch2 = _aim(new, T)
        sh = r.get("shake") or {}
        w = 2 * math.pi * t_norm
        sp = _shake(w, float(sh.get("pos_m", 0.0))); sa = _shake(w + 1.0, float(sh.get("ang_deg", 0.0)))
        return new + sp, yaw2 + math.radians(sa[0]), pitch2 + math.radians(sa[1]), math.radians(sa[2])
