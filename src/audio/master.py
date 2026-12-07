"""Mastering and metering: night-air high shelf, slow stereo width, a touch of tape-like
saturation, a transparent look-ahead limiter, BS.1770 integrated loudness and 4x
oversampled true peak. All linear stages are circular (FFT) so the loop seam is exact;
the non-linear stages run on three concatenated copies and keep the middle one.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import lfilter, resample_poly

from . import dsp
from .dsp import SR, N, db


# ------------------------------------------------------------------ metering (ITU-R BS.1770-4)
_K1_B = [1.53512485958697, -2.69169618940638, 1.19839281085285]
_K1_A = [1.0, -1.69065929318241, 0.73248077421585]
_K2_B = [1.0, -2.0, 1.0]
_K2_A = [1.0, -1.99004745483398, 0.99007225036621]


def k_weight(x):
    y = lfilter(_K1_B, _K1_A, x, axis=0)
    return lfilter(_K2_B, _K2_A, y, axis=0)


def integrated_lufs(x):
    """Gated integrated loudness (LUFS) of a stereo float array at 48 kHz."""
    y = k_weight(np.asarray(x, np.float64))
    blk = int(0.4 * SR); hop = int(0.1 * SR)
    starts = np.arange(0, len(y) - blk + 1, hop)
    z = np.array([np.mean(y[s:s + blk] ** 2, axis=0).sum() for s in starts])
    lk = -0.691 + 10 * np.log10(z + 1e-20)
    m = lk > -70.0
    if not m.any():
        return -math.inf
    rel = -0.691 + 10 * np.log10(np.mean(z[m])) - 10.0
    m2 = m & (lk > rel)
    return float(-0.691 + 10 * np.log10(np.mean(z[m2]) + 1e-20))


def short_term_lufs(x, hop_s=0.1):
    """3 s short-term loudness track (LUFS) for the previews."""
    y = k_weight(np.asarray(x, np.float64))
    blk = int(3.0 * SR); hop = int(hop_s * SR)
    y2 = np.concatenate([y[-blk // 2:], y, y[:blk // 2]])      # circular
    starts = np.arange(0, len(y2) - blk + 1, hop)
    z = np.array([np.mean(y2[s:s + blk] ** 2, axis=0).sum() for s in starts])
    return starts / SR, -0.691 + 10 * np.log10(z + 1e-20)      # window centres


def true_peak_dbtp(x):
    up = resample_poly(np.asarray(x, np.float64), 4, 1, axis=0)
    return float(20 * np.log10(np.abs(up).max() + 1e-20))


# ------------------------------------------------------------------ processing
def night_air_eq(x):
    """Gentle high shelf: -1 dB at 6 kHz, -4.5 dB at 9 kHz, -9 dB at 14 kHz; DC / sub-rumble
    removed below 18 Hz. Zero-phase and circular."""
    def curve(f):
        shelf = 1.0 - 0.72 * dsp.smooth01(np.log2(np.maximum(f, 1.0)), math.log2(5500.0), math.log2(16000.0))
        hpf = dsp.smooth01(f, 14.0, 24.0)
        return shelf * hpf
    return dsp.fft_eq(x, curve)


def slow_width(x, r):
    """Mid/side width that drifts between 0.85 and 1.25 over the loop (periodic)."""
    n = len(x)
    w = 1.05 + 0.2 * dsp.periodic_lfo(r, n, harmonics=3, lo_k=1, slope=1.0)
    mid = (x[:, 0] + x[:, 1]) * 0.5; side = (x[:, 0] - x[:, 1]) * 0.5
    side = side * w
    return np.stack([mid + side, mid - side], axis=1).astype(np.float32)


def tape(x, drive=1.35):
    """Very subtle tape-like saturation: soft tanh with a little even-order asymmetry, gain
    compensated so quiet passages are untouched."""
    y = np.tanh(drive * x) / drive
    y = y + 0.015 * (x ** 2 - np.mean(x ** 2, axis=0, keepdims=True))
    return y.astype(np.float32)


def _release(g, alpha):
    """Instant attack / exponential release on a gain curve (g[i] <= input everywhere)."""
    out = np.empty_like(g)
    prev = 1.0
    for i in range(len(g)):
        v = 1.0 - (1.0 - prev) * alpha
        if g[i] < v:
            v = g[i]
        out[i] = v
        prev = v
    return out


def limiter(x, ceiling_db=-1.2, lookahead_ms=5.0, release_ms=220.0):
    """Transparent true-peak look-ahead limiter, run circularly (two copies, second kept).

    Gain = min(1, ceiling / 4x-oversampled peak), held over +-lookahead, exponential release,
    then triangular smoothing narrower than the hold window, so the gain at every peak is still
    at or below what that peak needs."""
    ceil = db(ceiling_db)
    n = len(x)
    x2 = np.concatenate([x, x], axis=0).astype(np.float64)
    up = resample_poly(x2, 4, 1, axis=0)
    pk = np.abs(up).max(axis=1)
    pk = np.maximum.reduce([pk[k::4][:len(x2)] for k in range(4)])
    g = np.minimum(1.0, ceil / np.maximum(pk, 1e-9))
    W = int(lookahead_ms * 1e-3 * SR)
    g = minimum_filter1d(g, size=2 * W + 1, mode="wrap")
    g = _release(g, math.exp(-1.0 / (release_ms * 1e-3 * SR)))
    g = uniform_filter1d(g, size=W, mode="wrap")
    g = uniform_filter1d(g, size=W, mode="wrap")
    y = x2 * g[:, None]
    return y[n:].astype(np.float32), float(g.min())


# ------------------------------------------------------------------ mobile-first stage
def bass_harmonics(x, lo=40.0, hi=200.0, band=(250.0, 800.0), amount_db=-9.0):
    """Psychoacoustic bass: the kick / bass fundamentals (40-200 Hz) are waveshaped into their 2nd and 3rd
    harmonics and only the 250-800 Hz product is added back - a phone speaker (which starts at ~250 Hz)
    then still carries the beat, while on headphones the fundamentals are untouched and the addition is
    small (`amount_db` relative to the band's own level)."""
    sub = dsp.circ(lambda v: dsp.lp(dsp.hp(v, lo, 2), hi, 2), x)
    s = sub / (np.sqrt(np.mean(sub ** 2)) + 1e-9)
    h2 = s * np.abs(s)                       # even: 2nd harmonic
    h3 = s ** 3                              # odd: 3rd harmonic
    harm = dsp.circ(lambda v: dsp.lp(dsp.hp(v, band[0], 4), band[1], 2), (0.6 * h2 + 0.4 * h3).astype(np.float32))
    harm *= np.sqrt(np.mean(sub ** 2)) / (np.sqrt(np.mean(harm ** 2)) + 1e-9)
    return (x + harm * db(amount_db)).astype(np.float32)


def presence_eq(x, f0=2500.0, gain_db=1.5, width_oct=1.4):
    """Gentle zero-phase bell around 1.5-4 kHz so the musical elements read on a small speaker."""
    def curve(f):
        lf = np.log2(np.maximum(f, 1.0) / f0)
        return 1.0 + (db(gain_db) - 1.0) * np.exp(-0.5 * (lf / (width_oct / 2.355)) ** 2)
    return dsp.fft_eq(x, curve)


def multiband_glue(x, edges=(250.0, 3000.0), ratio=1.5, max_gr_db=3.0, attack_s=0.03, release_s=0.35):
    """Light three-band glue: slow RMS-detected downward compression (1.5:1, never more than `max_gr_db`)
    on each band, threshold at the band's own median level + 6 dB. The blast / thunder peaks keep their
    dynamics (3 dB at most); the quiet elements (siren, melody) end up relatively closer to the surface
    once the master re-normalises to the loudness target. Circular (runs on two copies)."""
    lo = dsp.circ(lambda v: dsp.lp(v, edges[0], 2), x)
    hi = dsp.circ(lambda v: dsp.hp(v, edges[1], 2), x)
    mid = x - lo - hi
    out = np.zeros_like(x)
    w = int(0.05 * SR)
    for b in (lo, mid, hi):
        p = np.mean(b ** 2, axis=1)
        p = np.convolve(np.concatenate([p, p]), np.ones(w) / w, mode="same")[len(p):]
        lvl = 10 * np.log10(p + 1e-12)
        thr = np.median(lvl) + 6.0
        gr = np.clip((lvl - thr) * (1 - 1 / ratio), 0.0, max_gr_db)
        # smooth the gain reduction: fast attack, slow release (first-order at a 1 ms hop, on two copies)
        hop = SR // 1000
        g = np.concatenate([gr, gr])[::hop]; sm = np.zeros_like(g)
        aa = math.exp(-hop / (attack_s * SR)); ar = math.exp(-hop / (release_s * SR))
        for i in range(1, len(g)):
            c = aa if g[i] > sm[i - 1] else ar
            sm[i] = c * sm[i - 1] + (1 - c) * g[i]
        sm = sm[len(g) // 2:]
        gain = db(-np.interp(np.arange(len(gr)), np.arange(len(sm)) * hop, sm))
        out += b * gain[:, None]
    return out.astype(np.float32)


def mobile_stage(x):
    return multiband_glue(presence_eq(bass_harmonics(x)))


def master(x, r, target_lufs=-16.0, ceiling_dbtp=-1.0, mobile=True):
    """EQ -> mobile stage (bass harmonics, presence, light glue) -> width -> loudness gain -> tape ->
    limiter, iterated so the result lands on the targets."""
    y = night_air_eq(x)
    if mobile:
        y = mobile_stage(y)
    y = slow_width(y, r)
    y = y - y.mean(axis=0, keepdims=True)
    gain = db(target_lufs - integrated_lufs(y))
    report = {}
    for it in range(5):
        z = tape(y * gain)
        z, gmin = limiter(z, ceiling_db=ceiling_dbtp - 0.25)
        lufs = integrated_lufs(z)
        tp = true_peak_dbtp(z)
        report = {"lufs": lufs, "true_peak_dbtp": tp, "limiter_min_gain_db": 20 * math.log10(gmin + 1e-9), "pre_gain_db": 20 * math.log10(gain)}
        if abs(lufs - target_lufs) < 0.15 and tp <= ceiling_dbtp:
            break
        gain *= db(target_lufs - lufs)
    return z, report
