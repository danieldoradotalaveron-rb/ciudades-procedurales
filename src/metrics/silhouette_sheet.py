"""Silhouette sheet: one PNG per version, a row per key.

Columns: delivered silhouette | measured mask | frame. Each row is captioned with the key id, time and IoU, so
the sheet reads on a phone (three 300 px cells, 20 px captions on a 960 px-wide sheet).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .core import _natural_key
from .silhouette import (
    KEY_THRESHOLDS,
    PHONE_WIDTH,
    _key_at,
    _measured,
    evaluate_keys,
    load_key_mask,
)

CELL_W = 300
GAP = 6
CAPTION_H = 34
HEADER_H = 30
BG = (24, 24, 28)
INK = (240, 240, 240)
OK = (110, 220, 130)
BAD = (255, 110, 100)


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except OSError:
        return ImageFont.load_default()


def _cell(arr: np.ndarray) -> Image.Image:
    im = Image.fromarray(arr)
    h = max(1, round(im.height * CELL_W / im.width))
    return im.resize((CELL_W, h), Image.Resampling.BOX)


def _mask_rgb(mask: np.ndarray, size: tuple[int, int] | None = None) -> np.ndarray:
    rgb = np.repeat(np.where(mask, 0, 255).astype(np.uint8)[..., None], 3, axis=-1)
    return rgb


def silhouette_sheet(
    frames_dir: str | Path,
    keys: Sequence[Mapping[str, Any]],
    fps: float,
    out: str | Path,
    title: str = "",
    report: Mapping[str, Any] | None = None,
    phone_width: int = PHONE_WIDTH,
) -> dict[str, Any]:
    """Write the sheet to ``out`` and return the ``evaluate_keys`` report it was drawn from."""
    report = report or evaluate_keys(frames_dir, keys, fps, phone_width=phone_width)
    directory = Path(frames_dir)
    paths = sorted((p for p in directory.iterdir() if p.suffix.lower() == ".png"), key=_natural_key)
    rows = []
    for spec, row in zip(keys, report["keys"]):
        key = spec["mask"] if spec.get("mask") is not None else load_key_mask(spec["image"])
        frame = np.asarray(Image.open(paths[row["frame"]]).convert("RGB"))
        _, measured = _measured(frame, key, row["polarity_used"], phone_width)
        rows.append((_cell(_mask_rgb(key)), _cell(_mask_rgb(measured)), _cell(frame), row))

    cell_h = max(c.height for r in rows for c in r[:3])
    width = 3 * CELL_W + 4 * GAP
    height = HEADER_H + len(rows) * (cell_h + CAPTION_H + GAP) + GAP
    sheet = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(sheet)
    big, small = _font(18), _font(14)
    d.text((GAP, 6), title or "Siluetas clave", font=big, fill=INK)
    for c, name in enumerate(("silueta", "medida", "frame")):
        d.text((GAP + c * (CELL_W + GAP) + CELL_W - 8 * len(name) - 4, 8), name, font=small, fill=(150, 150, 160))
    y = HEADER_H
    for key_im, meas_im, frame_im, row in rows:
        for c, im in enumerate((key_im, meas_im, frame_im)):
            sheet.paste(im, (GAP + c * (CELL_W + GAP), y))
        ok = row["iou"] >= KEY_THRESHOLDS["key_iou_min"] and row["min_iou_window"] >= KEY_THRESHOLDS["key_hold_iou_min"]
        text = f"{row['id']}  t={row['t_s']:.1f}s  IoU {row['iou']:.2f}  min ±0.3s {row['min_iou_window']:.2f}  [{row['polarity_used']}]"
        d.text((GAP, y + cell_h + 4), text, font=small, fill=OK if ok else BAD)
        if row.get("text_overlap") is not None:
            d.text((GAP, y + cell_h + 20), f"texto sobre el negro {100 * row['text_overlap']:.1f} %", font=small, fill=INK)
        y += cell_h + CAPTION_H + GAP
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return dict(report)
