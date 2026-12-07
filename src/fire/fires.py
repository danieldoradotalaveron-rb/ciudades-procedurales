"""Fire system: placement of large / medium / small fires and per-frame light
parameters with irregular, de-synchronised temporal variation."""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng, terrain_height, smoothstep


def _flicker(t, seed, speed):
    """Smooth, coherent 0.8..1.2 multiplier: slow breathing (0.2-0.5 Hz) plus a 1-3 Hz flame pulse.

    Deliberately band-limited (nothing above ~3 Hz) so the light on the facades breathes instead of
    buzzing; `speed` only scales the pulse, the breathing stays slow for every fire."""
    s = seed * 100.0
    sp = min(speed, 1.6)
    breath = math.sin(t * 1.9 + s) * 0.6 + math.sin(t * 3.1 + s * 2.1) * 0.4            # ~0.3-0.5 Hz
    pulse = math.sin(t * 8.5 * sp + s * 0.7) * 0.7 + math.sin(t * 13.7 * sp + s * 1.3) * 0.3   # ~1.4-2.2 Hz
    f = breath * 0.55 + pulse * 0.45 * (0.6 + 0.4 * breath)
    return 1.0 + 0.2 * f


# the explosion (scene.json::timeline, type "explosion"): a very bright, very short flash (fast exponential decay)
# that lights the whole city, then a slower ember afterglow carried by the fire itself (see `intensity`)
def explosion_flash(t, t0=None, cfg=None):
    """0..1 envelope of the blast light: instant rise, e-folding in `light.decay_s` (~0.16 s), a weak second pulse,
    gone at +`light.end_after_s` (0.8 s). t0 defaults to the first explosion of the timeline."""
    from src.timeline import timeline
    e = timeline(cfg).first("explosion")          # cfg: the scene being resolved (the solver must not reload it)
    if e is None:
        return 0.0
    light = e["light"]
    t0 = e["t_s"] if t0 is None else t0
    a = t - t0
    if a < -0.02 or a > light["end_after_s"]:
        return 0.0
    rise = float(smoothstep(-0.02, 0.03, a))
    core = math.exp(-max(a, 0.0) / light["decay_s"])
    second = 0.22 * math.exp(-((a - 0.28) ** 2) / (2 * 0.07 ** 2))        # second shock / fireball bloom
    tail = 0.08 * math.exp(-max(a, 0.0) / 0.35)
    fade = 1.0 - float(smoothstep(0.55, 0.8, a))
    return rise * (core + second + tail) * fade


