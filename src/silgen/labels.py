"""Label canvases drawn in lockstep with the silhouette: instance, class and layer maps of every keyframe.

A `Recorder` is shared by the three keyframes of a sequence: objects get their id the first time they are created
(`begin`) and the creation order is the same in every keyframe (same seeds), so an object keeps its id: that is the
correspondence between keys. WHITE draws (holes cut through everything below, as in the silhouette) paint 0 on every
canvas, so `instances > 0` is exactly the silhouette.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from src.pipeline.classes import CLASS_ID, CLASSES

from .draw import H, W

# Pseudo-depth: one band per drawing layer, far to near (the painter's order of the generator).
LAYERS = ("sky", "skyline_back", "skyline_mid", "skyline_front", "hero", "scenery", "ground", "foreground")
LAYER_ID = {n: i + 1 for i, n in enumerate(LAYERS)}      # 0 = nothing drawn


class Recorder:
    def __init__(self):
        self.table: dict[str, dict] = {}                  # name -> {id, class, layer, order}
        self.start_frame()

    def start_frame(self) -> None:
        self.inst = Image.new('I', (W, H), 0)
        self.cls = Image.new('L', (W, H), CLASS_ID["sky"])
        self.layer = Image.new('L', (W, H), 0)
        self._di, self._dc, self._dl = (ImageDraw.Draw(self.inst), ImageDraw.Draw(self.cls),
                                        ImageDraw.Draw(self.layer))
        self._count: dict[str, int] = {}
        self._cur = (0, 0, 0)
        self.last = ""

    def begin(self, prefix: str, cls: str, layer: str) -> int:
        """Starts the next object `prefix<k>` (k counts per prefix within the frame); returns its stable id."""
        k = self._count.get(prefix, 0)
        self._count[prefix] = k + 1
        name = f"{prefix}{k}"
        if name not in self.table:
            self.table[name] = {"id": len(self.table) + 1, "class": cls, "layer": layer, "order": len(self.table)}
        e = self.table[name]
        if (e["class"], e["layer"]) != (cls, layer):
            raise ValueError(f"{name}: class/layer changed between keyframes")
        self._cur = (e["id"], CLASS_ID[cls], LAYER_ID[layer])
        self.last = name
        return e["id"]

    def targets(self, c: int):
        """(draw, fill) pairs for a silhouette colour: figure = the current object, ground (255) = background."""
        i, k, l = self._cur if c == 0 else (0, CLASS_ID["sky"], 0)
        yield self._di, i
        yield self._dc, k
        yield self._dl, l

    def arrays(self) -> dict[str, np.ndarray]:
        return {"instances": np.asarray(self.inst).astype(np.uint16), "classes": np.asarray(self.cls),
                "layers": np.asarray(self.layer)}


def instance_stats(instances: np.ndarray, table: dict[str, dict]) -> dict[int, dict]:
    """Visible pixels, bounding box [x0, y0, x1, y1] and centroid of each id present in one frame."""
    out = {}
    for e in table.values():
        ys, xs = np.nonzero(instances == e["id"])
        if len(xs):
            out[e["id"]] = {"area": int(len(xs)), "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
                            "centroid": [round(float(xs.mean()), 1), round(float(ys.mean()), 1)]}
    return out


__all__ = ["Recorder", "instance_stats", "LAYERS", "LAYER_ID", "CLASSES"]
