"""Low-level DSP for the procedural soundtrack: noise colours, filters (fixed and
block-wise time-varying), envelopes, grains, modal resonators, circular placement
and FFT convolution on the 15 s loop timeline.

Everything here is plain NumPy / SciPy; nothing is sampled or recorded. The loop is
treated as a *circular* timeline of N samples: clips are added modulo N, convolution
is circular (tails wrap into the head) and noise beds are rendered XF samples long
and folded back with an equal-power crossfade so the seam carries no step.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.signal import butter, lfilter, sosfilt, sosfilt_zi

SR = 48000
DUR = 15.0
N = int(SR * DUR)                   # 720000 samples
XF = int(0.150 * SR)                # 150 ms seam crossfade
C_SOUND = 340.0                     # m/s, same constant as src/events.py (SHOCK_SPEED_MPS)
TWO_PI = 2.0 * math.pi


# ------------------------------------------------------------------ time axes
def time_axis(n=N):
    return np.arange(n, dtype=np.float64) / SR


def db(x):
    return 10.0 ** (x / 20.0)


# ------------------------------------------------------------------ noise colours
def white(r, n):
    return r.standard_normal(n).astype(np.float32)


def pink(r, n):
    """Pink noise (Paul Kellet's economy filter), unit-ish RMS."""
    w = r.standard_normal(n)
    b = lfilter([0.049922035, -0.095993537, 0.050612699, -0.004408786],
                [1, -2.494956002, 2.017265875, -0.522189400], w)
    return (b / (np.std(b) + 1e-9)).astype(np.float32)


def brown(r, n, leak=0.9985):
    """Brown-ish noise: leaky integrator over white noise, unit RMS."""
    b = lfilter([1.0], [1.0, -leak], r.standard_normal(n))
    return (b / (np.std(b) + 1e-9)).astype(np.float32)


# ------------------------------------------------------------------ fixed filters
def _sos(kind, f, order):
    f = np.clip(np.asarray(f, np.float64), 10.0, SR * 0.49)
    return butter(order, f, btype=kind, fs=SR, output="sos")


def lp(x, fc, order=2):
    return sosfilt(_sos("low", fc, order), x, axis=0).astype(np.float32)


def hp(x, fc, order=2):
    return sosfilt(_sos("high", fc, order), x, axis=0).astype(np.float32)


def bp(x, lo, hi, order=2):
    return sosfilt(_sos("band", [lo, hi], order), x, axis=0).astype(np.float32)


def resonator_sos(fc, q):
    """Constant-peak-gain band-pass biquad (RBJ) as a 1x6 sos row."""
    w0 = TWO_PI * float(np.clip(fc, 10, SR * 0.45)) / SR
    alpha = math.sin(w0) / (2.0 * q)
    b0, b1, b2 = alpha, 0.0, -alpha
    a0, a1, a2 = 1 + alpha, -2 * math.cos(w0), 1 - alpha
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]])


def resonate(x, fc, q):
    """Narrow band-pass; output normalised so a white input gives ~unit RMS."""
    y = sosfilt(resonator_sos(fc, q), x)
    return (y / (np.std(y) + 1e-9)).astype(np.float32)


def peak_sos(fc, q, gain_db):
    """RBJ peaking EQ as sos row."""
    A = 10 ** (gain_db / 40.0)
    w0 = TWO_PI * fc / SR
    alpha = math.sin(w0) / (2 * q)
    b = [1 + alpha * A, -2 * math.cos(w0), 1 - alpha * A]
    a = [1 + alpha / A, -2 * math.cos(w0), 1 - alpha / A]
    return np.array([[b[0] / a[0], b[1] / a[0], b[2] / a[0], 1.0, a[1] / a[0], a[2] / a[0]]])


def _lp_res_sos(fc, q):
    w0 = TWO_PI * float(np.clip(fc, 10, SR * 0.45)) / SR
    alpha = math.sin(w0) / (2.0 * q)
    cw = math.cos(w0)
    b0 = (1 - cw) / 2; b1 = 1 - cw; b2 = (1 - cw) / 2
    a0 = 1 + alpha; a1 = -2 * cw; a2 = 1 - alpha
    return np.array([[b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]])


def _bp_res_sos(fc, q):
    return resonator_sos(fc, q)


