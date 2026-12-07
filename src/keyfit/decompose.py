"""K1, first part: split a key silhouette into blobs and describe them by SHAPE only (no ML, no engine, no places).

Input: bool mask (H, W), True = black = silhouette (``src.scene.keys.load_key``).
Output: ``Blob`` records with explainable features, ranked labels, a text summary and a debug overlay.

Pipeline
--------
1. Cleanup: a morphological close with a square kernel of ~0.4 % of the long side (odd, >= 3) bridges thin gaps;
   connected components (8-neighbourhood) of the closed mask smaller than ``min_area_frac`` of the frame (default
   0.05 %) are dropped as noise. A blob's mask is the closed component AND the original mask, so blob areas never
   exceed the key's black area. Blobs are sorted by area (desc), ties by (x0, y0): deterministic.
2. Horizon (when ``horizon_y`` is None): for each column take the run of black that starts at the bottom row; where
   at least 25 % of the columns have such a run, the horizon is the median of the run tops (the typical height of the
   ground mass's upper envelope; towers do not move a median). Otherwise the default is mid-frame (H / 2).
3. Features per blob: bbox (x0, y0, x1, y1; x1/y1 exclusive), centroid, area_frac, aspect (h / w), rel_height,
   rel_width, fill (area / bbox area), solidity (area / convex hull area), holes (count, min 0.02 % of the frame) and
   hole_frac (hole area / bbox area), taper (mean width of the top fifth / mean width of the bottom fifth),
   peaks (prominent maxima of the top skyline, prominence >= 3 % of H), anchored_ground (bottom within 3 % of H of the
   bottom edge, or within 4 % of H of the horizon), touches_top (top within 2 % of H of the top edge), floating_sky
   (not anchored to the ground and centroid in the upper 45 %), horizon_dist ((centroid_y - horizon) / H, negative =
   above), text_overlap (fraction of the blob inside the text mask).
4. ``classify`` scores each label in [0, 1] with ramp(x, a, b) = clip((x - a) / (b - a), 0, 1). Labels with score
   >= 0.15 are returned, best first (the best is always returned):
   - tower_or_column: ramp(aspect, 1.5, 4) * (0.5 + 0.5 ramp(rel_height, 0.1, 0.4)) * (1 if anchored_ground else 0.4)
     * (1 - ramp(rel_width, 0.2, 0.4)).
   - mass_low_wide: ramp(rel_width, 0.2, 0.5) * (1 - ramp(aspect, 0.6, 1.2)) * (1 if anchored_ground else 0.3)
     * ramp(centroid_y / H, 0.4, 0.65) * (1 - ramp(peaks, 2, 4)).
   - ground_mass_group: anchored ground * ramp(peaks, 2, 5) * ramp(rel_width, 0.2, 0.5).
   - sky_plume_or_blast: not anchored to the ground: position factor (1 floating_sky, 0.6 touches_top, else 0.2)
     * ramp(area_frac, 0.005, 0.03); anchored: 0.8 * ramp(taper, 1, 1.6) * ramp(rel_height, 0.25, 0.5), i.e. a plume
     that widens upward from the ground.
   - band_horizon: ramp(rel_width, 0.5, 0.8) * (1 - ramp(rel_height, 0.1, 0.25)) * (1 - ramp(|horizon_dist|, 0.05, 0.15)).
   - ring_or_gap: ramp(hole_frac, 0.03, 0.2) if the blob has at least one hole, else 0.
   - scatter: (1 - ramp(area_frac, 0.002, 0.012)) * (1 - ramp(rel_height, 0.1, 0.2)).
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

LABELS = (
    "tower_or_column",
    "mass_low_wide",
    "ground_mass_group",
    "sky_plume_or_blast",
    "band_horizon",
    "ring_or_gap",
    "scatter",
)
LABEL_COLOURS = {
    "tower_or_column": (230, 80, 60),
    "mass_low_wide": (60, 150, 230),
    "ground_mass_group": (60, 200, 140),
    "sky_plume_or_blast": (240, 190, 40),
    "band_horizon": (170, 90, 220),
    "ring_or_gap": (240, 120, 200),
    "scatter": (150, 150, 150),
}
MIN_SCORE = 0.15


@dataclass
class Blob:
    index: int
    bbox: tuple[int, int, int, int]  # x0, y0, x1, y1 (exclusive)
    centroid: tuple[float, float]  # x, y in px
    area: int
    area_frac: float
    aspect: float
    rel_height: float
    rel_width: float
    fill: float
    solidity: float
    holes: int
    hole_frac: float
    taper: float
    peaks: int
    anchored_ground: bool
    touches_top: bool
    floating_sky: bool
    horizon_y: float
    horizon_dist: float
    text_overlap: float
    frame: tuple[int, int]  # H, W
    mask: np.ndarray = field(repr=False, compare=False, default=None)  # bool crop of the bbox
    role: str = ""  # "" for a plain blob; "mass" / "tower" for the parts ``split_by_peaks`` makes
    parent: int = -1  # index of the blob a split part comes from


def _ramp(x: float, a: float, b: float) -> float:
    return float(min(1.0, max(0.0, (x - a) / (b - a))))


def estimate_horizon(mask: np.ndarray) -> float:
    """Median top of the bottom-anchored black runs per column; mid-frame if < 25 % of columns have one."""
    h, w = mask.shape
    tops = []
    for x in range(w):
        col = mask[:, x]
        if not col[-1]:
            continue
        white = np.flatnonzero(~col)
        tops.append(0 if white.size == 0 else int(white[-1]) + 1)
    if len(tops) >= 0.25 * w:
        return float(np.median(tops))
    return h / 2.0


def _skyline_peaks(m: np.ndarray, prominence_px: float) -> int:
    """Number of local maxima of the smoothed top skyline that rise >= prominence_px above the valley before them."""
    h, w = m.shape
    cols = m.any(axis=0)
    height = np.where(cols, h - m.argmax(axis=0), 0).astype(np.float64)  # taller = larger
    k = max(1, w // 60)
    sm = np.convolve(np.pad(height, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
    peaks = 0
    valley = sm[0]
    peak = sm[0]
    rising = False
    for v in sm[1:]:
        if v > peak:
            peak = v
            rising = True
        elif v < peak - prominence_px and rising and peak - valley >= prominence_px:
            peaks += 1
            rising = False
            valley = v
            peak = v
        elif not rising:
            valley = min(valley, v)
            peak = max(v, valley) if v <= peak else v
    if rising and peak - valley >= prominence_px:
        peaks += 1
    return peaks


def decompose(
    key_mask: np.ndarray,
    *,
    text_mask: np.ndarray | None = None,
    horizon_y: float | None = None,
    min_area_frac: float = 0.0005,
    split: bool = False,
) -> list[Blob]:
    """Blobs of a key silhouette. ``split=True`` (the key-fit option) also splits every grounded mass whose skyline has
    a prominent peak into a mass blob and its towers (``split_by_peaks``); the default output is unchanged."""
    import cv2

    m = np.asarray(key_mask).astype(bool)
    h, w = m.shape
    frame_area = h * w
    k = max(3, int(round(0.004 * max(h, w))))
    k += 1 - k % 2
    closed = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
    hz = float(horizon_y) if horizon_y is not None else estimate_horizon(m)
    tm = None if text_mask is None else np.asarray(text_mask).astype(bool)

    raw = []
    for i in range(1, n):
        x0, y0, bw, bh, _ = stats[i]
        comp = lab[y0 : y0 + bh, x0 : x0 + bw] == i
        orig = m[y0 : y0 + bh, x0 : x0 + bw] & comp
        area = int(orig.sum())
        if area < max(1, min_area_frac * frame_area):
            continue
        raw.append((area, int(x0), int(y0), int(bw), int(bh), comp, orig))
    raw.sort(key=lambda r: (-r[0], r[1], r[2]))

    blobs: list[Blob] = []
    for idx, (area, x0, y0, bw, bh, comp, orig) in enumerate(raw):
        blobs.append(_build_blob(idx, x0, y0, comp, orig, (h, w), hz, tm))
    if split:
        parts: list[Blob] = []
        for b in blobs:
            parts += split_by_peaks(b) if b.anchored_ground and b.peaks >= 1 and b.rel_width >= 0.2 else [b]
        parts.sort(key=lambda b: (-b.area, b.bbox[0], b.bbox[1]))
        for i, b in enumerate(parts):
            b.index = i
        blobs = parts
    return blobs


def _prominent_peaks(v: np.ndarray, prominence: float) -> list[int]:
    """Indices of the local maxima of ``v`` whose prominence (drop to the higher of the two saddles, the edge counting
    as a saddle) is >= ``prominence``. A plateau counts once, at its middle. Deterministic, O(n^2) worst case."""
    n = len(v)
    cand = []
    i = 0
    while i < n:
        j = i
        while j + 1 < n and v[j + 1] == v[i]:
            j += 1
        left = v[i - 1] if i > 0 else -np.inf
        right = v[j + 1] if j + 1 < n else -np.inf
        if v[i] > left and v[i] > right:
            cand.append((i + j) // 2)
        i = j + 1
    out = []
    for c in cand:
        lo = c
        while lo > 0 and v[lo - 1] <= v[c]:
            lo -= 1
        hi = c
        while hi < n - 1 and v[hi + 1] <= v[c]:
            hi += 1
        lmin = v[lo:c + 1].min() if lo < c or lo > 0 else v[c]
        rmin = v[c:hi + 1].min() if hi > c or hi < n - 1 else v[c]
        left_base = lmin if lo > 0 else -np.inf       # reached the edge: no saddle on that side
        right_base = rmin if hi < n - 1 else -np.inf
        base = max(left_base, right_base)
        if base == -np.inf:
            base = float(v.min())
        if v[c] - base >= prominence:
            out.append(c)
    return out


def _opening_1d(v: np.ndarray, k: int) -> np.ndarray:
    """Grey opening of a 1-D profile with a flat window of k samples: removes the peaks narrower than k."""
    k = max(1, int(k))
    pad = k // 2
    e = np.array([v[max(0, i - pad):i + pad + 1].min() for i in range(len(v))])
    return np.array([e[max(0, i - pad):i + pad + 1].max() for i in range(len(v))])


def split_by_peaks(blob: Blob, *, prominence_frac: float = 0.03, tower_max_width_frac: float = 0.12,
                   min_tower_width_frac: float = 0.008, min_tower_height_frac: float = 0.03) -> list[Blob]:
    """Split a grounded mass into its low mass and the columns that rise from it (a spire cluster standing on a
    block, chimneys on a roof line). Returns ``[blob]`` untouched when there is nothing to split.

    1. Height profile of the top skyline (taller = larger), per column of the blob's bbox.
    2. The mass profile is its grey opening with a window of ``tower_max_width_frac`` of the blob width (at least 5
       columns): anything narrower than that and standing above the opening is a tower, the rest is the mass.
    3. The residual (profile - mass) is searched for prominent peaks (prominence >= ``prominence_frac`` of the frame
       height); each column goes to the peak whose valley-delimited interval holds it, so towers that touch above the
       mass are still separated at the valley between their tops.
    4. Parts: one ``role="mass"`` blob (pixels at or below the mass profile; it keeps the stepped skyline of the low
       mass) and one ``role="tower"`` blob per interval taller than ``min_tower_height_frac`` and wider than
       ``min_tower_width_frac``. Towers stand on the mass, so they are anchored to the ground. Sorted by area; the
       blobs' ``parent`` is the index of the input blob; indices are the input's index followed by 1000 + n so the
       caller can renumber."""
    h, w = blob.frame
    x0, y0, x1, y1 = blob.bbox
    m = blob.mask
    bh, bw = m.shape
    has = m.any(axis=0)
    prof = np.where(has, bh - m.argmax(axis=0), 0).astype(np.float64)
    k = max(5, int(round(tower_max_width_frac * bw)))
    k += 1 - k % 2
    base = _opening_1d(prof, k)
    resid = prof - base
    prom = prominence_frac * h
    # smooth lightly so a raster stair-step does not make two peaks
    sm = np.convolve(np.pad(resid, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    peaks = [p for p in _prominent_peaks(sm, prom) if sm[p] >= min_tower_height_frac * h]
    if not peaks:
        return [blob]
    cuts = [0]
    for a, b in zip(peaks[:-1], peaks[1:]):
        seg = sm[a:b + 1]
        cuts.append(a + int(np.flatnonzero(seg == seg.min())[len(np.flatnonzero(seg == seg.min())) // 2]))
    cuts.append(bw)
    rows = np.arange(bh)[:, None]
    top_of_mass = (bh - base)[None, :]                    # first row of the mass in each column
    tower_pix = m & (rows < top_of_mass)
    mass_pix = m & ~tower_pix
    parts: list[Blob] = []
    out_towers = []
    for i in range(len(peaks)):
        a, b = cuts[i], cuts[i + 1]
        sub = np.zeros_like(m)
        sub[:, a:b] = tower_pix[:, a:b]
        if not sub.any():
            continue
        ys, xs = np.nonzero(sub)
        cx0, cx1, cy0, cy1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        if (cx1 - cx0) < min_tower_width_frac * w or (cy1 - cy0) < min_tower_height_frac * h:
            mass_pix |= sub                               # too small to be a column: back into the mass
            continue
        crop = sub[cy0:cy1, cx0:cx1]
        out_towers.append((x0 + int(cx0), y0 + int(cy0), crop))
    if not out_towers:
        return [blob]
    ys, xs = np.nonzero(mass_pix)
    if len(ys):
        crop = mass_pix[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        # a tower's base sits on the mass: the mass blob is its own component here (closing is the parent's job)
        parts.append(_build_blob(0, x0 + int(xs.min()), y0 + int(ys.min()), crop, crop, (h, w), blob.horizon_y, None,
                                 anchored=True, role="mass", parent=blob.index))
    for n, (tx, ty, crop) in enumerate(out_towers):
        parts.append(_build_blob(1 + n, tx, ty, crop, crop, (h, w), blob.horizon_y, None, anchored=True,
                                 role="tower", parent=blob.index))
    for b in parts:
        b.text_overlap = blob.text_overlap
    parts.sort(key=lambda b: (-b.area, b.bbox[0], b.bbox[1]))
    for n, b in enumerate(parts):
        b.index = blob.index if n == 0 else 1000 + n
    return parts


def _build_blob(idx: int, x0: int, y0: int, comp: np.ndarray, orig: np.ndarray, frame: tuple[int, int], hz: float,
                tm: np.ndarray | None, *, anchored: bool | None = None, role: str = "", parent: int = -1) -> Blob:
    """Features of one blob: ``orig`` is its bool crop at (x0, y0) of the frame, ``comp`` the closed component it
    belongs to (same crop; the holes and the hull are measured on it)."""
    import cv2

    h, w = frame
    frame_area = h * w
    bh, bw = orig.shape
    x1, y1 = x0 + bw, y0 + bh
    area = int(orig.sum())
    ys, xs = np.nonzero(orig)
    cx, cy = float(xs.mean() + x0), float(ys.mean() + y0)
    cnts, hier = cv2.findContours(comp.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    holes, hole_area = 0, 0.0
    if hier is not None:
        for c, hh in zip(cnts, hier[0]):
            if hh[3] >= 0:
                a = cv2.contourArea(c)
                if a >= 0.0002 * frame_area:
                    holes += 1
                    hole_area += a
    pts = cv2.findNonZero(comp.astype(np.uint8))
    hull_area = max(1.0, cv2.contourArea(cv2.convexHull(pts)))
    solidity = min(1.0, area / hull_area)
    rows = orig.sum(axis=1).astype(np.float64)
    fifth = max(1, bh // 5)
    wt, wb = rows[:fifth].mean(), rows[-fifth:].mean()
    taper = float(wt / wb) if wb > 0 else 0.0
    peaks = _skyline_peaks(orig, 0.03 * h)
    if anchored is None:
        anchored = bool(y1 >= h - 0.03 * h or abs(y1 - hz) <= 0.04 * h)
    touches_top = bool(y0 <= 0.02 * h)
    floating = bool((not anchored) and cy < 0.45 * h)
    tov = 0.0
    if tm is not None:
        tov = float((tm[y0:y1, x0:x1] & orig).sum() / max(1, area))
    return Blob(
        index=idx, bbox=(x0, y0, x1, y1), centroid=(cx, cy), area=area, area_frac=area / frame_area,
        aspect=bh / bw, rel_height=bh / h, rel_width=bw / w, fill=area / (bw * bh), solidity=solidity,
        holes=holes, hole_frac=hole_area / (bw * bh), taper=taper, peaks=peaks, anchored_ground=bool(anchored),
        touches_top=touches_top, floating_sky=floating, horizon_y=hz, horizon_dist=(cy - hz) / h,
        text_overlap=tov, frame=(h, w), mask=orig, role=role, parent=parent,
    )


def classify(blob: Blob) -> list[tuple[str, float]]:
    b = blob
    cy_rel = b.centroid[1] / b.frame[0]
    g = 1.0 if b.anchored_ground else 0.0
    s: dict[str, float] = {}
    s["tower_or_column"] = (
        _ramp(b.aspect, 1.5, 4) * (0.5 + 0.5 * _ramp(b.rel_height, 0.1, 0.4))
        * (1.0 if b.anchored_ground else 0.4) * (1 - _ramp(b.rel_width, 0.2, 0.4))
    )
    s["mass_low_wide"] = (
        _ramp(b.rel_width, 0.2, 0.5) * (1 - _ramp(b.aspect, 0.6, 1.2)) * (1.0 if b.anchored_ground else 0.3)
        * _ramp(cy_rel, 0.4, 0.65) * (1 - _ramp(b.peaks, 2, 4))
    )
    s["ground_mass_group"] = g * _ramp(b.peaks, 2, 5) * _ramp(b.rel_width, 0.2, 0.5)
    if not b.anchored_ground:
        pos = 1.0 if b.floating_sky else (0.6 if b.touches_top else 0.2)
        plume = pos * _ramp(b.area_frac, 0.005, 0.03)
    else:
        plume = 0.8 * _ramp(b.taper, 1.0, 1.6) * _ramp(b.rel_height, 0.25, 0.5) if b.taper > 1 else 0.0
    s["sky_plume_or_blast"] = plume
    s["band_horizon"] = (
        _ramp(b.rel_width, 0.5, 0.8) * (1 - _ramp(b.rel_height, 0.1, 0.25))
        * (1 - _ramp(abs(b.horizon_dist), 0.05, 0.15))
    )
    s["ring_or_gap"] = _ramp(b.hole_frac, 0.03, 0.2) if b.holes >= 1 else 0.0
    s["scatter"] = (1 - _ramp(b.area_frac, 0.002, 0.012)) * (1 - _ramp(b.rel_height, 0.1, 0.2))
    ranked = sorted(s.items(), key=lambda kv: (-kv[1], LABELS.index(kv[0])))
    out = [(k, round(v, 3)) for k, v in ranked if v >= MIN_SCORE]
    return out or [(ranked[0][0], round(ranked[0][1], 3))]


def _where(x: float, y: float) -> str:
    col = "left" if x < 1 / 3 else ("right" if x > 2 / 3 else "centre")
    row = "upper" if y < 1 / 3 else ("lower" if y > 2 / 3 else "middle")
    return f"{row} {col}"


def describe(blobs: list[Blob]) -> str:
    if not blobs:
        return "Empty silhouette: no blobs above the noise threshold."
    parts = []
    for b in blobs:
        lab, sc = classify(b)[0]
        h, w = b.frame
        where = _where(b.centroid[0] / w, b.centroid[1] / h)
        anchor = "grounded" if b.anchored_ground else ("floating in the sky" if b.floating_sky else "unanchored")
        extra = f", {b.holes} hole(s)" if b.holes else ""
        txt = f", {100 * b.text_overlap:.0f}% under the text" if b.text_overlap > 0.02 else ""
        parts.append(
            f"#{b.index} {lab.replace('_', ' ')} ({sc:.2f}) at {where}, {anchor}, "
            f"{100 * b.rel_height:.0f}% of frame height, {100 * b.rel_width:.0f}% of width, "
            f"{100 * b.area_frac:.1f}% of area{extra}{txt}"
        )
    hz = blobs[0].horizon_y / blobs[0].frame[0]
    return f"{len(blobs)} blob(s), horizon at {100 * hz:.0f}% of frame height: " + "; ".join(parts) + "."


def render_debug(key_mask: np.ndarray, blobs: list[Blob]) -> Image.Image:
    m = np.asarray(key_mask).astype(bool)
    img = np.where(m[..., None], 40, 235).astype(np.uint8).repeat(3, axis=2)
    for b in blobs:
        col = np.array(LABEL_COLOURS[classify(b)[0][0]], np.uint8)
        x0, y0, x1, y1 = b.bbox
        sub = img[y0:y1, x0:x1]
        sub[b.mask] = (0.35 * sub[b.mask] + 0.65 * col).astype(np.uint8)
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    h, w = m.shape
    if blobs:
        hz = blobs[0].horizon_y
        d.line([(0, hz), (w, hz)], fill=(0, 160, 0), width=max(1, h // 400))
    for b in blobs:
        lab = classify(b)[0][0]
        col = LABEL_COLOURS[lab]
        d.rectangle(b.bbox, outline=col, width=max(2, h // 300))
        d.text((b.bbox[0] + 4, b.bbox[1] + 4), f"{b.index} {lab}", fill=(0, 0, 0))
    return im


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.keyfit decompose")
    ap.add_argument("key", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--horizon-y", type=float, default=None)
    a = ap.parse_args(argv)
    im = np.asarray(Image.open(a.key).convert("L"))
    mask = im < 128
    blobs = decompose(mask, horizon_y=a.horizon_y)
    print(describe(blobs))
    for b in blobs:
        print(f"  #{b.index} bbox={b.bbox} labels={classify(b)}")
    if a.out:
        render_debug(mask, blobs).save(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
