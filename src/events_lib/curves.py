"""Pure curves of time for an event recipe: light envelope and camera kick. numpy-free maths, no engine imports."""
from __future__ import annotations

import math


def smoothstep(a: float, b: float, x: float) -> float:
    if b <= a:
        return 1.0 if x >= b else 0.0
    u = min(1.0, max(0.0, (x - a) / (b - a)))
    return u * u * (3.0 - 2.0 * u)


_K = 4.0   # decay steepness of the "exp" shape (reaches exactly 0 at the end through a normalisation)


def _decay(shape: str, u: float) -> float:
    """1 -> 0 over u in [0, 1]."""
    u = min(1.0, max(0.0, u))
    if shape == "linear":
        return 1.0 - u
    if shape == "smooth":
        return 1.0 - u * u * (3.0 - 2.0 * u)
    if shape == "exp":
        return (math.exp(-_K * u) - math.exp(-_K)) / (1.0 - math.exp(-_K))
    raise ValueError(f"unknown envelope shape {shape!r}")


def shape_times(p: dict) -> tuple[float, float, float]:
    """(attack, hold, decay) seconds from sampled params; hold fills what dur_s leaves."""
    a = max(1e-4, float(p["attack_s"]))
    d = max(1e-4, float(p["decay_s"]))
    dur = float(p.get("dur_s", a + d))
    if a + d > dur:
        s = dur / (a + d)
        a, d = max(1e-4, a * s), max(1e-4, d * s)
    return a, max(0.0, dur - a - d), d


def envelope_value(p: dict, t: float) -> float:
    """Light/intensity curve in [0, 1] at t seconds after the event starts. Zero before and after, continuous."""
    a, h, d = shape_times(p)
    if t <= 0.0 or t >= a + h + d:
        return 0.0
    peak = min(1.0, max(0.0, float(p["peak"])))
    if t < a:
        v = smoothstep(0.0, a, t)
    elif t < a + h:
        v = 1.0
    else:
        v = _decay(p.get("shape", "exp"), (t - a - h) / d)
    f = min(1.0, max(0.0, float(p.get("flicker", 0.0))))
    if f:
        # multiplicative flicker in [1 - f, 1], continuous
        m = 0.5 * (math.sin(2 * math.pi * 17.0 * t) * 0.6 + math.sin(2 * math.pi * 41.0 * t + 1.3) * 0.4) + 0.5
        v *= 1.0 - f * m
    return min(1.0, max(0.0, peak * v))


def kick_value(k: dict | None, t: float) -> tuple[float, float]:
    """(pos_m, ang_deg) camera kick at t seconds after the event: a damped oscillation that is exactly zero from
    5 decay times on (same family as the engine's camera.drama.kicks, with a smooth fade of the tail)."""
    if not k or t <= 0.0:
        return 0.0, 0.0
    dec = max(1e-3, float(k["decay_s"]))
    if t >= 5.0 * dec:
        return 0.0, 0.0
    env = math.exp(-t / dec) * math.sin(2 * math.pi * float(k["hz"]) * t) * smoothstep(0.0, 0.03, t)
    env *= 1.0 - smoothstep(3.0 * dec, 5.0 * dec, t)
    return float(k["pos_m"]) * env, float(k["ang_deg"]) * env
