"""Per-frame masks for the evaluation (src/metrics): what is the focus, where is the type.

    focus_mask(aov, cfg)        bool (H, W) at art resolution: landmark pixels (G-buffer material) visible through the
                                smoke (transmittance >= `min_T`); also returns the raw coverage
    text_mask(cfg, t, loop=0)   bool (H, W) at output resolution: pixels the statement covers at time t

The focus is the hero landmark: its material ids come from `scene.json::focus.materials`, default the core landmark
materials (src/architecture/city.py MATERIALS "tower", "tower_lamp").
"""
from __future__ import annotations

import numpy as np

LANDMARK_MATERIALS = (8, 20)


def focus_materials(cfg) -> tuple[int, ...]:
    if "materials" in cfg.get("focus", {}):
        return tuple(int(m) for m in cfg["focus"]["materials"])
    from src.architecture.landmarks import hero_materials
    return hero_materials(cfg) or LANDMARK_MATERIALS


def focus_mask(aov: dict, cfg: dict, min_T: float = 0.35):
    """(visible, coverage): bool masks at art resolution (output / pixel_scale) from an AOV dict
    (src/rendering/aov.load or FrameContext.render_aov)."""
    import cv2
    o = cfg["output"]
    px = int(o.get("pixel_scale", 1))
    W, H = o["width"] // px, o["height"] // px
    mat = aov["gbuf"][1][..., 3]
    hit = np.zeros(mat.shape, bool)
    for m in focus_materials(cfg):
        hit |= np.abs(mat - m) < 0.5
    T = aov.get("T")
    vis = hit & (T >= min_T) if T is not None else hit
    cov = cv2.resize(hit.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA) > 0.25
    seen = cv2.resize(vis.astype(np.float32), (W, H), interpolation=cv2.INTER_AREA) > 0.25
    return seen, cov


_TEXT = {}


def text_mask(cfg: dict, t: float, loop_index: int = 0, level: int = 0) -> np.ndarray:
    """Pixels the statement covers at time t, at output resolution. level 0 keeps the soft scrim around the type;
    a level of ~8 keeps the glyphs only."""
    key = id(cfg)
    if key not in _TEXT:
        from src.typography.multilingual import MultilingualTextLayer
        _TEXT.clear()
        _TEXT[key] = MultilingualTextLayer(cfg)
    layer = _TEXT[key]
    o = cfg["output"]
    blank = np.zeros((o["height"], o["width"], 3), np.uint8)
    if not layer.is_visible(t):
        return np.zeros(blank.shape[:2], bool)
    return layer.render(blank, t, loop_index=loop_index).max(axis=-1) > level
