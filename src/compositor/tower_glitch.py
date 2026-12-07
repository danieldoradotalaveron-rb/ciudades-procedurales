"""Tower glitch: for a few frames, as its lights fail, the Eiffel Tower is revealed as a digital fake.

Once per loop, motivated by the blackout (src/events.py: the tower's own lights stutter at 7.0 s). The
effect is confined to the tower's pixels and lives entirely inside a 0.5 s window; frames 0 / 449 are
untouched, so the loop stays closed.

Envelope (frames relative to f0 = round(t_s * fps) = 210 at 30 fps):
    f0-6 (6.80 s)  pre-flicker, 1 frame            0.55
    f0-2 (6.93 s)  pre-flicker, 1 frame            0.70
    f0   (7.00 s)  ramp                            0.50
    f0+1 .. f0+4   hold (7.03-7.13 s)              1.00   <- row tear on f0+1, f0+2 (RGB split on f0+1); green bloom
    f0+5 .. f0+7   decay (7.17-7.23 s)             0.60 / 0.30 / 0.10
    f0+9 (7.30 s)  after-flicker, 1 frame          0.45

Mask: the G-buffer material id (normal.a, materials 8 = tower lattice and 20 = tower lamps) read back at
2x and area-downsampled to the art grid -> core = coverage > 0, dilated by 1 art px with that ring at a
third of the weight (the soft edge), then multiplied by the volumetric transmittance so the smoke in
front of the tower's base still hides it.

Digital look on the mask: phosphor green ramp (linear (0.05, 0.25, 0.08) base -> (0.35, 1.0, 0.45)
bright, the rave-laser family), driven by the lattice's own luminance (contrast-stretched) plus the
outlines of the lattice members (edges bright, fills dark = wireframe); horizontal scanlines every 2 art
rows; a stream of 1x2 px 'code' cells falling at 20 px/frame (integer hash, deterministic by frame); on
the two strongest frames a horizontal row tear (6-12 px bands shifted +-2..4 px) with a 1 px RGB split
inside the displaced bands. Blend is mix(original, digital, envelope * mask) in linear light. During
the hold a faint 3-5 px green bloom leaks just outside the mask so the lattice reads as emission.

Runs on the 8-bit art-resolution frame AFTER quantisation / the Matrix post and BEFORE the x2 nearest
upscale and the typography. numpy / cv2, cropped to the tower's bounding box, sRGB <-> linear through
LUTs: ~5 ms per frame inside the window, a dictionary lookup outside it.

Config: scenes/<slug>/scene.json -> tower_glitch {enabled, t_s, strength, pre_flickers}
"""
from __future__ import annotations

import cv2
import numpy as np

TOWER_MATS = (8, 20)          # src/architecture/city.py MATERIALS: "tower", "tower_lamp"
SEED = 1830
LUM = np.array([0.2126, 0.7152, 0.0722], np.float32)

# envelope: frame offset from f0 -> amount; which offsets are pre-flickers / tear / bloom frames
ENVELOPE = {-6: 0.55, -2: 0.70, 0: 0.50, 1: 1.00, 2: 1.00, 3: 1.00, 4: 1.00, 5: 0.60, 6: 0.30, 7: 0.10, 9: 0.45}
PRE_FLICKERS = (-6, -2)
TEAR_FRAMES = (1, 2)
SPLIT_FRAME = 1               # the RGB split lasts one frame
BLOOM_FRAMES = (1, 2, 3, 4)

RAIN_SPEED_PX = 20            # fall speed of the code cells, art px per frame
RAIN_DENSITY = 0.045          # fraction of 1x2 cells that are a stream head
RING_WEIGHT = 0.35            # soft edge: the 1 px dilation ring

# phosphor ramp, linear sRGB
_BLACK = np.array([0.006, 0.030, 0.010], np.float32)
_BASE = np.array([0.05, 0.25, 0.08], np.float32)
_BRIGHT = np.array([0.35, 1.00, 0.45], np.float32)
_CELL = np.array([0.80, 1.00, 0.86], np.float32)        # code cell heads: mint-white (the top of the laser ramp)

_K3 = np.ones((3, 3), np.uint8)


def _lut_to_lin():
    c = np.arange(256, dtype=np.float32) / 255.0
    return np.where(c <= 0.04045, c / 12.92, np.power((c + 0.055) / 1.055, 2.4)).astype(np.float32)


def _lut_to_srgb(n=4096):
    c = (np.arange(n, dtype=np.float32) + 0.5) / n
    s = np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1.0 / 2.4) - 0.055)
    return (np.clip(s, 0, 1) * 255.0 + 0.5).astype(np.uint8)


_TO_LIN = _lut_to_lin()          # uint8 sRGB -> linear float
_TO_SRGB8 = _lut_to_srgb()       # linear [0,1] (4096 steps) -> uint8 sRGB


