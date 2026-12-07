"""Key IoU over a sparse set of frames (shared by ``cli evaluate --keys-only`` and ``cli playblast-eval``).

``evaluate_keys`` in src/metrics needs a gap-free sequence. After a short render only the frames around each key time
exist, so this scores each key on whichever frames of its +-0.3 s window are available (``get_frame(i)`` returns an RGB
array or ``None``), with the polarity chosen by best fit at the key's own frame, the same IoU and the same findings.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np

from src.metrics.core import _finding
from src.metrics.silhouette import (KEY_THRESHOLDS, PHONE_WIDTH, WINDOW_S, _measured, _phone_luminance, _text_overlap,
                                    key_iou, load_key_mask)


def key_frame(t_s: float, fps: float, n_total: int) -> int:
    return int(np.clip(round(float(t_s) * fps), 0, n_total - 1))


def window_frames(t_s: float, fps: float, n_total: int, stride: int = 1) -> list[int]:
    """The frames of the key's +-WINDOW_S window, the key frame first-class: centre +- k*stride."""
    c, r = key_frame(t_s, fps, n_total), int(round(WINDOW_S * fps))
    out = {c}
    for k in range(stride, r + 1, stride):
        out.update((c - k, c + k))
    return sorted(f for f in out if 0 <= f < n_total)


def frames_for_keys(keys: Sequence[Mapping[str, Any]], fps: float, n_total: int, stride: int = 3) -> list[int]:
    """Frames to render for a key-window evaluation (about 7 per key at stride 3, 30 fps)."""
    return sorted({f for k in keys for f in window_frames(k["t_s"], fps, n_total, stride)})


def spec_of(frames: Sequence[int]) -> str:
    """[0, 1, 2, 5, 7, 8] -> '0-2,5,7-8' (the ``--frames`` syntax)."""
    out, i, fs = [], 0, sorted(set(frames))
    while i < len(fs):
        j = i
        while j + 1 < len(fs) and fs[j + 1] == fs[j] + 1:
            j += 1
        out.append(str(fs[i]) if i == j else f"{fs[i]}-{fs[j]}")
        i = j + 1
    return ",".join(out)


def score_keys(get_frame: Callable[[int], np.ndarray | None], keys: Sequence[Mapping[str, Any]], fps: float, n_total: int,
               limits: Mapping[str, float] | None = None, text_at: Callable[[int], np.ndarray | None] | None = None,
               polarity: str | None = None, phone_width: int = PHONE_WIDTH) -> dict[str, Any]:
    """``{"keys": rows, "findings": [...], "missing": [key ids without their own frame]}``.

    ``polarity`` overrides the key's own (``None`` keeps the key's, absent = best fit; "auto" forces best fit).
    """
    lim = {**KEY_THRESHOLDS, **(limits or {})}
    radius = int(round(WINDOW_S * fps))
    rows: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    missing: list[str] = []
    for i, spec in enumerate(keys):
        kid = str(spec.get("id", f"k{i + 1}"))
        mask = spec["mask"] if spec.get("mask") is not None else load_key_mask(spec["image"])
        c = key_frame(spec["t_s"], fps, n_total)
        frame = get_frame(c)
        if frame is None:
            missing.append(kid)
            continue
        pol = polarity if polarity is not None else spec.get("polarity")
        res = key_iou(frame, mask, pol, phone_width)
        used = res["polarity_used"]
        lo, hi = max(0, c - radius), min(n_total - 1, c + radius)
        window: dict[int, float] = {}
        for j in range(lo, hi + 1):
            fr = frame if j == c else get_frame(j)
            if fr is not None:
                window[j] = _measured(fr, mask, used, phone_width)[0]
        row: dict[str, Any] = {"id": kid, "t_s": float(spec["t_s"]), "frame": c, "iou": res["iou"], "polarity_used": used,
                               "min_iou_window": float(min(window.values())), "window_frames": [lo, hi],
                               "window_measured": len(window), "window_size": hi - lo + 1, "text_overlap": None}
        tm = text_at(c) if text_at else None
        if tm is not None:
            row["text_overlap"] = _text_overlap(tm, mask, _phone_luminance(frame, phone_width).shape)
        rows.append(row)
        if row["iou"] < lim["key_iou_min"]:
            findings.append(_finding(c, c, fps, "keys",
                                     f"{kid}: la silueta no se lee en su frame (IoU {row['iou']:.2f} < {lim['key_iou_min']})",
                                     "alta", "key_iou", [], {"key": kid, "iou": row["iou"], "polarity": used}))
        bad = [j for j, v in window.items() if v < lim["key_hold_iou_min"]]
        if bad:
            findings.append(_finding(min(bad), max(bad), fps, "keys",
                                     f"{kid}: la forma no se sostiene en +-{WINDOW_S} s (IoU minimo {row['min_iou_window']:.2f} < {lim['key_hold_iou_min']})",
                                     "alta", "key_hold_iou", [], {"key": kid, "min_iou": row["min_iou_window"], "polarity": used}))
        if row["text_overlap"] is not None and row["text_overlap"] > lim["key_text_overlap_max"]:
            findings.append(_finding(c, c, fps, "keys",
                                     f"{kid}: el texto tapa la silueta ({100 * row['text_overlap']:.1f} % > {100 * lim['key_text_overlap_max']:.0f} %)",
                                     "alta", "key_text_overlap", [], {"key": kid, "overlap": row["text_overlap"]}))
    findings.sort(key=lambda f: (f["time_range_s"][0], f["component"]))
    return {"keys": rows, "findings": findings, "missing": missing}
