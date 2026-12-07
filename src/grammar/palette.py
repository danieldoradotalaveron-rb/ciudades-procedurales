"""A reference image -> a ``pixel_art.palette`` override (A's `build_palette`): colours by k-means in Oklab (src/post/colour), sorted
and dealt into the ramp groups the engine lets a look replace (sky, neutral, cold, warmstone). Deterministic; the image only lends colour,
never shape (rule 1)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from src.post.colour.colourspaces import linear_to_srgb, srgb_to_linear
from src.post.colour.palettes import extract_palette

LUMA = np.array([0.2126, 0.7152, 0.0722])


def ramps_from_image(path: str | Path, count: int = 10) -> dict:
    im = Image.open(path).convert("RGB")
    im.thumbnail((128, 128))
    srgb = np.asarray(im, np.float32) / 255.0
    pal = linear_to_srgb(extract_palette(srgb_to_linear(srgb), min(count, len(np.unique(srgb.reshape(-1, 3), axis=0)))))
    pal = np.clip(np.asarray(pal, np.float64), 0.0, 1.0)
    L = pal @ LUMA
    warm = pal[:, 0] - pal[:, 2]
    chroma = pal.max(axis=1) - pal.min(axis=1)

    def pick(order, n):
        idx = list(order[:n])
        idx.sort(key=lambda i: L[i])                      # dark -> light
        out = [tuple(round(float(c), 4) for c in pal[i]) for i in idx]
        while len(out) < 2:
            out.append(out[-1])
        return out

    dark = np.argsort(L)
    return {"ramps": {"sky": pick(dark, 4), "neutral": pick(np.argsort(chroma), 4), "cold": pick(np.argsort(warm), 4),
                      "warmstone": pick(np.argsort(-warm), 5)}}
