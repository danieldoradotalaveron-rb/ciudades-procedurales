"""The CPU half of a frame: AOVs (src/rendering/aov.py) -> the delivered art frame.

Pixel art (classes, grade, palette, dither), phone read, tower glitch, the x2 nearest upscale and the type. It
needs no GL context, so a look / palette / text change re-runs over the AOV cache without the GPU.
"""
from __future__ import annotations

import numpy as np

from src.compositor.mobile_read import mobile_read
from src.compositor.pixelart import PixelArtCompositor
from src.compositor.tower_glitch import tower_glitch
from src.typography.multilingual import MultilingualTextLayer as TextLayer   # nine languages; same API as TextLayer


def _register_library_classes(cfg):
    """Pixel-art classes of the scene's plugin layers (LibraryLayer.pixel_classes: {material id: "thin" | "arch"})."""
    from src.compositor import pixelart
    from src.layers import REGISTRY, LibraryLayer, layer_names
    for name in layer_names(cfg):
        cls = REGISTRY[name]
        if issubclass(cls, LibraryLayer):
            for m, c in cls.pixel_classes.items():
                (pixelart.THIN_MATS if c == "thin" else pixelart.ARCH_MATS).add(int(m))


class PostPipeline:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.px = int(cfg["output"].get("pixel_scale", 1))          # output pixels per art pixel
        _register_library_classes(cfg)
        self.pix = PixelArtCompositor(cfg)
        self.text = TextLayer(cfg)
        # text.bake false -> frames are written text-free (src/typography/loops.py composites one language per loop)
        self.bake_text = bool(cfg["text"].get("bake", True))

    def _effects(self):
        if getattr(self, "_fx", None) is None:
            from src.architecture.city import load_features
            from src.rendering.effects_runtime import EffectsRuntime
            self._fx = EffectsRuntime(self.cfg, load_features())
        return self._fx

    def process(self, aov, with_text=True):
        """aov: {"hdr", "gbuf", "T", "t"} -> (RGB uint8 at output resolution, class map)."""
        hdr, gbuf, T, t = aov["hdr"], aov["gbuf"], aov["T"], aov["t"]
        img, cls = self.pix.process(hdr, gbuf, T, t=t)
        # Leaflets that would paint the iron are dropped in 3D (leaflet_hits_tower in
        # hero_pass and weather.leaflets). Do not darken a screen-space tower mask:
        # a dilated halo reads as a hand-drawn outline in the smoke.
        # art-grid phone read (grading.mobile), before the glitch, the x2 upscale and the type
        img = mobile_read(img, gbuf, T, self.cfg)
        img = tower_glitch(img, gbuf, T, t, self.cfg)   # 6.8-7.3 s: the tower flickers 'digital' (art grid, pre-text)
        from src.event_types import has_effects
        if has_effects(self.cfg):                     # scene.json::effects with a post.py (src/rendering/effects_runtime.py)
            img = self._effects().post(img, aov, t)
        if self.px > 1:                                   # true pixel art: nearest upscale
            img = np.repeat(np.repeat(img, self.px, axis=0), self.px, axis=1)
            cls = np.repeat(np.repeat(cls, self.px, axis=0), self.px, axis=1)
        if with_text and self.bake_text:
            img = self.text.render(img, t)
        return img, cls
