from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from src.metrics.silhouette_sheet import CELL_W, silhouette_sheet

H, W = 640, 360


def _rect(x0: int, x1: int) -> np.ndarray:
    m = np.zeros((H, W), bool)
    m[160:480, x0:x1] = True
    return m


def test_sheet_layout_and_caption_colours(tmp_path: Path):
    good, bad = _rect(120, 240), _rect(10, 60)
    frames = tmp_path / "frames"
    frames.mkdir()
    for i, s in enumerate([good] * 5 + [bad] * 5):
        Image.fromarray(np.repeat(np.where(s, 25, 215).astype(np.uint8)[..., None], 3, -1)).save(frames / f"{i:03d}.png")
    keys = [{"id": "k1", "t_s": 0.2, "mask": good, "polarity": "figure"},
            {"id": "k2", "t_s": 0.8, "mask": good, "polarity": "figure"}]
    out = tmp_path / "sheets" / "v1.png"
    report = silhouette_sheet(frames, keys, fps=10, out=out, title="v1")

    sheet = np.asarray(Image.open(out))
    assert sheet.shape[1] == 3 * CELL_W + 4 * 6 and sheet.shape[1] <= 1080
    assert report["keys"][0]["iou"] > 0.95 and report["keys"][1]["iou"] < 0.5
    # first cell of row 1 holds the delivered silhouette: black inside the rectangle, white outside
    cell_h = round(H * CELL_W / W)
    y0 = 30
    cx = 6 + int(CELL_W * 180 / W)
    assert sheet[y0 + int(cell_h * 320 / H), cx].max() == 0
    assert sheet[y0 + 2, 6 + 2].min() == 255
    # measured mask of the passing key matches its silhouette, the failing one does not
    meas_x = 6 + CELL_W + 6 + int(CELL_W * 180 / W)
    row_h = cell_h + 34 + 6
    assert sheet[y0 + int(cell_h * 320 / H), meas_x].max() == 0
    assert sheet[y0 + row_h + int(cell_h * 320 / H), meas_x].min() == 255
