"""Smoke plume parameters derived from the large fires + the profile timing."""
from __future__ import annotations

import math

import numpy as np

from src.core.common import smoothstep


def _bump(t, t0, t1, t2):
    """0 -> 1 (at t1) -> 0 with smooth edges."""
    if t <= t0 or t >= t2:
        return 0.0
    if t < t1:
        x = (t - t0) / (t1 - t0)
    else:
        x = (t2 - t) / (t2 - t1)
    return float(x * x * (3 - 2 * x))


def plume_height(f: dict) -> float:
    """Column height (m) of a large fire's smoke plume by its kind and radius (explosions grow over time instead)."""
    if f.get("plume", "plain") in ("left_profile", "right_profile"):
        return 720.0
    return 240.0 if f["radius"] < 40 else 520.0


def plume_radius(r0: float, h: float, H: float) -> float:
    """Plume radius at height h over the base (volumetric.frag::plumeSample): grows, then the anvil spreads."""
    x = min(max((h / H - 0.75) / 0.25, 0.0), 1.0)
    return r0 * (1.0 + h / (0.55 * H) + 2.2 * x * x * (3 - 2 * x))


def plume_uniforms(cfg: dict, fires, t: float):
    sm = cfg["smoke"]
    pos, par, prof, fire = [], [], [], []
    for f in fires.large:
        kind = f.get("plume", "plain")
        strength = f.get("plume_strength", 0.6) * sm["density"]
        H = plume_height(f)
        I = fires.intensity(f, t)
        grow = 1.0
        if "grow_start_s" in f:
            grow = 0.15 + 0.85 * float(smoothstep(f["grow_start_s"], f["grow_end_s"], t))
            # the smoke column rises after the fire takes hold (explosions: a fast mushrooming puff)
            lag = 0.4 if f.get("event") == "explosion" else 1.5
            strength *= float(smoothstep(f["grow_start_s"], f["grow_end_s"] + lag, t))
            if f.get("event") == "explosion":
                H = 420.0 * float(smoothstep(f["grow_start_s"] - 0.1, f["grow_start_s"] + 3.5, t)) + 60.0
        if "decay_start_s" in f:
            strength *= 1.0 - 0.95 * float(smoothstep(f["decay_start_s"], f["decay_end_s"], t))
        pos.append((f["x"], f["y"], f["z"], f["radius"] * 1.1))
        par.append((strength, H, f["intensity"] * cfg["fires"]["global_intensity"], f["seed"]))
        mode = 1.0 if kind == "left_profile" else (-1.0 if kind == "right_profile" else 0.0)
        w = sm["profile_strength"] * _bump(t, sm["profile_start_s"], sm["profile_peak_s"], sm["profile_end_s"]) if mode != 0 else 0.0
        prof.append((mode, w, f["radius"] * 4.6, H * 0.55))
        fl = (I / max(f["intensity"], 1e-6)) if f["intensity"] > 0 else 1.0
        fgrow = grow
        if f.get("event") == "explosion":
            # fireball: radius and height balloon for half a second, then settle
            a = t - f["grow_start_s"]
            ball = math.exp(-max(a, 0.0) / 0.5) if a >= 0 else 0.0
            fgrow = float(smoothstep(f["grow_start_s"] - 0.03, f["grow_start_s"] + 0.1, t)) * (1.0 + 1.2 * ball)
            fgrow *= 1.0 - 0.9 * float(smoothstep(f.get("decay_start_s", 99), f.get("decay_end_s", 100), t))
        fire.append((f["radius"] * 0.85, f["height"], float(np.clip(fl, 0.5, 1.5)), fgrow))
    wind = sm["wind"]
    wn = np.hypot(*wind) + 1e-9
    wv = (wind[0] / wn * sm["wind_speed"] * 0.12, wind[1] / wn * sm["wind_speed"] * 0.12, 0.0)
    return (np.array(pos, np.float32), np.array(par, np.float32), np.array(prof, np.float32),
            np.array(fire, np.float32), wv)
