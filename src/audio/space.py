"""Acoustic space for the soundtrack: where things are relative to the camera, how far
sound travels (delay, 1/r, night-air absorption), synthetic reverberation impulse
responses for the city, and retarded-time (Doppler) rendering of moving sources.

Geometry comes from the same config / modules as the picture: the camera from
src.core.common.camera_state, fires from config, the fronts from src.crowds.flow,
the rave from src.rave.placement, the explosion from src.events.
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import camera_state, look_matrices
from . import dsp
from .dsp import SR, N, C_SOUND


# ------------------------------------------------------------------ scene geometry
class Scene:
    """Camera-relative positions of the sound sources (metres, screen-x fraction, pan)."""

    def __init__(self, cfg):
        cs = camera_state(cfg, 0.0)
        self.cam = np.asarray(cs["pos"], np.float64)
        self.yaw = float(cs["yaw"])
        self.vfov = float(cs["vfov"])
        self.aspect = cfg["output"]["width"] / cfg["output"]["height"]
        view, proj, fwd, right, up = look_matrices(self.cam, self.yaw, cs["pitch"], self.vfov, self.aspect, cs["near"], cs["far"])
        self.fwd, self.right, self.up = fwd, right, up
        self.tan_h = math.tan(self.vfov / 2) * self.aspect

    def rel(self, x, y, z=None):
        """(distance m, screen-x fraction) of a world point; z defaults to ground-ish 10 m."""
        z = 10.0 if z is None else z
        d = np.array([x, y, z], np.float64) - self.cam
        dist = float(np.linalg.norm(d))
        ang = math.atan2(d[1], d[0]) - self.yaw
        ang = (ang + math.pi) % (2 * math.pi) - math.pi
        sx = 0.5 - 0.5 * math.tan(np.clip(ang, -1.2, 1.2)) / self.tan_h
        return dist, float(sx)

    def pan(self, x, y, z=None):
        return dsp.sx_to_pan(self.rel(x, y, z)[1])

    def az(self, x, y, z=None):
        """Virtual azimuth (deg, + right) for the binaural spatialiser."""
        return azimuth_deg(self.rel(x, y, z)[1])

    def delay(self, x, y, z=None):
        return self.rel(x, y, z)[0] / C_SOUND

    def screen_to_world(self, sx, sy, dist):
        """Opening-frame screen fraction + distance -> world point (same mapping as src.dieselpunk.flights)."""
        ty = math.tan(self.vfov / 2)
        tx = ty * self.aspect
        d = self.fwd + self.right * ((sx * 2 - 1) * tx) + self.up * ((1 - sy * 2) * ty)
        d = d / np.linalg.norm(d)
        return self.cam + d * dist


# ------------------------------------------------------------------ propagation
def air_cutoff(dist_m):
    """Rough low-pass cutoff (Hz) standing in for atmospheric absorption + night-time ground effect."""
    return float(np.clip(9000.0 * (250.0 / max(dist_m, 50.0)) ** 0.85, 350.0, 12000.0))


def distance_gain(dist_m, ref_m=500.0):
    return ref_m / max(dist_m, 20.0)


def far(x, dist_m, order=2):
    """Static distance colouring: 1/r gain and the air-absorption low-pass."""
    return dsp.lp(x, air_cutoff(dist_m), order) * distance_gain(dist_m)


# ------------------------------------------------------------------ synthetic reverberation
def city_ir(r, length_s=4.0, t60=(5.0, 3.2, 1.3), er=None, predelay_ms=12.0, wet_lp=4500.0, tail_gain=1.0):
    """Stereo impulse response for a large open city at night.

    Early reflections: sparse low-passed noise bursts (facade returns) at the given (delay s, gain, pan)
    taps. Late field: two decorrelated exponentially decaying noises, with separate decay times for
    low (<200 Hz), mid and high (>1.5 kHz) bands, so the tail darkens as it dies."""
    n = int(length_s * SR)
    t = dsp.time_axis(n)
    ir = np.zeros((n, 2), np.float64)
    if er is None:
        er = [(0.045, 0.55, -0.6), (0.085, 0.42, 0.7), (0.140, 0.35, -0.3), (0.215, 0.28, 0.45),
              (0.330, 0.22, -0.8), (0.470, 0.17, 0.2), (0.650, 0.12, 0.8)]
    for d, g, p in er:
        k = int(d * SR)
        L = int(r.uniform(0.008, 0.030) * SR)
        burst = dsp.lp(r.standard_normal(L).astype(np.float32), 2500.0) * np.exp(-np.arange(L) / (L * 0.4))
        a = (p + 1) * 0.25 * math.pi
        if k + L < n:
            ir[k:k + L, 0] += burst * g * math.cos(a)
            ir[k:k + L, 1] += burst * g * math.sin(a)
    # late field
    for ch in range(2):
        w = r.standard_normal(n).astype(np.float32)
        lo = dsp.lp(w, 200.0) * np.exp(-6.908 * t / t60[0])
        mid = dsp.bp(w, 200.0, 1500.0) * np.exp(-6.908 * t / t60[1])
        hi = dsp.hp(w, 1500.0) * np.exp(-6.908 * t / t60[2])
        tail = (lo + mid + hi) * dsp.smooth01(t, 0.0, 0.06)
        ir[:, ch] += tail * 0.35 * tail_gain
    pd = int(predelay_ms * 1e-3 * SR)
    ir = np.concatenate([np.zeros((pd, 2)), ir])[:n]
    ir = dsp.lp(ir.astype(np.float32), wet_lp)
    ir /= math.sqrt(float(np.sum(ir ** 2)) / 2.0 + 1e-12)      # unit energy per channel-ish
    return ir.astype(np.float32)


def blast_ir(r, length_s=9.0):
    """Long, dark IR for the explosion: discrete echo clusters off whole districts, then a very long
    low tail (T60 ~ 9 s under 150 Hz, far shorter above)."""
    clusters = [(0.32, 0.55, 0.5), (0.74, 0.45, -0.7), (1.25, 0.38, 0.3), (1.95, 0.30, -0.5),
                (2.80, 0.22, 0.8), (3.70, 0.16, -0.3), (4.90, 0.11, 0.6), (6.20, 0.07, -0.6)]
    n = int(length_s * SR)
    t = dsp.time_axis(n)
    ir = np.zeros((n, 2), np.float64)
    for d, g, p in clusters:
        k = int(d * SR)
        L = int(r.uniform(0.10, 0.28) * SR)
        if k + L >= n:
            continue
        burst = dsp.lp(r.standard_normal(L).astype(np.float32), 900.0 * (1.0 - 0.6 * d / length_s)) \
            * np.exp(-np.arange(L) / (L * 0.33)) * dsp.smooth01(np.arange(L) / SR, 0.0, 0.015)
        a = (p + 1) * 0.25 * math.pi
        ir[k:k + L, 0] += burst * g * math.cos(a)
        ir[k:k + L, 1] += burst * g * math.sin(a)
    for ch in range(2):
        w = r.standard_normal(n).astype(np.float32)
        lo = dsp.lp(w, 150.0) * np.exp(-6.908 * t / 7.0)
        mid = dsp.bp(w, 150.0, 800.0) * np.exp(-6.908 * t / 3.5)
        hi = dsp.hp(w, 800.0) * np.exp(-6.908 * t / 1.5)
        ir[:, ch] += (lo + mid + hi) * dsp.smooth01(t, 0.0, 0.08) * 0.30
    ir /= math.sqrt(float(np.sum(ir ** 2)) / 2.0 + 1e-12)
    return ir.astype(np.float32)


# ------------------------------------------------------------------ moving sources
def retarded_pass(scene, src_fn, p0, p1, t0, t1, extend_s, ref_gain_m=500.0, air=True, lp_order=2):
    """Render a straight-line fly-by with physically delayed, Doppler-shifted arrival.

    The source moves from world point p0 (visible at t0) to p1 (visible at t1), extrapolated
    `extend_s` seconds before and after. `src_fn(te)` returns the mono source signal on the
    *emission* time grid `te`. What the camera hears at time t is the emission at te such that
    t = te + r(te) / c, scaled by 1/r and low-passed by the air (per-block, from r). Returns
    (clip, arrival_time_of_first_sample, pan_per_sample)."""
    te = np.arange(t0 - extend_s, t1 + extend_s, 1.0 / SR)
    u = (te - t0) / (t1 - t0)
    pos = p0[None, :] + (p1 - p0)[None, :] * u[:, None]
    rel = pos - scene.cam[None, :]
    rdist = np.linalg.norm(rel, axis=1)
    t_arr = te + rdist / C_SOUND
    s = np.asarray(src_fn(te), np.float64)
    # heard timeline
    th = np.arange(math.ceil(t_arr[0] * SR), math.floor(t_arr[-1] * SR)) / SR
    te_h = np.interp(th, t_arr, te)
    heard = np.interp(te_h, te, s)
    r_h = np.interp(te_h, te, rdist)
    gain = ref_gain_m / np.maximum(r_h, 30.0)
    heard = heard * gain
    if air:
        fc = np.array([air_cutoff(d) for d in r_h[::2400]])
        fc = np.interp(np.arange(len(r_h)), np.arange(0, len(r_h), 2400), fc)
        heard = dsp.tv_filter(heard.astype(np.float32), fc, 0.6, "low")
        if lp_order > 2:
            heard = dsp.tv_filter(heard, fc * 1.5, 0.6, "low")
    # pan from the heard-time position
    ang = np.arctan2(rel[:, 1], rel[:, 0]) - scene.yaw
    ang = (ang + math.pi) % (2 * math.pi) - math.pi
    sx = 0.5 - 0.5 * np.tan(np.clip(ang, -1.2, 1.2)) / scene.tan_h
    pan = np.clip((np.interp(te_h, te, sx) - 0.5) * 2.2, -1, 1)
    return heard.astype(np.float32), float(th[0]), pan.astype(np.float32)


def place_panned(buf, clip, t0, pan):
    """Add a mono clip with a per-sample pan curve into a circular stereo buffer."""
    a = (pan + 1) * 0.25 * math.pi
    st = np.stack([clip * np.cos(a), clip * np.sin(a)], axis=1).astype(np.float32)
    dsp.place(buf, st, t0)


# ------------------------------------------------------------------ light binaural spatialiser
AZ_MAX_DEG = 55.0            # a source at the frame edge sits 55 deg off axis in the headphone image
ITD_MAX_S = 0.65e-3          # interaural delay at 90 deg
ITD_SPLIT_HZ = 300.0         # the delay (and the shadow) only apply above this: the mono fold stays clean


def azimuth_deg(sx):
    """Screen-x fraction -> virtual azimuth in degrees (+ = right). Off-screen saturates at 1.2 x the edge."""
    return float(np.clip((np.asarray(sx, np.float64) - 0.5) * 2.0, -1.2, 1.2)) * AZ_MAX_DEG if np.ndim(sx) == 0 \
        else np.clip((np.asarray(sx, np.float64) - 0.5) * 2.0, -1.2, 1.2) * AZ_MAX_DEG


def _var_delay(x, d):
    """Delay x by d samples (per-sample array or scalar, fractional ok), circular."""
    n = len(x)
    idx = (np.arange(n) - np.asarray(d, np.float64)) % n
    i0 = np.floor(idx).astype(np.int64); f = idx - i0
    return (x[i0] * (1 - f) + x[(i0 + 1) % n] * f).astype(np.float32)


def binaural(mono, az_deg, r=None, er=True, circular=True):
    """Mono -> stereo for phones / earbuds: ITD (up to 0.65 ms, above 300 Hz only), frequency-dependent ILD
    (head-shadow low-pass and a level drop on the far ear), a gentle power pan, and an optional pattern of
    early reflections off the city (taps 14-80 ms, from both sides, darker), so a source has a position
    without a hard pan. `az_deg` may be per-sample for moving sources. Low frequencies stay common to both
    ears, so summing to mono adds no comb-filter hollowness. `circular` filters over the loop (N-length
    buffers); clips are filtered causally."""
    x = np.asarray(mono, np.float32)
    n = len(x)
    az = np.broadcast_to(np.radians(np.asarray(az_deg, np.float64)), (n,))
    s = np.sin(az)                                           # -1 left .. +1 right
    flt = (lambda fn, v: dsp.circ(fn, v)) if circular else (lambda fn, v: fn(v))
    low = flt(lambda v: dsp.lp(v, ITD_SPLIT_HZ, 2), x)
    high = x - low
    # far-ear delay (left ear is far when the source is right)
    dl = np.maximum(s, 0) * ITD_MAX_S * SR
    dr = np.maximum(-s, 0) * ITD_MAX_S * SR
    hl = _var_delay(high, dl) if np.any(dl > 0) else high
    hr = _var_delay(high, dr) if np.any(dr > 0) else high
    # head shadow on the far ear: low-pass sliding 9 kHz -> 1.6 kHz with |azimuth|, and -0.5 .. -5 dB
    shade_l = np.maximum(s, 0); shade_r = np.maximum(-s, 0)
    if np.any(shade_l > 0.02):
        hl = dsp.tv_filter(hl, 9000.0 - 7400.0 * shade_l ** 0.8, 0.6, "low") if circular is False \
            else dsp.circ(lambda v: dsp.tv_filter(v, np.concatenate([9000.0 - 7400.0 * shade_l ** 0.8] * 2), 0.6, "low"), hl)
        hl = hl * dsp.db(-5.0 * shade_l)
    if np.any(shade_r > 0.02):
        hr = dsp.tv_filter(hr, 9000.0 - 7400.0 * shade_r ** 0.8, 0.6, "low") if circular is False \
            else dsp.circ(lambda v: dsp.tv_filter(v, np.concatenate([9000.0 - 7400.0 * shade_r ** 0.8] * 2), 0.6, "low"), hr)
        hr = hr * dsp.db(-5.0 * shade_r)
    # gentle power pan on top (half strength) for the whole band
    a = (0.55 * s + 1.0) * 0.25 * math.pi
    L = (low + hl) * np.cos(a); R = (low + hr) * np.sin(a)
    out = np.stack([L, R], axis=1).astype(np.float32)
    if er and r is not None:
        out += early_reflections(x, az, r)
    return out


def early_reflections(x, az, r, taps=5):
    """A per-source pattern of facade returns: `taps` delayed, low-passed copies (14-80 ms, -11 .. -20 dB) panned
    mostly to the side opposite the source and a little behind it; circular, so loop buffers stay seamless."""
    n = len(x)
    out = np.zeros((n, 2), np.float32)
    s_mean = float(np.mean(np.sin(az)))
    for k in range(taps):
        d = int(r.uniform(0.014, 0.080) * SR)
        g = dsp.db(r.uniform(-20.0, -11.0)) * (1.0 - 0.35 * k / taps)
        side = -s_mean * r.uniform(0.3, 1.0) + r.normal(0, 0.25)
        a = (np.clip(side, -1, 1) + 1) * 0.25 * math.pi
        y = np.roll(dsp.circ(lambda v: dsp.lp(v, r.uniform(1200.0, 3500.0), 1), x), d) * g
        out[:, 0] += y * math.cos(a); out[:, 1] += y * math.sin(a)
    return out
