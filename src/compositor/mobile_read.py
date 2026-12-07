"""Phone readability on the art grid, after quantisation / the Matrix post and before the x2 upscale and type.

Instagram Stories on a 6" phone (arm's length, 4:2:0) mush the mid-grey crowd into the ground and the
tower lattice into the smoke, while the sky and the fire are already doing their job. This pass is a
few small luminance moves on the 540x960 art frame. It does not raise global exposure, does not change
pixel_scale, and does not outline people. Text is composited afterwards, so the glyphs stay crisp;
the scrim that sits under them is ``text.scrim`` (default opacity 0.30).

  1. Midtone unsharp. Luminance only, weight zero in the deepest blacks and in the fire. The negative
     lobe is weaker than the positive one so a figure gains a little edge without a dark stroke.
  2. Tower hold. Materials 8 and 20 (see tower_glitch.TOWER_MATS): the visible iron is pulled slightly
     darker, and the 1 px outer pixel of that mask is pulled further, only where a brighter neighbour
     (smoke) is touching it. Lamps and saturated green stay. No glow, no stroke in the smoke.
  3. Accent hold. Pixels that are already saturated laser-green or hi-vis yellow get a few percent of
     chroma and luma. Near-clipped cores are left alone so the white-hot centre does not shift hue.
  4. Lower third. The brightest ~15 % (torches, phones, headlights) lift a few levels and the darkest
     ground crushes a few, feathered in so there is no seam. Crowd bodies in between become islands.

Config: scenes/<slug>/scene.json -> grading.mobile. ``enabled: false`` returns the frame untouched.
"""
from __future__ import annotations

import cv2
import numpy as np

from src.compositor.tower_glitch import TOWER_MATS

LUM = np.array([0.2126, 0.7152, 0.0722], np.float32)
_K3 = np.ones((3, 3), np.uint8)


def _core_mask(normal, H, W, mats):
    """Art-resolution uint8 mask (1 = any coverage) for material ids in the 2x normal buffer."""
    if normal is None:
        return None
    if normal.ndim == 3:
        a = cv2.extractChannel(np.ascontiguousarray(normal, np.float32), 3)
    else:
        a = np.ascontiguousarray(normal, np.float32)
    m2 = cv2.inRange(a, float(mats[0]) - 0.5, float(mats[0]) + 0.5)
    for mid in mats[1:]:
        m2 = cv2.bitwise_or(m2, cv2.inRange(a, float(mid) - 0.5, float(mid) + 0.5))
    cov = cv2.resize(m2, (W, H), interpolation=cv2.INTER_AREA)
    return (cov > 0).astype(np.uint8)

DEFAULTS = {
    "enabled": True,
    "unsharp_amount": 0.12,     # 8-14 % of the midtone high-pass
    "unsharp_sigma": 2.0,       # art px; one step wider than a dither speck, narrower than a group
    "unsharp_deadzone": 3.5,    # 8-bit levels ignored, so palette dither is not sharpened
    "unsharp_negative": 0.40,   # negative lobe vs the positive one (keeps figures from gaining an outline)
    "midtone_black": 22.0,      # luma at which the weight is still zero (sky)
    "midtone_lo": 40.0,         # full weight from here
    "midtone_hi": 132.0,        # full weight until here
    "midtone_white": 186.0,     # weight back to zero (fire cores)
    "tower_interior": 0.12,     # fractional luma pull on the iron inside the silhouette
    "tower_rim": 12.0,          # extra 8-bit levels on the 1 px outer pixel of the mask
    "tower_t_min": 0.30,        # transmittance below this is smoke in front of the iron; skip it
    "accent": 0.07,             # chroma and luma on greens / hi-vis that are already saturated
    "accent_clip": 242.0,       # max channel above this is a blown core; do not push it
    "crowd_y0": 0.66,           # start of the lower band, fraction of the art height
    "crowd_feather": 56.0,      # art px of fade above y0, so the band has no edge
    "crowd_lift": 6.0,          # levels added to the brightest ~15 % of that band
    "crowd_crush": 7.0,         # levels removed from the darkest ground in that band
    "crowd_bright_q": 85.0,     # percentile; above this is the torch / phone population
    "crowd_dark_q": 18.0,
    "crowd_soft": 10.0,         # levels of shoulder around those percentiles
    "crowd_lift_max": 176.0,    # do not lift fire cores that happen to sit in the band
}


def _cfg(cfg):
    g = (cfg or {}).get("grading") or {}
    m = g.get("mobile")
    if not m or not m.get("enabled", True):
        return None
    out = dict(DEFAULTS)
    out.update(m)
    return out if out.get("enabled", True) else None


