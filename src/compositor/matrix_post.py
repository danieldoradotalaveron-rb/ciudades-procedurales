"""'Matrix' finish: a restrained cold phosphor-green post pass on the quantised art frame.

Runs AFTER the palette quantisation and BEFORE the x2 nearest upscale / typography (540x960 art grid),
so the scanlines stay crisp pixel rows and the text is untouched. It sits on top of the HDR grade
(grade.py) without fighting it:

  1. shadow tint: the darks and lower midtones are pulled toward a desaturated green-teal (the chroma
     direction of sRGB ~(0.15, 0.30, 0.22)); fire and highlights stay warm, so the complementary split
     becomes orange vs green-black instead of orange vs blue-violet. Luminance is preserved and the
     lift is ~2/255, so the sky stays near-black instead of going grey.
  2. phosphor bloom on the brightest greens only (rave lasers / strobe): a small terminal-like glow.
  3. horizontal scanlines: the last of every `scanline_period` art rows darkened by `scanline_strength`.
  4. digital grain in the darks: deterministic per frame (seed 1830 + frame), ~1/255, periodic in the
     frame count so frame 449 -> 0 is seamless; plus a whisper of flicker on the scanline depth.
  5. a 0.5-LSB ordered (Bayer 4x4) dither before the 8-bit rounding, so the sub-LSB tint on the near
     blacks does not band.

Config: scenes/<slug>/scene.json -> grading.matrix
  {enabled, tint_strength, scanline_strength, scanline_period, green_bloom, grain}
Everything is cv2/numpy on separate (960, 540) float32 planes in [0,1]; a few ms per frame.
"""
from __future__ import annotations

import cv2
import numpy as np

LUM = np.array([0.2126, 0.7152, 0.0722], np.float32)
GRAIN_SEED = 1830

DEFAULTS = {
    "enabled": True,
    "tint_strength": 0.08,     # 0.08 = the shadow chroma moves 32 % toward the green-teal in the deepest darks
    "tint_colour": [0.15, 0.30, 0.22],   # sRGB; only its hue / saturation is used
    "tint_range": 0.42,        # display luminance where the tint has fully faded out (fire / highlights untouched)
    "scanline_strength": 0.045,  # darkening of the scanline rows (multiplicative)
    "scanline_period": 2,      # art rows per scanline (2 = every other row is dark)
    "green_bloom": 0.38,       # phosphor glow amount on saturated bright greens
    "grain": 1.0,              # grain amplitude in 8-bit levels, darks only
}

_LIFT = np.array([0.0, 1.0, 0.55], np.float32) * (2.0 / 255.0)       # green-teal black lift at full weight
_GLOW = np.array([0.45, 1.0, 0.62], np.float32)                      # phosphor green
_BAYER4 = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) + 0.5) / 16.0 - 0.5

_CACHE = {}


def _chroma(colour):
    """(unit chroma direction, saturation = |chroma| / luminance) of an sRGB colour, in gamma space."""
    c = np.asarray(colour, np.float32)
    l = float(c @ LUM)
    d = c - l
    n = float(np.linalg.norm(d))
    if n < 1e-6 or l < 1e-6:
        return np.zeros(3, np.float32), 0.0
    return d / n, n / l


