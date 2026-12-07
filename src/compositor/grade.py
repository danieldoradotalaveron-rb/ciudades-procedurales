"""Colour grading / post-production, applied to the linear HDR frame *before* the pixel-art stage.

Order (all deterministic in the frame time, so the loop seam stays silent):

  1. exposure with a very slow "breathing" drift (one sine over the whole loop, tied to the fires)
  2. halation + bloom: luminance-thresholded, wide, warm-tinted blur so the fires glow into the smoke
  3. filmic tonemap: AgX (default) or Hable; AgX keeps the fire hues from collapsing to yellow-white
  4. display-linear grade: lifted blue-violet blacks, gentle S-curve, split tone, saturation, vignette
  5. optional 1-px chromatic offset restricted to the brightest highlights

Everything here works on (H, W, 3) float32 arrays at the supersampled resolution (540x960).
"""
from __future__ import annotations

import math

import cv2
import numpy as np

LUM = np.array([0.2126, 0.7152, 0.0722], np.float32)
REF_W = 540.0            # HDR frame width the bloom / halation sigmas were authored at

# ----------------------------------------------------------------- tonemaps
# AgX (Troy Sobotka), in the compact form by Benjamin Wrensch / Blender 4: inset matrix, log2 encoding
# over 16.5 stops, 6th-order sigmoid, outset matrix, 2.2 EOTF back to display-linear.
_AGX_IN = np.array([[0.842479062253094, 0.0423282422610123, 0.0423756549057051],
                    [0.0784335999999992, 0.878468636469772, 0.0784336],
                    [0.0792237451477643, 0.0791661274605434, 0.879142973793104]], np.float32)
_AGX_OUT = np.array([[1.19687900512017, -0.0528968517574562, -0.0529716355144438],
                     [-0.0980208811401368, 1.15190312990417, -0.0980434501171241],
                     [-0.0990297440797205, -0.0989611768448433, 1.15107367264116]], np.float32)
_AGX_MIN_EV, _AGX_MAX_EV = -12.47393, 4.026069


_LN2 = float(np.log(2.0))


def _agx_sigmoid(x):
    # 6th-order fit, Horner form, in place (x in [0,1])
    out = np.full_like(x, 15.5)
    for c in (-40.14, 31.96, -6.868, 0.4298, 0.1191, -0.00232):
        out *= x
        out += c
    return out


def _agx_encode(v, look_power):
    """log2 encoding over the AgX range -> sigmoid -> look power; in place on a float32 array."""
    np.maximum(v, 1e-10, out=v)
    cv2.log(v, dst=v)
    v *= 1.0 / (_LN2 * (_AGX_MAX_EV - _AGX_MIN_EV))
    v -= _AGX_MIN_EV / (_AGX_MAX_EV - _AGX_MIN_EV)
    np.clip(v, 0.0, 1.0, out=v)
    v = _agx_sigmoid(v)
    np.clip(v, 0.0, 1.0, out=v)
    if look_power != 1.0:
        cv2.pow(v, look_power, dst=v)
    return v


def _agx_core(rgb, look_sat, look_power):
    v = cv2.transform(rgb, _AGX_IN)                         # inset (3x3), multithreaded
    v = _agx_encode(v, look_power)
    if look_sat != 1.0:
        lum = cv2.transform(v, LUM[None])                   # (H, W)
        v -= lum[..., None]
        v *= look_sat
        v += lum[..., None]
    v = cv2.transform(v, _AGX_OUT)
    np.clip(v, 0.0, 1.0, out=v)
    cv2.pow(v, 2.2, dst=v)
    return v