def _smooth01(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _mid_weight(lum, c):
    black, lo = float(c["midtone_black"]), float(c["midtone_lo"])
    hi, white = float(c["midtone_hi"]), float(c["midtone_white"])
    rise = _smooth01((lum - black) / max(lo - black, 1.0))
    fall = _smooth01((white - lum) / max(white - hi, 1.0))
    return rise * fall


def _green_mask(rgb, lum, clip_at):
    """Saturated laser green that is not a white-hot core and not a teal shadow."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    return (g > 78.0) & (g > r + 24.0) & (g > b + 16.0) & ((g - np.maximum(r, b)) > 28.0) & (sat > 0.35) & (mx < clip_at) & (lum < 230.0)


def _yellow_mask(rgb, clip_at):
    """Hi-vis yellow (R and G close, B very low). Orange fire fails the R-vs-G test."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    sat = (mx - mn) / np.maximum(mx, 1.0)
    return (r > 165.0) & (g > 145.0) & (b < 42.0) & (g > r * 0.84) & ((r - g) < 30.0) & ((g - b) > 100.0) & (sat > 0.55) & (mx < clip_at)


def _transmittance(vol_T, H, W):
    if vol_T is None:
        return None
    T = np.asarray(vol_T, np.float32)
    if T.ndim == 3:
        T = T[..., 0]
    if T.shape[:2] != (H, W):
        T = cv2.resize(T, (W, H), interpolation=cv2.INTER_AREA)
    return T


def _tower_hold(lum, rgb, normal, vol_T, c):
    """Darken the visible lattice and its 1 px rim. Returns a new luminance plane."""
    H, W = lum.shape
    if normal is None:
        return lum
    core = _core_mask(normal, H, W, TOWER_MATS)
    if core is None or int(np.count_nonzero(core)) < 24:
        return lum
    T = _transmittance(vol_T, H, W)
    if T is None:
        vis = np.ones((H, W), np.float32)
    else:
        tmin = float(c["tower_t_min"])
        vis = _smooth01((T - tmin) / 0.45).astype(np.float32)
    body = core > 0
    lamps = body & (lum >= 140.0)
    green = _green_mask(rgb, lum, float(c["accent_clip"]))
    iron = body & ~lamps & ~green
    if int(np.count_nonzero(iron)) < 16:
        return lum
    interior = cv2.erode(iron.astype(np.uint8), _K3) > 0
    # brighter neighbour = smoke (or a lit facade) touching this pixel; sky is darker and is left alone
    brighter = cv2.dilate(lum, _K3) > (lum + 6.0)
    edge = iron & ~interior & brighter
    out = lum.copy()
    amt = float(c["tower_interior"])
    m = interior & (out > 16.0) & (out < 110.0) & (vis > 0.02)
    if np.any(m):
        out[m] *= (1.0 - amt * vis[m])
    rim = float(c["tower_rim"])
    e = edge & (out > 12.0) & (out < 120.0) & (vis > 0.02)
    if np.any(e):
        out[e] -= rim * vis[e]
    np.maximum(out, 0.0, out=out)
    return out


def _unsharp(lum, c):
    w = _mid_weight(lum, c)
    blur = cv2.GaussianBlur(lum, (0, 0), float(c["unsharp_sigma"]))
    d = lum - blur
    dead = float(c["unsharp_deadzone"])
    d = np.sign(d) * np.maximum(np.abs(d) - dead, 0.0)
    neg = float(c["unsharp_negative"])
    d = np.where(d >= 0.0, d, d * neg)
    return lum + float(c["unsharp_amount"]) * w * d


def _crowd(lum, rgb, c):
    """Feathered lift of the bright lower band and crush of its dark ground. Luminance plane in, out."""
    H = lum.shape[0]
    y0 = int(round(H * float(c["crowd_y0"])))
    y0 = min(max(y0, 1), H - 2)
    feather = float(c["crowd_feather"])
    yy = np.arange(H, dtype=np.float32)[:, None]
    spatial = _smooth01((yy - (y0 - feather)) / max(feather, 1.0))
    band = lum[y0:]
    hi_q = float(np.percentile(band, float(c["crowd_bright_q"])))
    lo_q = float(np.percentile(band, float(c["crowd_dark_q"])))
    soft = max(float(c["crowd_soft"]), 1.0)
    t_hi = _smooth01((lum - (hi_q - soft)) / (2.0 * soft))
    t_lo = _smooth01(((lo_q + soft) - lum) / (2.0 * soft))
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    greenish = (g > r + 14.0) & (g > b + 6.0)
    # hi-vis is the accent pass; a second lift here would push the vest past one step
    hivis = _yellow_mask(rgb, 255.0)
    lift_max = float(c["crowd_lift_max"])
    lift = spatial * float(c["crowd_lift"]) * t_hi * (lum < lift_max) * ~greenish * ~hivis
    crush = spatial * float(c["crowd_crush"]) * t_lo * (lum > 8.0) * ~greenish
    return lum + lift - crush


def _accent(rgb, c):
    lum = rgb @ LUM
    clip_at = float(c["accent_clip"])
    mask = _green_mask(rgb, lum, clip_at) | _yellow_mask(rgb, clip_at)
    if not np.any(mask):
        return rgb
    mx = rgb.max(axis=-1)
    room = (clip_at - mx) / np.maximum(mx, 1.0)
    gain = np.clip(room, 0.0, float(c["accent"]))
    gain = np.where(mask, gain, 0.0).astype(np.float32)
    chroma = rgb - lum[..., None]
    return lum[..., None] * (1.0 + gain[..., None]) + chroma * (1.0 + gain[..., None])


def mobile_read(img, gbuf, vol_T, cfg):
    """``img`` is the uint8 art frame (H, W, 3) RGB. ``gbuf[1]`` is the 2x normal buffer (material id in
    channel 3). ``vol_T`` is the volumetric transmittance at render resolution, or None.

    Returns uint8 RGB. When the pass is off, the same array is returned.
    """
    c = _cfg(cfg)
    if c is None or img is None or img.ndim != 3 or img.shape[2] != 3:
        return img
    rgb = np.ascontiguousarray(img, np.float32)
    lum = rgb @ LUM
    lum = _unsharp(lum, c)
    normal = None if not gbuf or len(gbuf) < 2 else gbuf[1]
    lum = _tower_hold(lum, rgb, normal, vol_T, c)
    lum = _crowd(lum, rgb, c)
    scale = lum / np.maximum(rgb @ LUM, 1.0)
    np.clip(scale, 0.78, 1.22, out=scale)
    out = rgb * scale[..., None]
    out = _accent(out, c)
    np.clip(out, 0.0, 255.0, out=out)
    return (out + 0.5).astype(np.uint8)