def tv_filter(x, fc, q=0.707, kind="low", block=240):
    """Block-wise time-varying resonant biquad. `fc` is per-sample (or scalar) cutoff in Hz."""
    x = np.asarray(x, np.float32)
    n = len(x)
    fc = np.broadcast_to(np.asarray(fc, np.float64), (n,))
    out = np.empty(n, np.float32)
    make = _lp_res_sos if kind == "low" else _bp_res_sos
    zi = None
    for s in range(0, n, block):
        e = min(n, s + block)
        sos = make(float(fc[(s + e) // 2]), q)
        if zi is None:
            zi = sosfilt_zi(sos) * x[0]
        out[s:e], zi = sosfilt(sos, x[s:e], zi=zi)
    return out


# ------------------------------------------------------------------ envelopes & modulation
def smooth01(t, t0, t1):
    u = np.clip((t - t0) / max(t1 - t0, 1e-9), 0.0, 1.0)
    return u * u * (3 - 2 * u)


def env(n, attack, hold, decay, curve=1.0):
    """Attack / hold / exponential decay clip envelope, length n samples (decay cut at ~-60 dB)."""
    t = time_axis(n)
    a = max(attack, 1e-4)
    e = np.where(t < a, (t / a) ** curve, np.where(t < a + hold, 1.0, np.exp(-(t - a - hold) / max(decay, 1e-4))))
    return e.astype(np.float32)


def clip_len(attack, hold, decay):
    return int(SR * (attack + hold + decay * 7.0)) + 1


def periodic_lfo(r, n, harmonics=8, lo_k=1, slope=1.0, phase=None):
    """Loop-periodic smooth random modulation in [-1, 1]: a sum of sinusoids at k/15 Hz
    (k = lo_k .. lo_k+harmonics-1) with random phases and 1/k^slope amplitudes.
    Being built from whole numbers of cycles per loop, it is exactly continuous at the seam."""
    t = time_axis(n)
    out = np.zeros(n, np.float64)
    ks = np.arange(lo_k, lo_k + harmonics)
    ph = r.uniform(0, TWO_PI, len(ks)) if phase is None else np.full(len(ks), phase)
    for k, p in zip(ks, ph):
        out += np.sin(TWO_PI * k * t / DUR + p) / (k ** slope)
    out /= (np.abs(out).max() + 1e-9)
    return out


def periodic_walk(r, n, knots=24, smooth=2):
    """Loop-periodic random walk in [0, 1]: random knot values on a circle, cosine-interpolated."""
    v = r.uniform(0, 1, knots)
    for _ in range(smooth):
        v = 0.25 * np.roll(v, 1) + 0.5 * v + 0.25 * np.roll(v, -1)
    pos = np.linspace(0, knots, n, endpoint=False)
    i0 = np.floor(pos).astype(int) % knots
    i1 = (i0 + 1) % knots
    f = pos - np.floor(pos)
    f = 0.5 - 0.5 * np.cos(math.pi * f)
    out = v[i0] * (1 - f) + v[i1] * f
    out -= out.min(); out /= (out.max() + 1e-9)
    return out


def flutter(r, n, rate_hz, depth, order=2):
    """Band-limited random amplitude flutter around 1.0 (used for fire roar, prop beat, rotors)."""
    f = lp(white(r, n), rate_hz, order)
    f /= (np.std(f) + 1e-9)
    return (1.0 + depth * np.clip(f, -2.5, 2.5) / 2.5).astype(np.float32)


# ------------------------------------------------------------------ circular timeline helpers
def fold(x, n=N, xf=XF):
    """Fold an (n + xf)-long render back onto the n-sample loop with an equal-power seam crossfade:
    the head is faded in while the natural continuation of the tail is faded out, so index 0
    continues index n-1 exactly."""
    x = np.asarray(x)
    assert len(x) >= n + xf, (len(x), n + xf)
    y = x[:n].copy()
    th = np.linspace(0, math.pi / 2, xf, endpoint=False)
    shape = (xf,) + (1,) * (y.ndim - 1)
    y[:xf] = y[:xf] * np.sin(th).reshape(shape) + x[n:n + xf] * np.cos(th).reshape(shape)
    return y


def circ(fn, x):
    """Apply a causal filter to a loop-length buffer circularly: run it over two copies and keep the
    second, so the filter state at index 0 is the state at the end of the loop (no seam transient)."""
    x = np.asarray(x)
    y = fn(np.concatenate([x, x], axis=0))
    return y[len(x):]


def place(buf, clip, t0, gain=1.0):
    """Add a (short) clip into the circular buffer at time t0 (seconds); wraps modulo the loop."""
    n = len(buf)
    clip = np.asarray(clip)
    i0 = int(round(t0 * SR)) % n
    m = len(clip)
    if m >= n:
        clip = clip[:n]; m = n
    e = i0 + m
    if e <= n:
        buf[i0:e] += clip * gain
    else:
        k = n - i0
        buf[i0:] += clip[:k] * gain
        buf[:m - k] += clip[k:] * gain
    return buf


def circ_conv(x, h, n=N):
    """Circular convolution of x (n or n x 2) with an impulse response h (m or m x 2), length n."""
    x = np.asarray(x, np.float64)
    h = np.asarray(h, np.float64)
    if x.ndim == 1:
        x = x[:, None]
    if h.ndim == 1:
        h = h[:, None]
    nfft = n
    X = np.fft.rfft(x, nfft, axis=0)
    H = np.fft.rfft(h[:n], nfft, axis=0)
    y = np.fft.irfft(X * H, nfft, axis=0)
    return y.astype(np.float32)


def fft_eq(x, curve_fn, n=N):
    """Zero-phase circular EQ: multiply the loop spectrum by curve_fn(freq_hz) (linear gain)."""
    x = np.asarray(x, np.float64)
    X = np.fft.rfft(x, n, axis=0)
    f = np.fft.rfftfreq(n, 1.0 / SR)
    g = np.asarray(curve_fn(f), np.float64)
    if x.ndim == 2:
        g = g[:, None]
    return np.fft.irfft(X * g, n, axis=0).astype(np.float32)


# ------------------------------------------------------------------ stereo
def pan2(mono, p, itd=True):
    """Mono -> stereo at pan p in [-1, 1] (constant power), with a small inter-aural delay so the
    image has a position rather than just a level difference."""
    p = float(np.clip(p, -1, 1))
    a = (p + 1) * 0.25 * math.pi
    L = mono * math.cos(a); R = mono * math.sin(a)
    if itd:
        d = int(round(abs(p) * 0.55e-3 * SR))      # up to ~0.55 ms; circular shift keeps loop buffers seamless
        if d > 0:
            if p > 0:
                L = np.roll(L, d)
            else:
                R = np.roll(R, d)
    return np.stack([L, R], axis=1)


def spread2(mono_l, mono_r, p, width=0.6):
    """Two decorrelated mono renders -> a wide source centred on pan p."""
    a = pan2(mono_l, np.clip(p - width, -1, 1), itd=False)
    b = pan2(mono_r, np.clip(p + width, -1, 1), itd=False)
    return (a + b) * 0.7071


def sx_to_pan(sx):
    """Screen x fraction (0 = left edge, 1 = right edge) -> pan; off-screen positions saturate."""
    return float(np.clip((sx - 0.5) * 2.2, -1, 1))


# ------------------------------------------------------------------ sources
def pulse_train(phase, width=0.08):
    """Narrow periodic Gaussian pulses from a phase signal (cycles). Harmonics roll off like a
    Gaussian, which is what an exhaust / firing pulse does; width in cycles."""
    fr = phase - np.floor(phase)
    d = np.minimum(fr, 1 - fr)
    return np.exp(-0.5 * (d / width) ** 2).astype(np.float32)


def phase_from_freq(f):
    """Integrated phase in cycles from a per-sample frequency array."""
    return np.cumsum(np.asarray(f, np.float64)) / SR


def harmonics(phase, amps, phases=None):
    """Sum of sinusoids at integer multiples of a phase signal (cycles)."""
    out = np.zeros(len(phase), np.float64)
    for k, a in enumerate(amps, start=1):
        ph = 0.0 if phases is None else phases[k - 1]
        out += a * np.sin(TWO_PI * k * phase + ph)
    return out.astype(np.float32)


def modal(freqs, decays, amps, n, r=None, strike_ms=2.0, phases=None):
    """Struck resonator: damped sines excited by a short noise burst (metal, glass, a tube)."""
    t = time_axis(n)
    out = np.zeros(n, np.float64)
    for i, (f, d, a) in enumerate(zip(freqs, decays, amps)):
        ph = 0.0 if phases is None else phases[i]
        out += a * np.sin(TWO_PI * f * t + ph) * np.exp(-t / d)
    if r is not None:
        k = int(strike_ms * 1e-3 * SR)
        strike = r.standard_normal(k) * np.exp(-np.arange(k) / (k * 0.35))
        out[:k] += strike * np.abs(out).max() * 0.5
    return out.astype(np.float32)


def grain_cloud(r, n, source_bank, rate_hz, dur_range, density=None, gain=1.0):
    """Granular cloud: Hann-windowed slices of pre-rendered source streams scattered on the
    circular timeline. `density` (per-sample, >=0) scales the local grain rate."""
    out = np.zeros(n, np.float32)
    total = int(rate_hz * n / SR * 1.5) + 8
    cand = np.sort(r.uniform(0, n, total))
    if density is not None:
        keep = r.uniform(0, 1.5, total) < density[np.minimum(cand.astype(int), n - 1)]
        cand = cand[keep]
    else:
        cand = cand[r.uniform(0, 1.5, total) < 1.0]
    for t0 in cand:
        L = int(r.uniform(*dur_range) * SR)
        src = source_bank[r.integers(len(source_bank))]
        s0 = r.integers(0, len(src) - L - 1)
        g = src[s0:s0 + L] * np.hanning(L).astype(np.float32)
        place(out, g, t0 / SR, gain * r.uniform(0.5, 1.0))
    return out


def poisson_times(r, rate_hz, dur=DUR):
    """Event times of a Poisson process over the loop (seconds)."""
    k = r.poisson(rate_hz * dur)
    return np.sort(r.uniform(0, dur, k))
