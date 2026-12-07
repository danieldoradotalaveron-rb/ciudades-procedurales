"""Contact sheet of representative frames + mobile-scale readability strip."""
from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np

from src.core.scene import add_scene_arg, paths, use_scene_arg

DEFAULT_FRAMES = [0, 45, 120, 210, 300, 390, 449]


def make_sheet(frames_dir: Path, out: Path, frames=DEFAULT_FRAMES, fps=30, thumb_w=360,
               labels=None, cols=0):
    tiles = []
    for i, f in enumerate(frames):
        p = frames_dir / f"f{f:04d}.png"
        im = cv2.imread(str(p))
        if im is None:
            raise FileNotFoundError(p)
        h = int(im.shape[0] * thumb_w / im.shape[1])
        t = cv2.resize(im, (thumb_w, h), interpolation=cv2.INTER_AREA)
        label = labels[i] if labels and i < len(labels) else f"frame {f}  t={f/fps:.2f}s"
        cv2.rectangle(t, (0, 0), (thumb_w, 30), (0, 0, 0), -1)
        cv2.putText(t, label, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (235, 230, 220), 1, cv2.LINE_AA)
        tiles.append(t)
    gap = 12
    th, tw = tiles[0].shape[0], tiles[0].shape[1]
    n = len(tiles)
    ncols = int(cols) if cols and cols > 0 else n
    nrows = (n + ncols - 1) // ncols
    W = ncols * tw + gap * (ncols + 1)
    H = nrows * th + gap * (nrows + 1)
    extra = 0 if ncols > 1 else 180
    sheet = np.full((H + extra, W, 3), 18, np.uint8)
    for i, t in enumerate(tiles):
        r, c = divmod(i, ncols)
        y = gap + r * (th + gap)
        x = gap + c * (tw + gap)
        sheet[y:y + th, x:x + tw] = t
    if extra:
        y0 = H + 8
        x = gap
        for f in (frames[0], frames[len(frames) // 2], frames[-1]):
            im = cv2.imread(str(frames_dir / f"f{f:04d}.png"))
            s = cv2.resize(im, (90, 160), interpolation=cv2.INTER_AREA)
            sheet[y0:y0 + 160, x:x + 90] = s
            x += 90 + gap
        cv2.putText(sheet, "30% mobile thumbnails", (x + 10, y0 + 85),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet)
    print("[sheet] wrote", out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames-dir", default="renders/frames")
    ap.add_argument("--out", default=None, help="default output/<basename>_contact_sheet.png")
    ap.add_argument("--frames", default=",".join(map(str, DEFAULT_FRAMES)))
    ap.add_argument("--labels", default="", help="pipe-separated labels matching --frames")
    ap.add_argument("--cols", type=int, default=0, help="grid columns (0 = one row)")
    add_scene_arg(ap)
    a = ap.parse_args()
    use_scene_arg(a)
    labs = [s for s in a.labels.split("|")] if a.labels else None
    make_sheet(paths().resolve(a.frames_dir), paths().resolve(a.out or f"output/{paths().basename}_contact_sheet.png"), [int(x) for x in a.frames.split(",")],
               labels=labs, cols=a.cols)
