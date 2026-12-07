"""The three key silhouettes (PLAN.md, "Entrada obligatoria: tres siluetas clave").

A generation request comes with exactly three pure black-and-white PNGs, one per key moment: black = the silhouette
the viewer must read, white = the rest. `check_key_image` enforces the image contract; `scene_keys_errors` the
scene-level rules (count, spacing, distance from the loop seam).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

N_KEYS = 3
GREY_TOLERANCE = 0.005           # share of non-0/255 pixels accepted (antialias), thresholded at 128
ASPECT_TOLERANCE = 0.01
MIN_SPACING_S = 2.0
SEAM_MARGIN_S = 1.0


def load_key(path: Path) -> np.ndarray:
    """bool mask (H, W), True = silhouette (black)."""
    import cv2
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise FileNotFoundError(path)
    if im.ndim == 3:
        im = cv2.cvtColor(im[..., :3], cv2.COLOR_BGR2GRAY)
    return im < 128


def check_key_image(path: Path, aspect: float) -> list[str]:
    import cv2
    path = Path(path)
    if path.suffix.lower() != ".png":
        return [f"{path.name}: must be a PNG"]
    im = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if im is None:
        return [f"{path.name}: not found or unreadable"]
    err = []
    if im.ndim == 3:
        c = im[..., :3].astype(np.int16)
        if np.abs(c - c[..., :1]).max() > 0:
            err.append(f"{path.name}: has colour; must be pure black and white")
        im = im[..., 0]
    h, w = im.shape[:2]
    if abs(w / h - aspect) > ASPECT_TOLERANCE * aspect:
        err.append(f"{path.name}: aspect {w}x{h} = {w / h:.4f}, the delivery profile needs {aspect:.4f}")
    grey = float(((im > 0) & (im < 255)).mean())
    if grey > GREY_TOLERANCE:
        err.append(f"{path.name}: {100 * grey:.2f}% grey pixels (max {100 * GREY_TOLERANCE:.1f}%); must be pure black and white")
    black = float((im < 128).mean())
    if black < 0.01 or black > 0.99:
        err.append(f"{path.name}: {100 * black:.1f}% black; a silhouette needs both figure and ground")
    return err


def scene_keys_errors(cfg: dict, scene_root: Path) -> list[str]:
    keys = cfg.get("keys")
    if keys is None:
        return [f"keys: missing; a scene needs exactly {N_KEYS} silhouette keys"]
    err = []
    if len(keys) != N_KEYS:
        err.append(f"keys: {len(keys)} given, exactly {N_KEYS} required")
    o = cfg["output"]
    loop_s = o["frames"] / o["fps"]
    ts = sorted(k["t_s"] for k in keys if isinstance(k.get("t_s"), (int, float)))
    for t in ts:
        if t < SEAM_MARGIN_S or t > loop_s - SEAM_MARGIN_S:
            err.append(f"keys: t_s {t} is within {SEAM_MARGIN_S} s of the loop seam")
    for a, b in zip(ts, ts[1:]):
        if b - a < MIN_SPACING_S:
            err.append(f"keys: {a} s and {b} s are closer than {MIN_SPACING_S} s")
    for k in keys:
        err += [f"keys.{k.get('id')}: {e}" for e in check_key_image(scene_root / k["image"], o["width"] / o["height"])]
    return err
