"""Timeline events: everything that *happens* during the 15 seconds.

    0.55 s  atmospheric flash (far detonation, cool light under the cloud deck)
    3.0 s   red signal flare launched from the Champ de Mars; drifts down until ~7 s
    5.6-7.0 blackout wave: street by street the windows go dark, closing in on the tower
    7.0 s   the tower's own lights stutter and fail; partial return at 8.6 s
    8.6 s   gas explosion on the right bank: hard flash, fireball, mushrooming column
    9.5-12  drone B's searchlight sweeps the frame and finds the gap on Pont d'Iena
    14.4 s  text fades out so the film loops (camera path is closed)

(Paris; every time and position comes from scene.json::timeline, see src/timeline.py.)
All functions are pure in t so frames render independently. The module constants (EXPLOSION_T, GAS_TIMES, ...)
are read from the active scene's timeline on first access."""
from __future__ import annotations

import math

import numpy as np

from src.core.common import smoothstep
from src.timeline import timeline


def flash_amount(cfg, t):
    """Scalar sky/ambient flash in [0, ~0.5]: every `flash` event, then every explosion's flash, in timeline order."""
    out = 0.0
    tl = timeline(cfg)
    fl = [(e["t_s"], e["dur_s"], e["amp"]) for e in tl.of_type("flash")]
    fl += [(e["t_s"], e["flash"]["dur_s"], e["flash"]["amp"]) for e in tl.of_type("explosion") if "flash" in e]
    for t0, d, amp in fl:
        if t0 <= t <= t0 + d:
            x = (t - t0) / d
            out += float(np.exp(-x * 4.0) * (1.0 + 0.6 * np.sin(x * 25.0)) * (1 - x) * amp)
    return out


def tower_light_level(t):
    """Residual illumination of the landmark (`landmark_lights_fail`): stutter, failure, partial return."""
    e = timeline().first("landmark_lights_fail")
    if e is None or t < e["t_s"]:
        return 1.0
    if t < e["stutter_end_s"]:
        return 1.0 if (int(t * 18) % 3) else 0.15
    if t < e["dark_end_s"]:
        return 0.0
    if t < e["return_s"]:
        return 0.45 * (1.0 if (int(t * 12) % 2) else 0.3)
    return e["residual"]


def blackout(t):
    """(wave radius from the origin in metres, residual level for blacked-out blocks), from `blackout_wave`.

    Blocks farther from the origin than the radius are dark. The wave closes from `from_m` to 0 over `dur_s`;
    after `return_s` part of the windows come back (`residual`, flickering by `flicker`)."""
    e = timeline().first("blackout_wave")
    if e is None or t < e["t_s"]:
        return 1e6, 1.0
    if t < e["end_s"]:
        u = (t - e["t_s"]) / e["dur_s"]
        u = u * u * (3 - 2 * u)
        return e["from_m"] * (1.0 - u), 0.0
    if t < e["return_s"]:
        return 0.0, 0.0
    return 0.0, e["residual"] + e["flicker"] * (1.0 if int(t * 9) % 7 else 0.0)


def _flare():
    return timeline().first("flare")


def flare_state(t, wind):
    """Position (3,), intensity 0..1, phase string for the red parachute flare; None if not alive."""
    e = _flare()
    if e is None:
        return None
    FLARE_T0, FLARE_RISE, FLARE_END = e["t_s"], e["rise_s"], e["end_s"]
    FLARE_LAUNCH = np.array(e["launch"], np.float64)
    if t < FLARE_T0 or t > FLARE_END:
        return None
    a = t - FLARE_T0
    w = np.array([wind[0], wind[1], 0.0])
    if a < FLARE_RISE:
        u = a / FLARE_RISE
        z = 7.5 + 165.0 * (1.0 - (1.0 - u) ** 2)              # decelerating climb
        p = FLARE_LAUNCH + np.array([0.0, 0.0, z - 7.5]) + w * (2.0 * a) + np.array([6.0 * u, -2.0 * u, 0.0])
        return p, 0.35 + 0.65 * u, "rise"
    d = a - FLARE_RISE
    z = 172.5 - 11.0 * d - 0.6 * d * d                         # parachute descent
    p = FLARE_LAUNCH + np.array([8.4, -2.8, z - 7.5]) + w * (2.0 * FLARE_RISE + 5.5 * d) \
        + np.array([math.sin(d * 1.3) * 3.0, math.cos(d * 1.1) * 3.0, 0.0])
    fade = 1.0 - smoothstep(FLARE_END - 1.2, FLARE_END, t)
    flick = 0.85 + 0.15 * math.sin(d * 23.0) * math.sin(d * 7.1)
    return p, float(fade * flick), "fall"


# ------------------------------------------------------------------ street-level timeline
# Tear-gas canisters landing at the police lines, police charges, Molotov throws and the
# explosion's shockwave are consumed by src/crowds (panic scatter, ducking) and src/armour.
SHOCK_SPEED_MPS = 340.0


def _explosion():
    e = timeline().first("explosion")
    if e is None:
        raise LookupError("the scene's timeline has no explosion")
    return e


def _constant(name):
    tl = timeline()
    if name == "GAS_TIMES":                      # canister impact times (s), one per front in turn
        e = tl.first("teargas_volley")
        return tuple(e["times_s"]) if e else ()
    if name == "CHARGE_TIMES":                   # (time, front id): lines break into running pairs
        e = tl.first("police_charges")
        return tuple(tuple(x) for x in e["at"]) if e else ()
    if name == "MOLOTOV_TIMES":                  # (throw time, front id)
        e = tl.first("molotov_throws")
        return tuple(tuple(x) for x in e["at"]) if e else ()
    if name == "EXPLOSION_T":
        return _explosion()["t_s"]
    if name == "EXPLOSION_POS":
        return np.array(_explosion()["at"]["xy"], np.float64)
    f = _flare()
    if name in ("FLARE_T0", "FLARE_RISE", "FLARE_END", "FLARE_LAUNCH") and f is None:
        raise LookupError("the scene's timeline has no flare")
    if name == "FLARE_T0":
        return f["t_s"]
    if name == "FLARE_RISE":
        return f["rise_s"]
    if name == "FLARE_END":
        return f["end_s"]
    if name == "FLARE_LAUNCH":
        return np.array(f["launch"], np.float64)
    raise AttributeError(f"module 'src.events' has no attribute {name!r}")


def __getattr__(name):
    return _constant(name)


def shock_arrival(x, y):
    """Time at which the explosion's pressure wave reaches ground points (x, y)."""
    T, P = _constant("EXPLOSION_T"), _constant("EXPLOSION_POS")
    return T + np.hypot(np.asarray(x) - P[0], np.asarray(y) - P[1]) / SHOCK_SPEED_MPS


def flare_light(t, wind):
    s = flare_state(t, wind)
    if s is None:
        return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)
    p, I, _ = s
    col = np.array([2.6, 0.32, 0.14]) * I * 0.5
    return (np.array([[p[0], p[1], p[2], 55.0]], np.float32), np.array([[*col, 0.0]], np.float32))
