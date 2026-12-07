"""Procedural graffiti decals for the statue pedestal (RGBA, straight alpha).

Three 192x96 sprays with INVENTED generic slogans / marks (no real logos or symbols):
    0  "NON"  + a crossed circle
    1  "ASSEZ" underlined, drips
    2  "ÉGALITÉ" with an arrow
Written to assets/textures/press_graffiti_{0,1,2}.png and stacked into
assets/textures/press_graffiti_atlas.png (rows top->bottom = 0,1,2) which the GLSL
branch of material 64 samples with v' = (row + v) / 3.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.core.common import ROOT, rng

TEX_DIR = ROOT / "assets" / "textures"
W, H = 192, 96
N_DECALS = 3
SLOGANS = [("NON", "circle"), ("ASSEZ", "underline"), ("ÉGALITÉ", "arrow")]
INKS = [(0.86, 0.12, 0.10), (0.08, 0.08, 0.09), (0.86, 0.12, 0.10)]      # red spray, black spray, red spray


def _font(size):
    for name in ("ArchivoNarrow-Bold.ttf", "ArchivoNarrow[wght].ttf", "IBMPlexSansCondensed-Bold.ttf"):
        p = ROOT / "assets" / "fonts" / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _spray(idx: int) -> np.ndarray:
    r = rng(1830, 77, idx)
    text, mark = SLOGANS[idx]
    ink = np.array(INKS[idx])
    layer = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(layer)
    font = _font(64 if len(text) <= 3 else (52 if len(text) <= 5 else 40))
    bbox = d.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    ox = (W - tw) / 2 - bbox[0] + r.normal(0, 3)
    oy = (H - th) / 2 - bbox[1] + r.normal(0, 3) - (6 if mark == "underline" else 0)
    # hand-sprayed: a few jittered passes and a slight tilt
    for k in range(5):
        jitter = (r.normal(0, 1.2), r.normal(0, 1.2))
        d.text((ox + jitter[0], oy + jitter[1]), text, font=font, fill=int(140 + 20 * k))
    if mark == "circle":
        cx, cy, rad = W - 30, 30, 20
        d.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), outline=255, width=5)
        d.line((cx - rad * 0.7, cy + rad * 0.7, cx + rad * 0.7, cy - rad * 0.7), fill=255, width=5)
    elif mark == "underline":
        d.line((ox - 4, oy + th + 16, ox + tw + 6, oy + th + 10), fill=255, width=6)
        for _ in range(4):  # drips
            x = ox + r.uniform(0, tw); y0 = oy + th + 14
            d.line((x, y0, x + r.normal(0, 1), y0 + r.uniform(8, 26)), fill=200, width=3)
    elif mark == "arrow":
        x0, y0 = 14, H - 16
        d.line((x0, y0, x0 + 46, y0 - 22), fill=255, width=6)
        d.line((x0 + 46, y0 - 22, x0 + 30, y0 - 24), fill=255, width=6)
        d.line((x0 + 46, y0 - 22, x0 + 42, y0 - 8), fill=255, width=6)
    layer = layer.rotate(r.uniform(-4, 4), resample=Image.BILINEAR, expand=False)
    a = np.asarray(layer.filter(ImageFilter.GaussianBlur(0.8)), np.float32) / 255.0
    # spray texture: overspray halo + grainy dropout
    halo = np.asarray(layer.filter(ImageFilter.GaussianBlur(4.0)), np.float32) / 255.0
    a = np.clip(a + 0.35 * halo, 0, 1)
    grain = r.random((H, W)).astype(np.float32)
    a = a * (0.75 + 0.25 * grain)
    a = np.where(grain < 0.06, a * 0.4, a)
    rgb = np.ones((H, W, 3), np.float32) * ink[None, None]
    rgb *= (0.85 + 0.3 * r.random((H, W, 1)).astype(np.float32))
    out = np.concatenate([np.clip(rgb, 0, 1), a[..., None]], axis=-1)
    return (out * 255 + 0.5).astype(np.uint8)


def build_graffiti(write=True) -> np.ndarray:
    """Return the (3H, W, 4) uint8 atlas; also writes the individual PNGs and the atlas."""
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    tiles = [_spray(i) for i in range(N_DECALS)]
    atlas = np.concatenate(tiles, axis=0)
    if write:
        for i, t in enumerate(tiles):
            Image.fromarray(t, "RGBA").save(TEX_DIR / f"press_graffiti_{i}.png")
        Image.fromarray(atlas, "RGBA").save(TEX_DIR / "press_graffiti_atlas.png")
    return atlas


def load_graffiti_atlas() -> np.ndarray:
    """(3H, W, 4) uint8 RGBA, straight alpha; builds the files on first use."""
    p = TEX_DIR / "press_graffiti_atlas.png"
    if not p.exists():
        return build_graffiti(write=True)
    return np.asarray(Image.open(p).convert("RGBA"), np.uint8)


# --------------------------------------------------------------------------- the vest
VW, VH = 384, 288                      # front panel 2.25 x 1.65 m
VEST_LINES = ("LA RÉPUBLIQUE", "MUTILE", "SES ENFANTS")   # invented, in the spirit of the reference
HIVIS = np.array([0.72, 0.95, 0.10])   # fluorescent yellow-green (see HIVIS in shader_snippets.glsl)
BAND = np.array([0.55, 0.56, 0.58])
BANDS = ((0.42, 0.50), (0.70, 0.79))   # rows from the top, aligned with the band geometry of the shell


def _bold_font(size):
    for name in ("IBMPlexSansCondensed-Bold.ttf", "ArchivoNarrow-Bold.ttf", "NotoSansCondensed-Bold.ttf"):
        p = ROOT / "assets" / "fonts" / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except OSError:
                continue
    return ImageFont.load_default()


def build_vest(write=True) -> np.ndarray:
    """RGBA (VH, VW, 4) uint8: hi-vis yellow panel, two retro-reflective bands, the slogan in
    brushed black capitals (noise-roughened edges, drips). Linear-ish colours as used by the shader."""
    r = rng(1830, 78)
    # base: hi-vis with mottling, dirt streaks towards the hem
    yy, xx = np.mgrid[0:VH, 0:VW].astype(np.float32)
    mottle = 0.94 + 0.08 * np.asarray(Image.fromarray((r.random((VH // 8, VW // 8)) * 255).astype(np.uint8)).resize((VW, VH), Image.BILINEAR), np.float32) / 255
    rgb = HIVIS[None, None] * mottle[..., None]
    dirt = np.clip((yy / VH - 0.55) / 0.45, 0, 1)[..., None] * r.random((VH, 1, 1)) * 0.25
    rgb = rgb * (1 - dirt) + np.array([0.25, 0.2, 0.08])[None, None] * dirt
    for a, b in BANDS:
        m = ((yy / VH > a) & (yy / VH < b)).astype(np.float32)
        m *= 0.85 + 0.15 * (r.random((VH, VW)) > 0.1)
        rgb = rgb * (1 - m[..., None]) + BAND[None, None] * m[..., None]
    # slogan: three lines, each on a slightly tilted baseline, brush texture
    layer = Image.new("L", (VW * 2, VH * 2), 0)
    d = ImageDraw.Draw(layer)
    rows = (0.19, 0.50, 0.81)
    for line, cy in zip(VEST_LINES, rows):
        size = 150
        font = _bold_font(size)
        bb = d.textbbox((0, 0), line, font=font)
        while bb[2] - bb[0] > VW * 2 * 0.80:
            size -= 4; font = _bold_font(size); bb = d.textbbox((0, 0), line, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        tile = Image.new("L", (tw + 40, th + 40), 0)
        ImageDraw.Draw(tile).text((20 - bb[0], 20 - bb[1]), line, font=font, fill=255)
        tile = tile.rotate(r.uniform(-2.5, 2.5), resample=Image.BILINEAR, expand=True)
        ox = int(VW - tile.width / 2 + r.normal(0, 6)); oy = int(cy * VH * 2 - tile.height / 2)
        layer.paste(tile, (ox, oy), tile)
    a = np.asarray(layer.resize((VW, VH), Image.LANCZOS), np.float32) / 255.0
    # brush roughening: coarse noise eats the edges, fine streaks thin the strokes, a few drips
    coarse = np.asarray(Image.fromarray((r.random((VH // 6, VW // 6)) * 255).astype(np.uint8)).resize((VW, VH), Image.BILINEAR), np.float32) / 255
    streak = np.asarray(Image.fromarray((r.random((VH, VW // 24)) * 255).astype(np.uint8)).resize((VW, VH), Image.BILINEAR), np.float32) / 255
    a = np.clip(a * 1.35 - 0.25 - 0.35 * (coarse - 0.5) - 0.18 * (streak - 0.5), 0, 1)
    a = np.where(a > 0.45, 0.92, a * 0.5)
    drips = np.zeros((VH, VW), np.float32)
    for _ in range(14):
        x = int(r.uniform(20, VW - 20))
        col = a[:, x]
        ys = np.where(col > 0.5)[0]
        if len(ys) == 0:
            continue
        y0 = int(ys.max()); L = int(r.uniform(6, 30))
        drips[y0:min(VH, y0 + L), max(0, x - 1):x + 1] = np.linspace(1, 0.3, min(VH, y0 + L) - y0)[:, None]
    a = np.clip(a + drips, 0, 1)
    ink = np.array([0.04, 0.035, 0.03])[None, None] * (0.8 + 0.4 * r.random((VH, VW, 1)))
    rgb = rgb * (1 - a[..., None]) + ink * a[..., None]
    out = np.concatenate([np.clip(rgb, 0, 1), np.ones((VH, VW, 1), np.float32)], axis=-1)
    out = (out * 255 + 0.5).astype(np.uint8)
    if write:
        TEX_DIR.mkdir(parents=True, exist_ok=True)
        Image.fromarray(out, "RGBA").save(TEX_DIR / "press_vest.png")
    return out


def load_vest() -> np.ndarray:
    p = TEX_DIR / "press_vest.png"
    if not p.exists():
        return build_vest(write=True)
    return np.asarray(Image.open(p).convert("RGBA"), np.uint8)


def ensure_textures():
    load_vest(); load_graffiti_atlas()


if __name__ == "__main__":
    build_graffiti(); build_vest()
    print("[press] wrote", [str(TEX_DIR / f"press_graffiti_{i}.png") for i in range(N_DECALS)], str(TEX_DIR / "press_vest.png"))
