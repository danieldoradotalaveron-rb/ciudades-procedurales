"""A/B contact sheet: two frame directories side by side plus a luminance diff map."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

WIDTH = 1080
GAP = 6
HEADER = 30
_COL_W = (WIDTH - 4 * GAP) // 3
_BG = (18, 18, 20)
_KEY = (255, 196, 0)


def _natural_key(path: Path) -> list[Any]:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.name)]


def _listing(directory: str | Path) -> list[Path]:
    return sorted(Path(directory).glob("*.png"), key=_natural_key)


def _resolve(files: list[Path], frame: int | str) -> Path | None:
    """An int is an index into the naturally sorted listing; a str is a file name."""
    if isinstance(frame, str):
        for p in files:
            if p.name == frame or p.stem == frame:
                return p
        return None
    return files[frame] if 0 <= frame < len(files) else None


def _load(path: Path | None) -> np.ndarray | None:
    if path is None:
        return None
    try:
        return np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255.0
    except Exception:
        return None


def _luma(rgb: np.ndarray) -> np.ndarray:
    return rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def diff_mean(a: np.ndarray, b: np.ndarray) -> float:
    """Mean |A-B| in luminance, 0..1. Images of different size are compared at A's size."""
    la, lb = _luma(a), _luma(b)
    if la.shape != lb.shape:
        lb = _luma(np.asarray(Image.fromarray((b * 255).astype(np.uint8)).resize(
            (a.shape[1], a.shape[0])), dtype=np.float32) / 255.0)
    return float(np.abs(la - lb).mean())


def _false_color(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Diff in luminance mapped through black-purple-orange-yellow; 0.25 diff saturates."""
    la, lb = _luma(a), _luma(b)
    if la.shape != lb.shape:
        lb = np.asarray(Image.fromarray(lb).resize((la.shape[1], la.shape[0])), dtype=np.float32)
    d = np.clip(np.abs(la - lb) / 0.25, 0, 1)
    stops = np.array([0.0, 0.33, 0.66, 1.0])
    cols = np.array([[0, 0, 0], [90, 20, 140], [240, 110, 20], [255, 240, 120]], dtype=np.float32)
    out = np.stack([np.interp(d, stops, cols[:, i]) for i in range(3)], axis=-1)
    return out.astype(np.uint8)


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow
        return ImageFont.load_default()


def _cell(img: np.ndarray | None, size: tuple[int, int], text: str = "missing") -> Image.Image:
    w, h = size
    if img is None:
        cell = Image.new("RGB", size, (40, 40, 44))
        d = ImageDraw.Draw(cell)
        d.text((w // 2, h // 2), text, fill=(200, 200, 200), font=_font(24), anchor="mm")
        return cell
    pil = Image.fromarray(img if img.dtype == np.uint8 else (np.clip(img, 0, 1) * 255).astype(np.uint8))
    return pil.resize(size, Image.LANCZOS)


def ab_sheet(
    dir_a: str | Path,
    dir_b: str | Path,
    frames: Sequence[int | str],
    out_png: str | Path,
    labels: tuple[str, str] = ("A", "B"),
    keys: Sequence[dict] | None = None,
    fps: float = 30.0,
) -> Path:
    """Write a 1080 px wide sheet, one row per frame: A, B, |A-B| luminance false color.

    ``frames`` items are ints (index into each directory's naturally sorted PNG list)
    or file names/stems. A missing frame shows "missing" and never raises. ``keys`` is
    ``[{"id", "t_s"}]``; rows whose frame index equals ``round(t_s * fps)`` are marked.
    """
    files_a, files_b = _listing(dir_a), _listing(dir_b)
    key_at: dict[int, str] = {}
    for k in keys or []:
        key_at[int(round(float(k["t_s"]) * fps))] = str(k.get("id", "key"))

    rows: list[tuple[str, np.ndarray | None, np.ndarray | None, str | None]] = []
    aspect = None
    for fr in frames:
        a, b = _load(_resolve(files_a, fr)), _load(_resolve(files_b, fr))
        for im in (a, b):
            if aspect is None and im is not None:
                aspect = im.shape[0] / im.shape[1]
        idx = fr if isinstance(fr, int) else None
        if idx is None:
            m = re.findall(r"\d+", str(fr))
            idx = int(m[-1]) if m else None
        rows.append((str(fr), a, b, key_at.get(idx) if idx is not None else None))
    cell_h = max(1, int(round(_COL_W * (aspect or 16 / 9))))

    font = _font(20)
    height = HEADER + len(rows) * (cell_h + GAP) + GAP
    sheet = Image.new("RGB", (WIDTH, max(height, HEADER + GAP)), _BG)
    d = ImageDraw.Draw(sheet)
    xs = [GAP + i * (_COL_W + GAP) for i in range(3)]
    for x, title in zip(xs, (labels[0], labels[1], f"|{labels[0]}-{labels[1]}|")):
        d.text((x + 4, HEADER // 2), title, fill=(230, 230, 230), font=font, anchor="lm")

    size = (_COL_W, cell_h)
    for r, (name, a, b, key) in enumerate(rows):
        y = HEADER + r * (cell_h + GAP)
        sheet.paste(_cell(a, size), (xs[0], y))
        sheet.paste(_cell(b, size), (xs[1], y))
        if a is None or b is None:
            sheet.paste(_cell(None, size), (xs[2], y))
            mean_txt = None
        else:
            sheet.paste(Image.fromarray(_false_color(a, b)).resize(size, Image.NEAREST), (xs[2], y))
            mean_txt = f"mean {diff_mean(a, b):.4f}"
        d.text((xs[0] + 6, y + 6), f"#{name}", fill=(255, 255, 255), font=font,
               stroke_width=2, stroke_fill=(0, 0, 0))
        if mean_txt:
            d.text((xs[2] + 6, y + cell_h - 8), mean_txt, fill=(255, 255, 255), font=font,
                   anchor="ls", stroke_width=2, stroke_fill=(0, 0, 0))
        if key is not None:
            d.rectangle([GAP // 2, y - GAP // 2, WIDTH - GAP // 2, y + cell_h + GAP // 2 - 1],
                        outline=_KEY, width=3)
            d.text((WIDTH - 10, y + 6), f"KEY {key}", fill=_KEY, font=font, anchor="ra",
                   stroke_width=2, stroke_fill=(0, 0, 0))

    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out