def _static(H, W, period, strength, dither_lsb):
    """Screen-anchored masks that never change: scanline gain (H, 1) and the ordered dither (H, W)."""
    key = (H, W, int(period), float(strength), float(dither_lsb))
    s = _CACHE.get(key)
    if s is None:
        rows = np.ones((H, 1), np.float32)
        if period >= 1 and strength > 0:
            rows[(period - 1)::period] = 1.0 - strength        # last row of every period is the dark one
        dith = np.tile(_BAYER4, (H // 4 + 1, W // 4 + 1))[:H, :W] * dither_lsb
        s = (rows, np.ascontiguousarray(dith, np.float32))
        _CACHE[key] = s
    return s


def _smooth01(x):
    """smoothstep of a [0,1] array, in place."""
    x *= x * (3.0 - 2.0 * x)
    return x


def matrix_post(img, mcfg, t=None, output_cfg=None):
    """img: (H, W, 3) float32 art frame in [0,1] (palette-quantised). Returns float32 in [0,1], already
    snapped to 8-bit steps so the caller's `* 255 + 0.5` rounding is clean. t: frame time in seconds
    (with output_cfg {fps, frames} it selects the per-frame grain seed, periodic in the frame count)."""
    cfg = dict(DEFAULTS)
    if mcfg:
        cfg.update(mcfg)
    if not cfg.get("enabled", True):
        return img
    H, W = img.shape[:2]
    ch = list(cv2.split(np.ascontiguousarray(img, np.float32)))         # three contiguous (H, W) planes
    lum = cv2.transform(img, LUM[None])                                 # (H, W) display luminance (gamma)

    # ---- 1. shadow tint. Luminance is preserved (so the sky cannot grey): only the chroma moves, a
    # fraction m of the way from the pixel's own cast (indigo / blue-violet) toward a desaturated
    # green-teal of the same lightness (the saturation of the reference colour). m = 4 * strength in
    # the deepest darks (0.32 at the default 8 %), fading out by tint_range (smoothstep^2, so it is
    # concentrated in the darks). On top, a tiny lift of green-teal (2/255 in the blackest blacks at
    # the default strength) so the blacks lean green rather than blue.
    ts = float(cfg["tint_strength"])
    if ts > 0:
        rng_l = max(float(cfg["tint_range"]), 1e-3)
        w = 1.0 - np.clip(lum * (1.0 / rng_l), 0.0, 1.0)
        w = _smooth01(w)
        w *= w
        d, sat = _chroma(cfg.get("tint_colour", DEFAULTS["tint_colour"]))
        m = w * min(1.0, 4.0 * ts)
        wl = w * (ts / 0.08)
        for k in range(3):
            tgt = lum * (1.0 + d[k] * sat)                              # lum + target chroma, this channel
            tgt -= ch[k]
            tgt *= m
            ch[k] += tgt
            if _LIFT[k] > 0:
                ch[k] += wl * float(_LIFT[k])

    # ---- 2. phosphor bloom on the saturated bright greens (the only greens in the film: the rave).
    # Only the bounding box of the greens (+ blur radius) is processed.
    gb = float(cfg["green_bloom"])
    if gb > 0:
        g = ch[1]
        gmask = np.maximum(ch[0], ch[2])
        np.subtract(g, gmask, out=gmask)                                # green excess
        gmask -= 0.11
        gmask *= 1.0 / 0.30
        np.clip(gmask, 0.0, 1.0, out=gmask)
        gmask *= np.clip((g - 0.28) * (1.0 / 0.40), 0.0, 1.0)           # ... and bright
        on = gmask > 0.02
        rows_on, cols_on = np.flatnonzero(on.any(axis=1)), np.flatnonzero(on.any(axis=0))
        if len(rows_on):
            pad = 48                                                    # 3 sigma of the wide haze, art px
            y0, y1 = max(int(rows_on[0]) - pad, 0), min(int(rows_on[-1]) + pad + 1, H)
            x0, x1 = max(int(cols_on[0]) - pad, 0), min(int(cols_on[-1]) + pad + 1, W)
            y0 -= y0 & 1; x0 -= x0 & 1                                  # even origin -> clean half-res grid
            roi = (slice(y0, y1), slice(x0, x1))
            h, w_ = y1 - y0, x1 - x0
            gmask *= g                                                  # green energy to spread
            hs = cv2.resize(gmask[roi], (w_ // 2, h // 2), interpolation=cv2.INTER_AREA)
            glow = cv2.GaussianBlur(hs, (0, 0), 2.2)                    # ~4.4 art px
            glow += cv2.GaussianBlur(hs, (0, 0), 7.0) * 0.5             # + a faint wider haze
            glow = cv2.resize(glow, (w_, h), interpolation=cv2.INTER_LINEAR)
            glow *= gb
            for k in range(3):
                ch[k][roi] += glow * float(_GLOW[k])

    # ---- 3/4. scanlines (static, art-grid rows) with a whisper of per-frame flicker; grain in the darks
    sl = float(cfg["scanline_strength"])
    period = int(cfg["scanline_period"])
    grain = float(cfg["grain"])
    rows, dith = _static(H, W, period, sl, 0.5 / 255.0)
    frame = 0
    if t is not None and output_cfg is not None:
        n = int(output_cfg.get("frames", 450))
        frame = int(round(t * float(output_cfg.get("fps", 30)))) % max(n, 1)
    rng = np.random.default_rng(GRAIN_SEED + frame)
    flick = 1.0 + 0.25 * (float(rng.random()) * 2.0 - 1.0)              # scanline depth jitter +-25 %
    if sl > 0 and period >= 1:
        gain = 1.0 - (1.0 - rows) * flick
        for k in range(3):
            ch[k] *= gain
    dark = 1.0 - np.clip(lum * (1.0 / 0.30), 0.0, 1.0)                 # darks only (grain + dither)
    if grain > 0:
        nz = rng.random((H, W), dtype=np.float32)
        nz -= 0.5
        nz *= 2.0 * grain / 255.0
        nz += dith
        nz *= dark
        dith = nz
    else:
        dith = dith * dark

    # ---- 5. ordered 0.5-LSB dither (+ grain) in the darks, snap to 8-bit steps. Outside the darks the
    # palette colours stay pure (the scanline rows only add one darker variant per entry).
    for k in range(3):
        c = ch[k]
        c += dith
        c *= 255.0
        c += 0.5
        np.floor(c, out=c)
        np.clip(c, 0.0, 255.0, out=c)
        c *= 1.0 / 255.0
    return cv2.merge(ch)