def tonemap_agx(rgb, look_sat=1.12, look_power=1.06, hue_mix=0.5):
    """Linear scene rgb (>= 0) -> display-linear [0,1].

    Per-channel AgX blended with a ratio-preserving variant (the AgX curve applied to the max channel,
    chromaticity kept) so a fire's orange survives further up the range before the core rolls off
    to near-white."""
    rgb = np.ascontiguousarray(rgb, np.float32)
    per = _agx_core(rgb, look_sat, look_power)
    if hue_mix <= 0:
        return per
    mx = np.maximum(rgb.max(axis=-1), 1e-6)
    grey = _agx_encode(mx.copy(), look_power)
    cv2.pow(grey, 2.2, dst=grey)
    ratio = rgb * (grey / mx)[..., None]
    np.clip(ratio, 0.0, 1.0, out=ratio)
    per *= (1 - hue_mix)
    per += ratio * hue_mix
    return per


def _hable(x):
    a, b, c, d, e, f = 0.22, 0.30, 0.10, 0.20, 0.01, 0.30
    return ((x * (a * x + c * b) + d * e) / (x * (a * x + b) + d * f)) - e / f


def tonemap_hable(rgb, white=6.0):
    """Hable/Uncharted filmic, per-channel blended with a hue-preserving max-ratio version."""
    x = rgb * 1.6
    norm = _hable(np.array(white, np.float32))
    y_ch = _hable(x) / norm
    mx = np.maximum(x.max(axis=-1, keepdims=True), 1e-5)
    y_ratio = x / mx * (_hable(mx) / norm)
    return np.clip(0.35 * y_ch + 0.65 * y_ratio, 0, 1)


TONEMAPS = {"agx": tonemap_agx, "hable": tonemap_hable}