class FireSystem:
    def __init__(self, cfg: dict, roads: list[dict], cam_xy, view_dir):
        self.cfg = cfg
        seed = cfg["seed"]
        self.large = []
        for i, f in enumerate(cfg["fires"]["large"]):
            gz = float(terrain_height(f["x"], f["y"]))
            self.large.append({**f, "z": gz + float(f.get("z_offset_m", 0.0)), "seed": float(rng(seed, 21, i).random())})
        # candidate points along roads inside the view wedge, between 500 m and 3500 m
        half = math.radians(cfg["geo"]["half_angle_deg"] - 3.0)
        pts = []
        excl = [tuple(e) for e in cfg["fires"].get("exclude_zones", [])]  # (x, y, radius)
        for f in roads:
            t = f["tags"]
            cls = t.get("highway")
            if cls not in ("primary", "secondary", "tertiary", "residential", "trunk", "pedestrian"):
                continue
            if t.get("bridge") == "yes":
                continue
            c = np.asarray(f["coords"])
            for i in range(len(c) - 1):
                a, b = c[i], c[i + 1]
                L = np.hypot(*(b - a))
                n = max(1, int(L / 25))
                for k in range(n):
                    p = a + (b - a) * (k + 0.5) / n
                    rel = p - cam_xy
                    d = np.hypot(*rel)
                    ang = math.atan2(rel[1], rel[0])
                    dang = (ang - view_dir + math.pi) % (2 * math.pi) - math.pi
                    if any(np.hypot(p[0] - ex[0], p[1] - ex[1]) < ex[2] for ex in excl):
                        continue
                    if 420 < d < 3600 and abs(dang) < half:
                        w = {"primary": 3.0, "trunk": 2.0, "secondary": 2.2, "tertiary": 1.4}.get(cls, 0.7)
                        pts.append((p[0], p[1], w, d))
        pts = np.array(pts)
        r = rng(seed, 22)
        print(f"[fire] {len(pts)} candidate road points")
        self.medium, self.small = [], []
        if len(pts):
            prob = pts[:, 2] / pts[:, 2].sum()
            nm = cfg["fires"]["medium_count"]
            ns = cfg["fires"]["small_count"]
            idx = r.choice(len(pts), size=nm + ns, replace=False, p=prob)
            for j, i in enumerate(idx):
                x, y, _, d = pts[i]
                x += r.normal(0, 3.0); y += r.normal(0, 3.0)
                gz = float(terrain_height(x, y))
                s = float(r.random())
                kind = "medium" if j < nm else "small"
                rad = r.uniform(7, 13) if kind == "medium" else r.uniform(2.2, 4.5)
                hgt = rad * r.uniform(1.6, 2.6)
                fire = {"x": float(x), "y": float(y), "z": gz, "radius": float(rad), "height": float(hgt),
                        "intensity": r.uniform(0.7, 1.2), "seed": s, "speed": r.uniform(1.6, 3.2) if kind == "small" else r.uniform(0.9, 1.6),
                        "dist": float(d), "kind": kind}
                (self.medium if kind == "medium" else self.small).append(fire)
        print(f"[fire] {len(self.large)} large, {len(self.medium)} medium, {len(self.small)} small fires")

    # -------------------------------------------------------------- per frame
    def intensity(self, f, t):
        g = 1.0
        if "grow_start_s" in f:
            g = 0.15 + 0.85 * float(smoothstep(f["grow_start_s"], f["grow_end_s"], t))
            if f.get("event") == "explosion":
                # nothing before the detonation, then a hard fireball that settles into a fire
                g = float(smoothstep(f["grow_start_s"] - 0.03, f["grow_start_s"] + 0.08, t))
                g *= 1.0 + 3.5 * math.exp(-max(t - f["grow_start_s"], 0.0) / 0.45)
        if "decay_start_s" in f:
            g *= 1.0 - 0.92 * float(smoothstep(f["decay_start_s"], f["decay_end_s"], t))
        return f["intensity"] * g * _flicker(t, f["seed"], f.get("speed", 1.0)) * self.cfg["fires"]["global_intensity"]

    def lights(self, t):
        """Point lights (pos+radius, colour*intensity+kind) for the deferred pass."""
        pos, col = [], []
        warm = np.array([1.0, 0.52, 0.18])
        for f in self.large:
            I = self.intensity(f, t)
            pos.append((f["x"], f["y"], f["z"] + f["height"] * 0.45, f["radius"] * 1.6))
            col.append((*(warm * I * 4.5), 0.0))
        for f in self.medium:
            I = self.intensity(f, t)
            pos.append((f["x"], f["y"], f["z"] + f["height"] * 0.4, f["radius"] * 1.7))
            col.append((*(warm * I * 2.2), 0.0))
        for f in self.small:
            I = self.intensity(f, t)
            pos.append((f["x"], f["y"], f["z"] + f["height"] * 0.4, f["radius"] * 2.0))
            col.append((*(warm * I * 1.3), 0.0))
        # the detonation itself: kind 2 = blast flash (no range cut-off in the shaders, lights the smoke
        # from below, specular glints on every window), decaying in a fraction of a second
        for f in self.large:
            if f.get("event") != "explosion":
                continue
            e = explosion_flash(t, f["grow_start_s"], self.cfg)
            if e <= 1e-4:
                continue
            blast = np.array([1.0, 0.62, 0.30]) * e * 10.0 * self.cfg["fires"]["global_intensity"]
            pos.append((f["x"], f["y"], f["z"] + f["height"] * 0.9 + 25.0 * e, f["radius"] * 4.0))
            col.append((*blast, 2.0))
        return np.array(pos, np.float32), np.array(col, np.float32)

    def all_fires(self):
        return self.large + self.medium + self.small
