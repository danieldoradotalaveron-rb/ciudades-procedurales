"""Shared helpers: config, deterministic RNG, camera math, terrain."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]


def load_config(path: str | Path | None = None, places: bool = True) -> dict:
    """The active scene's scene.json (see src/core/scene.py), or the file at `path`, resolved: timeline references
    replaced by numbers (src/scene/resolve.py)."""
    from src.scene.resolve import resolve
    if path is None:
        from src.core.scene import paths
        path = paths().scene_json
    cfg = resolve(json.loads(Path(path).read_text()), places=places)
    _lines_from_translations(cfg, Path(path).with_name("translations.json"))
    return cfg


def _lines_from_translations(cfg, tr_path):
    """text.lineN without "text" takes it from translations.json (base language: text.languages.base, else "en")."""
    text = cfg.get("text", {})
    missing = [k for k, v in text.items() if k.startswith("line") and isinstance(v, dict) and "text" not in v]
    if not missing or not tr_path.exists():
        return
    tr = json.loads(tr_path.read_text())
    base = tr[text.get("languages", {}).get("base", "en")]
    for k in missing:
        i = int(k[4:]) - 1
        if i < len(base):
            text[k]["text"] = base[i]


def rng(seed: int, *salts: int) -> np.random.Generator:
    s = np.uint64(seed & 0xFFFFFFFF)
    for k in salts:
        s = np.uint64((int(s) * 1000003 + int(k) * 7919 + 12345) & 0xFFFFFFFFFFFF)
    return np.random.default_rng(int(s))


def smoothstep(a, b, x):
    t = np.clip((x - a) / (b - a + 1e-12), 0.0, 1.0)
    return t * t * (3 - 2 * t)


# ---------------------------------------------------------------- geography
# The local frame, relief and water distance belong to the active scene (src/core/scene.py, scene.json::place).
def to_local(lat, lon):
    from src.core.scene import context
    return context().proj.to_local(lat, lon)


def river_distance(x, y):
    """Distance (m) from the nearest OSM water surface (0 inside the river)."""
    from src.core.scene import context
    return context().river_distance(x, y)


def terrain_height(x, y):
    """Relief of the active scene in metres above the water (0 = river level), see src/core/geo.py."""
    from src.core.scene import context
    return context().terrain_height(x, y)


# -------------------------------------------------------------------- camera
def camera_target(cfg: dict):
    """(x, y) the camera aims at: camera.look_at {"landmark": id} or {"xy": [x, y]}, else look_at_lat / look_at_lon."""
    c = cfg["camera"]
    la = c.get("look_at")
    if la:
        if "landmark" in la:
            lm = next((m for m in cfg.get("landmarks", []) if m["id"] == la["landmark"]), None)
            if lm is None:
                raise ValueError(f"camera.look_at: no landmark {la['landmark']!r}")
            dx, dy = la.get("offset_xy_m", (0.0, 0.0))     # aim beside the landmark (it stays the subject)
            return float(lm["x"]) + float(dx), float(lm["y"]) + float(dy)
        return float(la["xy"][0]), float(la["xy"][1])
    return to_local(c["look_at_lat"], c["look_at_lon"])


def camera_xy(cfg: dict):
    """((cx, cy), (tx, ty)): the base viewpoint and the target in the local frame, without the terrain."""
    c = cfg["camera"]
    tx, ty = camera_target(cfg)
    if "from" in c:                                   # viewpoint by bearing (deg from north, clockwise) and distance
        b = math.radians(float(c["from"]["bearing_deg"]))
        d = float(c["from"]["distance_m"])
        return (tx + d * math.sin(b), ty + d * math.cos(b)), (tx, ty)
    return to_local(c["lat"], c["lon"]), (tx, ty)


def camera_state(cfg: dict, t_norm: float) -> dict:
    """Camera position/orientation at normalised time t_norm in [0,1]."""
    c = cfg["camera"]
    (cx, cy), (tx, ty) = camera_xy(cfg)
    gz = float(terrain_height(cx, cy))
    yaw = math.atan2(ty - cy, tx - cx) + math.radians(c.get("yaw_offset_deg", 0.0))
    e = t_norm * t_norm * (3 - 2 * t_norm) if c.get("ease") == "smoothstep" else t_norm
    fwd = np.array([math.cos(yaw), math.sin(yaw), 0.0])
    right = np.array([math.sin(yaw), -math.cos(yaw), 0.0])
    pos = np.array([cx, cy, gz + c["height_m"]]) + fwd * c.get("dolly_m", 0.0) * e \
        + right * c.get("lateral_m", 0.0) * e + np.array([0, 0, c.get("lift_m", 0.0) * e])
    if "pitch_deg" in c:
        pitch = math.radians(c["pitch_deg"])
    else:                                             # aim at look_at.z_m above the target's ground
        tz = float(terrain_height(tx, ty)) + float(c.get("look_at", {}).get("z_m", 0.0))
        pitch = math.atan2(tz - (gz + c["height_m"]), math.hypot(tx - cx, ty - cy))
    # the loop-closed move on top of the base pose: a camera.rig module (src/core/camera_rigs.py)
    from src import modules
    from src.core.camera_rigs import rig_name
    rig = modules.get("camera.rig", rig_name(c))
    pos, yaw, pitch, roll = rig.evaluate(c, t_norm, pos, yaw, pitch, fwd, right, gz, target=(tx, ty))
    from src.event_types import has_effects
    if has_effects(cfg):                              # camera kicks of the scene's effects (A22)
        from src.rendering.effects_runtime import camera_kick
        dpos, dyaw, dpitch = camera_kick(cfg, t_norm)
        pos, yaw, pitch = pos + dpos, yaw + dyaw, pitch + dpitch
    return {"pos": pos, "yaw": yaw, "pitch": pitch, "roll": roll, "vfov": math.radians(c["vfov_deg"]),
            "near": c["near"], "far": c["far"]}


# handheld micro-shake: loop-periodic harmonics k (cycles per 15 s loop), fixed phases -> frame 450 == frame 0
_SHAKE_K = (7, 11, 13, 17, 23)
_SHAKE_PH = ((0.3, 2.1, 4.0), (1.7, 0.4, 5.2), (5.1, 3.3, 0.9), (2.6, 4.8, 1.5), (0.8, 1.2, 3.7))   # per harmonic: (x, y, z) / (yaw, pitch, roll)
_SHAKE_W = (1.0, 0.8, 0.65, 0.45, 0.3)


def _shake(w, amp):
    """3 loop-periodic shake channels of total RMS-ish amplitude amp (units of amp)."""
    out = np.zeros(3)
    norm = sum(_SHAKE_W)                     # peak-normalised: |channel| <= amp
    for k, ph, a in zip(_SHAKE_K, _SHAKE_PH, _SHAKE_W):
        for i in range(3):
            out[i] += a * math.sin(k * w + ph[i])
    return out * (amp / norm)


def _kick(t, kick):
    """Decaying oscillation for one event kick: (pos_m, ang_deg) scalars at film time t (seconds).
    Windowed so the tail is exactly zero before the loop seam (fade 14.55 -> 14.9 s)."""
    u = t - float(kick["t_s"])
    dec = float(kick.get("decay_s", 0.8))
    if u < 0.0 or u > 5.0 * dec:
        return 0.0, 0.0
    f = float(kick.get("hz", 5.5))
    env = math.exp(-u / dec) * math.sin(2 * math.pi * f * u) * smoothstep(0.0, 0.03, u)
    env *= 1.0 - smoothstep(14.55, 14.9, t)
    return float(kick.get("pos_m", 0.0)) * env, float(kick.get("ang_deg", 0.0)) * env


def _camera_drama(d, t_norm, pos0, yaw0, pitch0, fwd, right, gz):
    """Dramatic, loop-periodic camera: every term is a harmonic of 1/15 Hz (k = 1..3 for the moves, 7..23 for the
    handheld shake) or a kick windowed inside the loop, and every term is zero at t = 0 so camera_state(cfg, 0.0)
    (the pose all the camera-relative placements were authored against) is unchanged.

    The moves orbit a pivot on the tower: the aim is re-solved every frame so the pivot keeps its t = 0 screen position,
    and the configured yaw / pitch drift is added on top. That is what lets the crane and the lateral drift be tens
    of metres while the tower stays framed between the frame top and the text block."""
    w = 2 * math.pi * t_norm
    t = t_norm * 15.0
    s1, s2, s3 = math.sin(w), math.sin(2 * w), math.sin(3 * w)
    c1, c2 = math.cos(w), math.cos(2 * w)
    up = np.array([0.0, 0.0, 1.0])
    dolly = float(d.get("dolly_m", 0.0)) * (0.5 * (1 - c1) - 0.08 * (1 - c2))          # push-in, peak at 7.5 s
    crane = float(d.get("crane_m", 0.0)) * (0.5 * (1 - c1) + 0.12 * s2)                 # rise-only (a sink lifts the statue into the text)
    orbit = 0.5 * (1 - c1) + 0.35 * s1 + 0.04 * s3                                      # -0.11 .. 1.11, peak ~6 s
    lateral = float(d.get("lateral_m", 0.0)) * orbit                                     # slide towards the rave side
    pos = pos0 + fwd * dolly + right * lateral + up * crane
    # aim: keep the pivot where it was at t = 0, then add the drift
    pivot = np.array(d.get("pivot", [0.0, 0.0, 150.0]), np.float64) + np.array([0.0, 0.0, gz])
    def aim(p):
        v = pivot - p
        return math.atan2(v[1], v[0]), math.atan2(v[2], math.hypot(v[0], v[1]))
    ya, pa = aim(pos); ya0, pa0 = aim(pos0)
    # the gaze drifts towards the rave (yaw right = negative) in phase with the slide, so the far background stays
    # put while the foreground parallaxes: the slide alone would carry the horizon sprites out of frame
    yaw = yaw0 + (ya - ya0) - math.radians(float(d.get("yaw_deg", 0.0))) * orbit
    pitch = pitch0 + (pa - pa0) + math.radians(float(d.get("pitch_deg", 0.0))) * (0.75 * s1 + 0.25 * s2)
    roll = math.radians(float(d.get("roll_deg", 0.0))) * (0.7 * s1 + 0.3 * s2)
    # handheld micro-shake
    sh = d.get("shake", {})
    sp = _shake(w, float(sh.get("pos_m", 0.0))); sa = _shake(w + 1.0, float(sh.get("ang_deg", 0.0)))
    pos = pos + right * sp[0] + fwd * sp[1] + up * sp[2]
    yaw += math.radians(sa[0]); pitch += math.radians(sa[1]); roll += math.radians(sa[2])
    # event kicks
    for k in d.get("kicks", []):
        kp, ka = _kick(t, k)
        pos = pos + up * (kp * 0.7) + right * (kp * 0.3)
        pitch += math.radians(ka * 0.8); roll += math.radians(ka * 0.4)
    return pos, yaw, pitch, roll


def look_matrices(pos, yaw, pitch, vfov, aspect, near, far, roll=0.0):
    fwd = np.array([math.cos(yaw) * math.cos(pitch), math.sin(yaw) * math.cos(pitch), math.sin(pitch)])
    up0 = np.array([0.0, 0.0, 1.0])
    right = np.cross(fwd, up0); right /= np.linalg.norm(right)
    up = np.cross(right, fwd)
    if roll:
        cr, sr = math.cos(roll), math.sin(roll)
        right, up = right * cr + up * sr, up * cr - right * sr
    view = np.eye(4)
    view[0, :3] = right; view[1, :3] = up; view[2, :3] = -fwd
    view[:3, 3] = -view[:3, :3] @ pos
    f = 1.0 / math.tan(vfov / 2)
    proj = np.zeros((4, 4))
    proj[0, 0] = f / aspect
    proj[1, 1] = f
    proj[2, 2] = (far + near) / (near - far)
    proj[2, 3] = 2 * far * near / (near - far)
    proj[3, 2] = -1.0
    return view, proj, fwd, right, up


def mirror_about_z(view_pos, yaw, pitch, z0):
    """Camera mirrored across the horizontal plane z=z0 (planar reflections)."""
    p = view_pos.copy(); p[2] = 2 * z0 - p[2]
    return p, yaw, -pitch
