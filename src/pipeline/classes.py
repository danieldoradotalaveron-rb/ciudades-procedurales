"""Semantic classes of a clay frame: what each pixel is, from the G-buffer material id. The key-fit optimiser (K1)
compares these against the three key silhouettes; the synthetic data for K3 pairs them with silhouettes.

    CLASSES = sky, ground, water, building, landmark, people, vehicle, detail, smoke

Blocking proxies (FrameContext.set_proxies) carry their class in their material (PROXY_MATERIALS), so the optimiser
can move a "smoke column" or a "crowd mass" without rebuilding the scene.
"""
from __future__ import annotations

import numpy as np

CLASSES = ("sky", "ground", "water", "building", "landmark", "people", "vehicle", "detail", "smoke")
CLASS_ID = {n: i for i, n in enumerate(CLASSES)}
PROXY_MATERIALS = {"landmark": 65, "people": 66, "smoke": 67, "detail": 68, "building": 69, "vehicle": 89}

_GROUPS = {
    "ground": (1, 2, 4, 14),
    "water": (3,),
    "building": (5, 6, 7, 16, 17, 18, 69),
    "landmark": (8, 19, 20, 24, 25, 26, 65),
    "people": (9, 10, 22, 23, 55, 70, 71, 72, 80, 81, 66, 98),
    "vehicle": (11, 12, 15, 21, 40, 41, 42, 43, 44, 45, 46, 47, 61, 60, 73, 74, 75, 76, 77, 78, 79, 89),
    "detail": tuple(range(13, 14)) + tuple(range(48, 60)) + (62, 63, 64, 82, 83, 84, 85, 86, 87) + tuple(range(90, 98))
              + (68,) + tuple(range(100, 200)),
    "smoke": (67,),
}
LUT = np.zeros(256, np.uint8)                       # material id -> class id (unknown ids count as detail)
LUT[:] = CLASS_ID["detail"]
LUT[0] = CLASS_ID["sky"]
for name, mats in _GROUPS.items():
    LUT[list(mats)] = CLASS_ID[name]


def class_map(material: np.ndarray, landmark_materials=()) -> np.ndarray:
    """uint8 class per pixel from a material buffer (float, e.g. FrameContext.render_viewport(with_material=True));
    landmark_materials (e.g. src.pipeline.masks.focus_materials(cfg)) are forced to the landmark class."""
    m = np.clip(np.rint(np.asarray(material, np.float32)), 0, 255).astype(np.uint8)
    out = LUT[m]
    for lm in landmark_materials:
        out[m == int(lm)] = CLASS_ID["landmark"]
    return out


def colourise(cmap: np.ndarray) -> np.ndarray:
    """RGB preview of a class map."""
    pal = np.array([[60, 64, 72], [120, 116, 106], [40, 70, 110], [170, 166, 160], [235, 205, 120], [220, 90, 70],
                    [90, 160, 200], [140, 120, 170], [200, 200, 210]], np.uint8)
    return pal[cmap]