def _hash01(a, b):
    """Deterministic integer hash of two int arrays -> float32 in [0, 1)."""
    h = (a.astype(np.uint32) * np.uint32(73856093)) ^ (b.astype(np.uint32) * np.uint32(19349663))
    h ^= h >> np.uint32(13)
    h *= np.uint32(0x5BD1E995)
    h ^= h >> np.uint32(15)
    return (h & np.uint32(0xFFFFFF)).astype(np.float32) * np.float32(1.0 / 0x1000000)


def envelope(frame, f0, pre_flickers=True):
    """Amount in [0, 1] for an absolute frame index, 0 outside the window."""
    k = frame - f0
    if k in PRE_FLICKERS and not pre_flickers:
        return 0.0
    return ENVELOPE.get(k, 0.0)


def tower_mask(gb_normal, H, W, vol_T=None):
    """(weight in [0, 1], core uint8) at art resolution from the 2x G-buffer normal/material texture
    (material id in channel 3) and the 2x volumetric transmittance."""
    if gb_normal.ndim == 3:
        a = cv2.extractChannel(np.ascontiguousarray(gb_normal, np.float32), 3)
    else:
        a = np.ascontiguousarray(gb_normal, np.float32)
    m2 = cv2.inRange(a, TOWER_MATS[0] - 0.5, TOWER_MATS[0] + 0.5)
    for mid in TOWER_MATS[1:]:
        m2 = cv2.bitwise_or(m2, cv2.inRange(a, mid - 0.5, mid + 0.5))
    cov = cv2.resize(m2, (W, H), interpolation=cv2.INTER_AREA)      # uint8 coverage (0..255)
    core = (cov > 0).astype(np.uint8)
    bx, by, bw, bh = cv2.boundingRect(core)
    if bw == 0 or bh == 0:
        return None, None, None
    pad = 8
    y0, y1 = max(by - pad, 0), min(by + bh + pad, H)
    x0, x1 = max(bx - pad, 0), min(bx + bw + pad, W)
    core = core[y0:y1, x0:x1]
    ring = cv2.dilate(core, _K3) - core
    w = core.astype(np.float32) + np.float32(RING_WEIGHT) * ring
    if vol_T is not None:
        T = cv2.resize(np.asarray(vol_T, np.float32)[2 * y0:2 * y1, 2 * x0:2 * x1], (x1 - x0, y1 - y0),
                       interpolation=cv2.INTER_AREA)
        w *= np.clip(T, 0.0, 1.0)
    return w, core, (y0, y1, x0, x1)


def _percentiles(x, lo_q, hi_q, bins=512):
    """Cheap percentiles of a non-negative float array via a histogram."""
    top = float(x.max()) + 1e-6
    hist = np.bincount(np.minimum((x * (bins / top)).astype(np.int32), bins - 1), minlength=bins)
    cdf = np.cumsum(hist) / max(x.size, 1)
    lo = float(np.searchsorted(cdf, lo_q)) * top / bins
    hi = float(np.searchsorted(cdf, hi_q) + 1) * top / bins
    return lo, hi


def _digital(crop_lin, core, flat, iy, ix, y0, x0, frame):
    """The 'digital' tower on the listed crop pixels (flat index / iy / ix) = core + ring: linear float32
    (n, 3) and an emission value (n,) per pixel. crop_lin: (n, 3) linear colour of those pixels."""
    f32 = np.float32
    c = np.take(core, flat).astype(f32)
    L = crop_lin @ LUM
    Lc = L[c > 0]
    if Lc.size > 16:
        lo, hi = _percentiles(Lc, 0.08, 0.96)
    else:
        lo, hi = 0.0, 1.0
    Ln = np.clip((L - f32(lo)) * f32(1.0 / max(hi - lo, 1e-4)), 0.0, 1.0)
    Ln *= Ln * (f32(3.0) - f32(2.0) * Ln)                               # contrast stretch
    edge = np.take(core - cv2.erode(core, _K3), flat)                  # outlines of the lattice members
    v = f32(0.12) + f32(0.38) * Ln + f32(0.60) * edge                  # fills dark, edges bright
    v *= c
    v += f32(0.10) * (f32(1.0) - c)                                     # the soft ring stays dim
    v[((iy + y0) & 1) == 1] *= f32(0.45)                                # scanlines on odd screen rows
    np.clip(v, 0.0, 1.0, out=v)
    lo_t = np.clip(v * f32(2.0), 0.0, 1.0)[:, None]
    hi_t = np.clip(v * f32(2.0) - f32(1.0), 0.0, 1.0)[:, None]
    lin = _BLACK + (_BASE - _BLACK) * lo_t
    lin += (_BRIGHT - lin) * hi_t
    # falling code: 1x2 cells, stream heads bright with a 3-cell dimming trail above them
    xa = (ix + x0).astype(np.int32)
    col_off = (_hash01(xa, np.full_like(xa, 7)) * f32(997.0)).astype(np.int32)
    cell = ((iy.astype(np.int32) + y0 + col_off - RAIN_SPEED_PX * frame) >> 1) + 4096
    rain = (_hash01(xa, cell) < RAIN_DENSITY).astype(f32)
    for k, g in ((1, 0.55), (2, 0.30), (3, 0.14)):                     # the head is k cells below this row
        rain = np.maximum(rain, (_hash01(xa, cell + k) < RAIN_DENSITY).astype(f32) * f32(g))
    rain *= c
    lin += (_CELL - lin) * rain[:, None]
    emis = v * f32(0.8)
    emis += rain
    np.clip(emis, 0.0, 1.0, out=emis)
    emis *= c
    return lin, emis


