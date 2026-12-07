"""Editorial typography layer.

The exact statement, set in Archivo Narrow (OFL) as a left-aligned block over
the dark foreground rooftops, below the tower base and inside the mobile safe
area. Lines fade in with restrained opacity + 6 px rise; a very soft local
darkening sits behind the block only where legibility requires it.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from src.core.common import ROOT


def _font(path, size, weight=None):
    f = ImageFont.truetype(str(ROOT / path), size)
    if weight is not None:
        try:
            f.set_variation_by_axes([weight])
        except Exception:
            pass
    return f


class TextLayer:
    def __init__(self, cfg):
        self.cfg = cfg
        t = cfg["text"]
        self.t = t
        self.W, self.H = cfg["output"]["width"], cfg["output"]["height"]
        self.lines = [t[k] for k in ("line1", "line2", "line3", "line4", "line5") if k in t]
        vf = "assets/fonts/ArchivoNarrow[wght].ttf"
        self.fonts = [_font(vf, ln["size"], 700) for ln in self.lines]
        self.layout = self._layout()

    def _layout(self):
        """Baseline positions: display line, then the body lines."""
        t = self.t
        x = t["margin_x"]
        y = t["block_top"]
        pos = []
        for i, (ln, f) in enumerate(zip(self.lines, self.fonts)):
            asc, desc = f.getmetrics()
            pos.append((x, y))
            lh = ln["size"]
            if i == 0:
                y += int(lh * 1.55)       # breathing space after the display line
            else:
                y += int(lh * 1.22)
        return pos

    def alpha(self, i, time):
        ln = self.lines[i]
        a = (time - ln["in_s"]) / ln["fade_s"]
        a = min(max(a, 0.0), 1.0)
        a = a * a * (3 - 2 * a)
        # fade out at the end so the film loops cleanly
        o0 = self.t.get("out_s", 1e9); od = self.t.get("out_fade_s", 0.5)
        if time > o0:
            b = min(max((time - o0) / od, 0.0), 1.0)
            a *= 1.0 - b * b * (3 - 2 * b)
        return a

    def render(self, frame_rgb: np.ndarray, time: float) -> np.ndarray:
        """Composite text onto an RGB uint8 frame."""
        if time < self.lines[0]["in_s"] or time >= self.t.get("out_s", 1e9) + self.t.get("out_fade_s", 0.5):
            return frame_rgb
        W, H = self.W, self.H
        base = Image.fromarray(frame_rgb)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        col = tuple(int(c * 255) for c in self.t["color"])
        any_on = False
        bbox_all = None
        for i, (ln, f, (x, y)) in enumerate(zip(self.lines, self.fonts, self.layout)):
            a = self.alpha(i, time)
            if a <= 0:
                continue
            any_on = True
            rise = int((1 - a) * 6)
            xx = x
            alpha = int(255 * a)
            d.text((xx, y + rise), ln["text"], font=f, fill=col + (alpha,))
            bb = d.textbbox((xx, y + rise), ln["text"], font=f)
            bbox_all = bb if bbox_all is None else (min(bbox_all[0], bb[0]), min(bbox_all[1], bb[1]),
                                                    max(bbox_all[2], bb[2]), max(bbox_all[3], bb[3]))
        if not any_on:
            return frame_rgb
        # soft local darkening behind the block (very low, feathered) to hold legibility over fire/smoke
        shade = Image.new("L", (W, H), 0)
        sd = ImageDraw.Draw(shade)
        x0, y0, x1, y1 = bbox_all
        sd.rounded_rectangle((x0 - 70, y0 - 50, x1 + 90, y1 + 50), radius=60, fill=int(255 * 0.42))
        shade = shade.filter(ImageFilter.GaussianBlur(70))
        # scale the shade by overall text visibility
        vis = max(self.alpha(i, time) for i in range(len(self.lines)))
        shade_arr = (np.asarray(shade, np.float32) / 255.0 * vis)[..., None]
        out = np.asarray(base, np.float32) * (1 - shade_arr) + np.array([6, 6, 9], np.float32) * shade_arr
        out = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
        out = Image.alpha_composite(out.convert("RGBA"), layer).convert("RGB")
        return np.asarray(out)