# -------------------------------------------------------------- bloom/halation
def bloom(hdr, g):
    """Return the glow layer to add to `hdr` (linear): wide warm bloom + tighter reddish halation."""
    lum = hdr @ LUM
    thr = g["bloom_threshold"]
    soft = np.clip((lum - thr) / max(thr, 1e-3), 0, None)                 # soft knee above the threshold
    w = soft / np.maximum(lum, 1e-4)
    bright = hdr * w[..., None]
    H, W = hdr.shape[:2]
    # the sigmas were authored on a 540-px-wide HDR frame: keep them a constant fraction of the frame
    # (REF_W) so the glow does not shrink when the internal resolution goes up
    k = W / REF_W
    # wide bloom at quarter resolution (sigma in supersampled px = 4 * sigma_q)
    q = cv2.resize(bright, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    wide = cv2.GaussianBlur(q, (0, 0), g["bloom_sigma_px"] * k / 4.0)
    wide = cv2.resize(wide, (W, H), interpolation=cv2.INTER_LINEAR)
    # halation: tighter, at half resolution, pushed to red-orange like film halation
    h = cv2.resize(bright, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    halo = cv2.GaussianBlur(h, (0, 0), g["halation_sigma_px"] * k / 2.0)
    halo = cv2.resize(halo, (W, H), interpolation=cv2.INTER_LINEAR)
    tint_w = np.array(g["bloom_tint"], np.float32)
    tint_h = np.array(g["halation_tint"], np.float32)
    # approved warm fire bloom, eased 12% so the rave can win by contrast without a new grade
    glow = wide * tint_w * g["bloom_amount"] + halo * tint_h * g["halation_amount"]
    glow *= 0.88
    # tight green halation only: a wide green bloom was veiling the dancers and dogs.
    # saturated colour still out-glows an equal warm highlight, but the spread stays a few pixels.
    gexc = np.maximum(bright[..., 1] - np.maximum(bright[..., 0], bright[..., 2]), 0.0)
    if float(gexc.max()) > 1e-5:
        gh = cv2.resize(gexc, (max(W // 2, 1), max(H // 2, 1)), interpolation=cv2.INTER_AREA)
        gh = cv2.GaussianBlur(gh, (0, 0), g["halation_sigma_px"] * k / 2.0)
        gh = cv2.resize(gh, (W, H), interpolation=cv2.INTER_LINEAR)
        gt = np.array([0.10, 1.0, 0.22], np.float32)
        glow = glow + gh[..., None] * gt * float(g["bloom_amount"]) * 0.40
    return glow


# ----------------------------------------------------------------- the grade
def breathing(t, g, period_s):
    """Very slow exposure drift locked to the loop length (so frame N == frame 0): 1 +- amplitude."""
    if t is None:
        return 1.0
    ph = 2.0 * math.pi * t / period_s
    return 1.0 + g["breathing_amplitude"] * (0.7 * math.sin(ph) + 0.3 * math.sin(2 * ph + 1.1))


def grade(hdr_rgb, g, t=None, period_s=15.0):
    """Linear HDR rgb -> display-linear [0,1] rgb (graded, vignetted). Also returns the highlight mask."""
    x = np.clip(hdr_rgb, 0, None) * (g["exposure"] * breathing(t, g, period_s))
    if g.get("bloom_amount", 0) > 0 or g.get("halation_amount", 0) > 0:
        x = x + bloom(x, g)
    tm = TONEMAPS[g.get("tonemap", "agx")]
    y = np.ascontiguousarray(tm(x), np.float32)
    np.clip(y, 0, 1, out=y)
    lum = cv2.transform(y, LUM[None])
    np.maximum(lum, 1e-5, out=lum)
    # gentle S-curve on luminance only (chromaticity ratios kept, so dark colours do not over-saturate):
    # contrast pivot at 0.18 (power) blended with a smoothstep shoulder/toe
    lc = cv2.pow(lum * (1.0 / 0.18), g["contrast"]) * 0.18
    ls = lc * lc * (3.0 - 2.0 * lc)
    lnew = lc * (1 - g["s_curve"]) + ls * g["s_curve"]
    np.clip(lnew, 0, 1, out=lnew)
    y *= (lnew / lum)[..., None]
    np.clip(y, 0, 1, out=y)
    lum = cv2.transform(y, LUM[None])[..., None]
    # saturation around luminance
    y -= lum
    y *= g["saturation"]
    y += lum
    # split tone: cold shadows, warm highlights (subtle); lifted blacks tinted blue-violet, fading
    # out by mid-grey. Both are per-pixel affine in the colour: y = y * gain(lum) + offset(lum)
    wb = g["warm_bias"]
    lift = g["shadow_lift"]
    tint = np.array(g.get("shadow_tint", [0.45, 0.42, 0.90]), np.float32)
    hi = np.clip(lum * 3, 0, 1)
    lo = 1 - np.clip(lum * 6, 0, 1)
    sh = 1 - np.clip(lum * (1 / 0.25), 0, 1)
    gain = (1 - lift) * (1 + np.array([wb, 0.0, -wb * 1.3], np.float32) * hi)
    offset = (1 - lift) * np.array([-0.4 * wb, -0.2 * wb, 0.8 * wb], np.float32) * lo * 0.2 + lift * tint * sh
    y *= gain
    y += offset
    np.clip(y, 0, 1, out=y)
    return vignette(y, g["vignette"])


_VIGNETTE_CACHE = {}


def vignette(img, amount):
    H, W = img.shape[:2]
    key = (H, W, float(amount))
    v = _VIGNETTE_CACHE.get(key)
    if v is None:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
        v = (1 - amount * np.clip((r - 0.55) / 0.9, 0, 1) ** 1.6).astype(np.float32)[..., None]
        _VIGNETTE_CACHE[key] = v
    return img * v


def chromatic_offset(disp, px, threshold=0.78):
    """Shift R right / B left by `px` pixels where the display value is very bright (highlights only)."""
    if px <= 0:
        return disp
    lum = disp @ LUM
    m = np.clip((lum - threshold) / (1 - threshold), 0, 1)
    if not m.any():
        return disp
    out = disp.copy()
    r = np.roll(disp[..., 0], px, axis=1)
    b = np.roll(disp[..., 2], -px, axis=1)
    out[..., 0] = disp[..., 0] * (1 - m) + r * m
    out[..., 2] = disp[..., 2] * (1 - m) + b * m
    return out
