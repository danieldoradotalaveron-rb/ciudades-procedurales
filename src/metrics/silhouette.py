"""Key-silhouette metric (PLAN.md, "Entrada obligatoria: tres siluetas clave").

The frame is judged where the viewer sees it: luminance of the final frame at phone width, after grade and pixel
art. The key is a black-and-white PNG (black < 128 = silhouette, the contract of ``src.scene.keys.load_key``, copied
here so the package does not import the engine).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .core import _finding, load_frames  # noqa: F401  (load_frames re-exported for callers)

PHONE_WIDTH = 360
BLUR_SIGMA_PX = 2.0
WINDOW_S = 0.3

KEY_THRESHOLDS: dict[str, float] = {
    "key_iou_min": 0.6,
    "key_hold_iou_min": 0.5,
    "key_text_overlap_max": 0.05,
}


def load_key_mask(path: str | Path) -> np.ndarray:
    """bool mask (H, W), True = silhouette (black)."""
    im = np.asarray(Image.open(path))
    if im.ndim == 3:
        im = np.asarray(Image.open(path).convert("L"))
    return im < 128


def _gaussian_blur(a: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0:
        return a
    r = max(1, int(np.ceil(3 * sigma)))
    x = np.arange(-r, r + 1, dtype=np.float32)
    k = np.exp(-(x * x) / (2 * sigma * sigma))
    k /= k.sum()
    pad = np.pad(a, r, mode="edge")
    tmp = np.apply_along_axis(lambda v: np.convolve(v, k, mode="valid"), 1, pad)
    return np.apply_along_axis(lambda v: np.convolve(v, k, mode="valid"), 0, tmp)


def _resize(a: np.ndarray, width: int) -> np.ndarray:
    """Float (H, W) in 0..1 -> width px wide, area-averaged."""
    if a.shape[1] <= width:
        return a.astype(np.float32, copy=False)
    height = max(1, round(a.shape[0] * width / a.shape[1]))
    im = Image.fromarray(a.astype(np.float32), "F")
    return np.asarray(im.resize((width, height), Image.Resampling.BOX), dtype=np.float32)


def _luminance(frame_rgb: np.ndarray) -> np.ndarray:
    arr = np.asarray(frame_rgb)
    scale = 255.0 if np.issubdtype(arr.dtype, np.integer) or float(arr.max(initial=0)) > 1.0 else 1.0
    rgb = arr[..., :3].astype(np.float32) / scale if arr.ndim == 3 else np.repeat(arr[..., None], 3, -1) / scale
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def _otsu(lum: np.ndarray) -> float:
    """Otsu threshold on a 0..1 image, 256 bins."""
    hist, edges = np.histogram(lum, bins=256, range=(0.0, 1.0))
    p = hist / max(hist.sum(), 1)
    w0 = np.cumsum(p)
    mu = np.cumsum(p * (edges[:-1] + edges[1:]) / 2)
    mu_t = mu[-1]
    denom = w0 * (1 - w0)
    with np.errstate(divide="ignore", invalid="ignore"):
        between = np.where(denom > 0, (mu_t * w0 - mu) ** 2 / denom, 0.0)
    return float(edges[int(np.argmax(between)) + 1])


def _phone_luminance(frame_rgb: np.ndarray, phone_width: int) -> np.ndarray:
    return _gaussian_blur(_resize(_luminance(frame_rgb), phone_width), BLUR_SIGMA_PX)


def key_mask(frame_rgb: np.ndarray, phone_width: int = PHONE_WIDTH) -> np.ndarray:
    """Dark part of the frame at phone size: blur 2 px, Otsu on luminance. True = dark."""
    lum = _phone_luminance(frame_rgb, phone_width)
    return lum <= _otsu(lum)


def _key_at(key: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """Key silhouette brought to the measuring grid and blurred like the frame."""
    f = _resize(np.asarray(key, dtype=np.float32), shape[1])
    if f.shape != shape:
        f = np.asarray(Image.fromarray(f, "F").resize((shape[1], shape[0]), Image.Resampling.BILINEAR))
    return _gaussian_blur(f, BLUR_SIGMA_PX) >= 0.5


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    union = np.logical_or(a, b).sum()
    return 1.0 if union == 0 else float(np.logical_and(a, b).sum() / union)


def key_iou(
    frame_rgb: np.ndarray,
    key_mask: np.ndarray,  # noqa: F811  (the key silhouette, True = black)
    polarity: str | None = "figure",
    phone_width: int = PHONE_WIDTH,
) -> dict[str, Any]:
    """IoU between the key's black and the frame's dark (``figure``) or light (``void``) part.

    ``polarity=None`` (or ``"auto"``) tries both and keeps the better fit, reporting which one in ``polarity_used``.
    """
    lum = _phone_luminance(frame_rgb, phone_width)
    dark = lum <= _otsu(lum)
    key = _key_at(key_mask, lum.shape)
    options = {"figure": _iou(key, dark), "void": _iou(key, ~dark)}
    if polarity in (None, "auto"):
        used = max(options, key=options.get)
    elif polarity in options:
        used = polarity
    else:
        raise ValueError(f"polarity must be 'figure', 'void' or None, got {polarity!r}")
    return {"iou": options[used], "polarity_used": used}


def _measured(frame_rgb: np.ndarray, key: np.ndarray, polarity: str, phone_width: int) -> tuple[float, np.ndarray]:
    lum = _phone_luminance(frame_rgb, phone_width)
    dark = lum <= _otsu(lum)
    measured = dark if polarity == "figure" else ~dark
    return _iou(_key_at(key, lum.shape), measured), measured


def _text_overlap(text_mask: np.ndarray, key: np.ndarray, shape: tuple[int, int]) -> float:
    t = _resize(np.clip(np.asarray(text_mask, dtype=np.float32), 0, 1), shape[1])
    if t.shape != shape:
        t = np.asarray(Image.fromarray(t, "F").resize((shape[1], shape[0]), Image.Resampling.BILINEAR))
    t = t >= 0.5
    area = t.sum()
    return 0.0 if area == 0 else float(np.logical_and(t, _key_at(key, shape)).sum() / area)


def _frame(frames: Sequence[Path], index: int) -> np.ndarray:
    return np.asarray(Image.open(frames[index]).convert("RGB"))


def evaluate_keys(
    frames_dir: str | Path,
    keys: Sequence[Mapping[str, Any]],
    fps: float,
    text_mask: np.ndarray | None = None,
    thresholds: Mapping[str, float] | None = None,
    phone_width: int = PHONE_WIDTH,
) -> dict[str, Any]:
    """Score each key against the frames.

    ``keys``: dicts with ``id`` (optional), ``t_s``, the silhouette as ``mask`` (bool, True = black) or ``image``
    (path), and optional ``polarity`` (``"figure"`` | ``"void"``; absent = best fit). ``text_mask`` is a static
    (H, W) mask of the text block. Returns ``{"keys": [...], "findings": [...]}``.
    """
    limits = {**KEY_THRESHOLDS, **(thresholds or {})}
    directory = Path(frames_dir)
    from .core import _natural_key
    paths = sorted((p for p in directory.iterdir() if p.suffix.lower() == ".png"), key=_natural_key) if directory.is_dir() else []
    if not paths:
        raise ValueError(f"no PNG frames found in {directory}")
    n = len(paths)
    radius = int(round(WINDOW_S * fps))
    rows: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    for i, spec in enumerate(keys):
        kid = str(spec.get("id", f"k{i + 1}"))
        mask = spec["mask"] if spec.get("mask") is not None else load_key_mask(spec["image"])
        centre = min(max(int(round(float(spec["t_s"]) * fps)), 0), n - 1)
        frame = _frame(paths, centre)
        res = key_iou(frame, mask, spec.get("polarity"), phone_width)
        used = res["polarity_used"]
        lo, hi = max(0, centre - radius), min(n - 1, centre + radius)
        window = [_measured(_frame(paths, j), mask, used, phone_width)[0] for j in range(lo, hi + 1)]
        row: dict[str, Any] = {
            "id": kid, "t_s": float(spec["t_s"]), "frame": centre,
            "iou": res["iou"], "polarity_used": used,
            "min_iou_window": float(min(window)), "window_frames": [lo, hi],
            "text_overlap": None,
        }
        shape = _phone_luminance(frame, phone_width).shape
        if text_mask is not None:
            row["text_overlap"] = _text_overlap(text_mask, mask, shape)
        rows.append(row)

        if row["iou"] < limits["key_iou_min"]:
            findings.append(_finding(
                centre, centre, fps, "keys",
                f"{kid}: la silueta no se lee en su frame (IoU {row['iou']:.2f} < {limits['key_iou_min']})",
                "alta", "key_iou", [], {"key": kid, "iou": row["iou"], "polarity": used}))
        bad = [lo + j for j, v in enumerate(window) if v < limits["key_hold_iou_min"]]
        if bad:
            findings.append(_finding(
                bad[0], bad[-1], fps, "keys",
                f"{kid}: la forma no se sostiene en ±{WINDOW_S} s (IoU mínimo {row['min_iou_window']:.2f} < {limits['key_hold_iou_min']})",
                "alta", "key_hold_iou", [], {"key": kid, "min_iou": row["min_iou_window"], "polarity": used}))
        if row["text_overlap"] is not None and row["text_overlap"] > limits["key_text_overlap_max"]:
            findings.append(_finding(
                centre, centre, fps, "keys",
                f"{kid}: el texto tapa la silueta ({100 * row['text_overlap']:.1f} % > {100 * limits['key_text_overlap_max']:.0f} %)",
                "alta", "key_text_overlap", [], {"key": kid, "overlap": row["text_overlap"]}))
    findings.sort(key=lambda f: (f["time_range_s"][0], f["component"]))
    return {"keys": rows, "findings": findings}


def parse_keys_arg(spec: str) -> list[dict[str, Any]]:
    """``k1.png@2.5,k2.png@8.6:void`` -> key dicts (id = file stem, optional ``:figure``/``:void`` suffix)."""
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        path, _, rest = part.rpartition("@")
        if not path:
            raise ValueError(f"key {part!r} needs <image>@<seconds>")
        t, _, pol = rest.partition(":")
        out.append({"id": Path(path).stem, "image": path, "t_s": float(t), **({"polarity": pol} if pol else {})})
    return out
