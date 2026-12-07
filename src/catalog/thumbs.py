"""Silhouette thumbnails of procedural meshes: numpy orthographic projection, filled with PIL.

Degrades gracefully: ``landmark_mesh`` returns None when scikit-image (needed by the SDF generators) is missing and
``silhouette`` returns None when PIL is missing, so the catalog is still built, without images.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

VIEWS = {"front": (0, 2), "side": (1, 2)}      # (horizontal axis, vertical axis); Z is up


def project(positions: np.ndarray, size: int = 160, margin: float = 0.08, view: str = "front") -> np.ndarray:
    """Orthographic projection to pixel coordinates (N, 2) in a size x size square, aspect kept, base on the floor."""
    h, v = VIEWS[view]
    pts = np.asarray(positions, float)[:, [h, v]]
    lo, hi = pts.min(0), pts.max(0)
    span = float(max((hi - lo).max(), 1e-9))
    scale = size * (1 - 2 * margin) / span
    out = (pts - lo) * scale
    out[:, 0] += (size - (hi[0] - lo[0]) * scale) / 2
    out[:, 1] = size - size * margin - out[:, 1]          # image y grows downwards
    return out


def silhouette(mesh, size: int = 160, view: str = "front"):
    """PIL image (L, black shape on white) of the mesh seen from ``view``; None without PIL."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    xy = project(mesh.positions, size, view=view)
    img = Image.new("L", (size, size), 255)
    draw = ImageDraw.Draw(img)
    tris = xy[np.asarray(mesh.faces)]
    for tri in tris:
        draw.polygon([tuple(p) for p in tri], fill=0)
    return img


def _spire(doc):
    from src.procgen import spire_cluster
    return spire_cluster(doc["spire_cluster"], grid_step_m=2.0)


def _dome(doc):
    from src.procgen.dome import DomeParameters, generate_dome
    return generate_dome(DomeParameters.from_dict(doc), grid_size=64)


def _lattice(doc):
    from src.procgen.lattice_tower import LatticeTowerParams, generate_lattice_tower
    return generate_lattice_tower(LatticeTowerParams.from_dict(doc), grid_size=160)


def _bridge(doc):
    from src.procgen.bridge import BridgeParameters, generate_bridge
    return generate_bridge(BridgeParameters.from_dict(doc))


def _fountain(doc):
    from src.procgen.fountain import FountainParams, generate_fountain
    return generate_fountain(FountainParams.from_dict(doc), grid_size=(64, 64, 40))


BUILDERS = {"spire_cluster": _spire, "dome": _dome, "lattice_tower": _lattice, "bridge": _bridge,
            "fountain": _fountain}


def landmark_mesh(generator: str, doc: dict):
    """Mesh of a landmark preset, or None when the generator is unknown or scikit-image is missing."""
    build = BUILDERS.get(generator)
    if build is None:
        return None
    try:
        return build(doc)
    except RuntimeError:                                   # missing optional dependency
        return None


def thumbnail(generator: str, doc: dict, dest: Path, size: int = 160) -> str | None:
    """Write the silhouette PNG of a preset to ``dest``; returns a reason when it could not be made, else None."""
    try:
        mesh = landmark_mesh(generator, doc)
    except Exception as exc:                               # a bad preset must not stop the catalog
        return f"{type(exc).__name__}: {exc}"
    if mesh is None:
        return "no thumbnail (generator unavailable or scikit-image missing)"
    img = silhouette(mesh, size)
    if img is None:
        return "no thumbnail (PIL missing)"
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest)
    return None