def _tear(dig, wgt, rng, split):
    """Row tear on dense (h, w, ...) planes: 6-12 px bands shifted horizontally by +-2..4 px (about
    half the bands); with `split`, a 1 px RGB split (R right, B left) inside the displaced bands."""
    h = wgt.shape[0]
    y = int(rng.integers(0, 6))
    while y < h:
        bh = int(rng.integers(6, 13))
        if rng.random() < 0.5:
            s = int(rng.integers(2, 5)) * (1 if rng.random() < 0.5 else -1)
            band = np.roll(dig[y:y + bh], s, axis=1)
            if split:
                band[..., 0] = np.roll(band[..., 0], 1, axis=1)
                band[..., 2] = np.roll(band[..., 2], -1, axis=1)
            dig[y:y + bh] = band
            wgt[y:y + bh] = np.roll(wgt[y:y + bh], s, axis=1)
        y += bh
    return dig, wgt


def tower_glitch(img, gbuf, vol_T, t, cfg):
    """img: (H, W, 3) uint8 art frame (after quantisation, before the x2 upscale / text).
    gbuf: the 4 G-buffer readbacks at 2x (material id = gbuf[1][..., 3]). vol_T: 2x transmittance or None.
    t: frame time in seconds. Returns the (possibly) modified uint8 frame; the input is returned unchanged
    outside the window."""
    gc = cfg.get("tower_glitch")
    if not gc or not gc.get("enabled", True):
        return img
    fps = int(cfg["output"]["fps"])
    frame = int(round(t * fps))
    f0 = int(round(float(gc.get("t_s", 7.0)) * fps))
    env = envelope(frame, f0, bool(gc.get("pre_flickers", True))) * float(gc.get("strength", 1.0))
    if env <= 0.0:
        return img
    k = frame - f0
    H, W = img.shape[:2]
    wgt, core, box = tower_mask(gbuf[1], H, W, vol_T)
    if box is None:
        return img
    y0, y1, x0, x1 = box
    h, w = core.shape
    flat = np.flatnonzero(wgt)                                    # core + soft ring, sparse (crop-flat index)
    iy, ix = np.divmod(flat, w)
    crop = np.ascontiguousarray(img[y0:y1, x0:x1])
    crop_flat = crop.reshape(-1, 3)
    src_lin = np.take(_TO_LIN, np.take(crop_flat, flat, axis=0))
    dig, emis = _digital(src_lin, core, flat, iy, ix, y0, x0, frame)
    wsel = np.take(wgt, flat)
    res = img.copy()
    if k in TEAR_FRAMES or k in BLOOM_FRAMES:
        # dense crop path: the tear displaces rows, the bloom leaks outside the mask
        dig_d = np.zeros((h * w, 3), np.float32); dig_d[flat] = dig
        dig_d = dig_d.reshape(h, w, 3)
        wgt_d = wgt.copy()
        if k in TEAR_FRAMES:
            dig_d, wgt_d = _tear(dig_d, wgt_d, np.random.default_rng(SEED + frame), split=(k == SPLIT_FRAME))
        a = (wgt_d * np.float32(env))[..., None]
        crop_lin = np.take(_TO_LIN, crop)
        out = crop_lin + (dig_d - crop_lin) * a
        if k in BLOOM_FRAMES:
            # faint phosphor leak just outside the lattice (3-5 px), additive in linear, very low
            emis_d = np.zeros(h * w, np.float32); emis_d[flat] = emis * wsel
            glow = cv2.GaussianBlur(emis_d.reshape(h, w), (9, 9), 1.8)
            glow *= (1.0 - np.clip(wgt, 0.0, 1.0)) * np.float32(0.11 * env)
            out += _BRIGHT[None, None] * glow[..., None]
        res[y0:y1, x0:x1] = np.take(_TO_SRGB8, np.clip(out * 4096.0, 0, 4095).astype(np.int32))
    else:
        a = (wsel * np.float32(env))[:, None]
        out = src_lin + (dig - src_lin) * a
        crop_flat[flat] = np.take(_TO_SRGB8, np.clip(out * 4096.0, 0, 4095).astype(np.int32))
        res[y0:y1, x0:x1] = crop
    return res
