"""Alternative render styles of the art pass (pixel_art.style), all inside the theme: same scene, another hand.

    "pixel_art": {"style": {"kind": "mono", "levels": 5, "ink": [0.02, 0.02, 0.03], "paper": [0.80, 0.78, 0.72],
                            "keep_fire": true}}

    pixel     the designed palette with dither (default, what every scene had)
    smooth    no palette and no dither: the graded, cluster-averaged colour of the art grid
    mono      the quantised image to `levels` tones between ink and paper (keep_fire leaves flames in colour)
    halftone  a dot screen of `cell` art pixels: dot area follows brightness, ink dots on paper (or the reverse with
              "light_dots": true, which suits night scenes), keep_fire as above

Both mono and halftone read brightness between fixed `black` and `white` points (0.015 and 0.30, which suit the night
scenes) through `gamma` (0.8), so the tones spread; fixed values, so nothing flickers. For a darker or lighter scene
measure them once with suggest_levels(key frames) and write them into the look. Pure numpy on the art grid, deterministic, no time dependence (the screen does not crawl).
"""
from __future__ import annotations

import numpy as np

KINDS = ("pixel", "smooth", "mono", "halftone")
_LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def spec(pa: dict) -> dict:
    st = pa.get("style") or {"kind": "pixel"}
    st = {"kind": st} if isinstance(st, str) else dict(st)
    if st.get("kind", "pixel") not in KINDS:
        raise ValueError(f"pixel_art.style: unknown kind {st.get('kind')!r}; known: {list(KINDS)}")
    st.setdefault("kind", "pixel")
    return st


def _fire(cls, c_fire):
    return cls == c_fire


def _luma(img, st):
    """Brightness stretched between fixed black / white points and a gamma (night scenes live low in the range)."""
    b, w = float(st.get("black", 0.015)), float(st.get("white", 0.30))
    L = np.clip((img @ _LUMA - b) / max(w - b, 1e-3), 0, 1)
    return L ** float(st.get("gamma", 0.8))


def mono(img, cls, st, c_fire):
    L = _luma(img, st)
    n = max(2, int(st.get("levels", 5)))
    q = np.round(L * (n - 1)) / (n - 1)
    ink, paper = np.asarray(st.get("ink", (0.02, 0.02, 0.03)), np.float32), np.asarray(st.get("paper", (0.82, 0.80, 0.74)), np.float32)
    out = ink + q[..., None] * (paper - ink)
    if st.get("keep_fire", True):
        f = _fire(cls, c_fire)
        out[f] = img[f]
    return out


def halftone(img, cls, st, c_fire):
    H, W = img.shape[:2]
    k = max(2, int(st.get("cell", 4)))
    L = _luma(img, st)
    light = bool(st.get("light_dots", True))
    ink = np.asarray(st.get("ink", (0.86, 0.84, 0.78) if light else (0.03, 0.03, 0.04)), np.float32)
    paper = np.asarray(st.get("paper", (0.02, 0.02, 0.03) if light else (0.84, 0.82, 0.76)), np.float32)
    gain = float(st.get("gain", 0.9))
    Hc, Wc = (H + k - 1) // k, (W + k - 1) // k
    pad = np.pad(L, ((0, Hc * k - H), (0, Wc * k - W)), mode="edge")
    cell = pad.reshape(Hc, k, Wc, k).mean(axis=(1, 3))
    # fraction of the cell the dot covers; the curve empties the shadows so the screen does not fill the frame
    cov = np.clip((cell ** 2.2) * gain if light else (1.0 - cell) ** 2.2 * gain, 0, 1)
    r = np.sqrt(cov / np.pi) * k                                          # dot radius (art px)
    yy, xx = np.mgrid[0:Hc * k, 0:Wc * k]
    d = np.hypot((yy % k) - (k - 1) / 2, (xx % k) - (k - 1) / 2)
    dot = (d <= np.repeat(np.repeat(r, k, 0), k, 1))[:H, :W]
    out = np.where(dot[..., None], ink, paper).astype(np.float32)
    if st.get("keep_fire", True):
        f = _fire(cls, c_fire)
        out[f] = img[f]
    return out


def suggest_levels(frames, lo_pct: float = 2.0, hi_pct: float = 99.0) -> dict:
    """Fixed `black` / `white` for mono and halftone, measured once on a few representative art-grid frames (the key
    frames, uint8 or float RGB). Write them into the look: the levels stay fixed over the loop, so nothing flickers
    and every frame still renders alone (a per-frame normalisation would do neither)."""
    L = np.concatenate([(np.asarray(f, np.float32) / (255.0 if np.asarray(f).dtype == np.uint8 else 1.0)).reshape(-1, 3) @ _LUMA
                        for f in frames])
    b, w = np.percentile(L, lo_pct), np.percentile(L, hi_pct)
    return {"black": round(float(b), 4), "white": round(float(max(w, b + 0.02)), 4)}
