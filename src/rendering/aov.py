"""AOV cache: per frame, what the CPU post (src/compositor/post.py) reads from the GPU render.

    hdr    (H, W, 3) float32   linear colour after the volumetric composite and the loop cross-dissolve
    mat    (H, W)    float16   material id (G-buffer normal.w); the readback is half float, so this is lossless
    emis   (H, W, 4) float16   emission rgb + view depth (G-buffer emis), lossless for the same reason
    T      (H, W)    float32   volumetric transmittance (absent in the blocking stage)
    t      scalar               film time (s)

Albedo and misc are not stored: nothing after the GPU reads them. `load` rebuilds the arrays in the layout the
direct path hands to `PostPipeline`, so post over the cache is bit-identical to rendering straight through.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np


def save(path: Path, aov: dict, compress: bool = False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    g = aov["gbuf"]
    arrays = {"hdr": np.ascontiguousarray(aov["hdr"][..., :3], np.float32),
              "mat": g[1][..., 3].astype(np.float16), "emis": g[2].astype(np.float16),
              "t": np.float64(aov["t"])}
    if aov.get("T") is not None:
        arrays["T"] = np.asarray(aov["T"], np.float32)
    tmp = path.with_name(path.stem + ".tmp.npz")
    (np.savez_compressed if compress else np.savez)(tmp, **arrays)
    tmp.replace(path)                                   # atomic: a crashed write never looks like a cached frame


def load(path: Path) -> dict:
    d = np.load(path)
    H, W = d["mat"].shape
    hdr = np.zeros((H, W, 4), np.float32)
    hdr[..., :3] = d["hdr"]
    normal = np.zeros((H, W, 4), np.float32)
    normal[..., 3] = d["mat"]
    gbuf = [None, normal, d["emis"].astype(np.float32), None]
    T = d["T"] if "T" in d.files else None
    return {"hdr": hdr, "gbuf": gbuf, "T": T, "t": float(d["t"])}
