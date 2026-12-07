"""Deprecated compatibility wrapper; use :mod:`src.procgen.fountain`.

``generate_cibeles(...)`` is ``generate_fountain(load_preset("cibeles"))`` with
the legacy ``CibelesParameters`` overrides applied. The geometry now lives in
``presets/landmarks/fountain/cibeles.json``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

import numpy as np
from numpy.typing import NDArray

from .fountain import FountainParams, fountain_sdf, generate_fountain, load_preset
from .mesh import Mesh


@dataclass(frozen=True, slots=True)
class CibelesParameters:
    """Deprecated. Dimensions are metres and match the preset by default."""

    scale: float = 1.0
    basin_diameter_m: float = 21.0
    sculpture_length_m: float = 12.5
    sculpture_width_m: float = 4.7
    sculpture_height_m: float = 5.5
    rim_height_m: float = 0.65
    material: str = "cibeles_stone"

    def __post_init__(self) -> None:
        dimensions = (
            self.scale,
            self.basin_diameter_m,
            self.sculpture_length_m,
            self.sculpture_width_m,
            self.sculpture_height_m,
            self.rim_height_m,
        )
        if not np.isfinite(dimensions).all() or min(dimensions) <= 0:
            raise ValueError("Cibeles dimensions and scale must be finite and positive")
        if not self.material.strip():
            raise ValueError("material must be non-empty")


def _to_fountain(parameters: CibelesParameters | None) -> FountainParams:
    base = load_preset("cibeles")
    p = parameters or CibelesParameters()
    return replace(
        base,
        basin=replace(base.basin, diameter_m=p.basin_diameter_m, height_m=p.rim_height_m),
        sculpture_size_m=(p.sculpture_width_m, p.sculpture_length_m, p.sculpture_height_m),
        scale=p.scale,
        material=p.material,
    )


def cibeles_sdf(
    points: NDArray[np.floating],
    parameters: CibelesParameters | None = None,
) -> NDArray[np.float64]:
    """Deprecated: evaluate the preset SDF; negative samples are inside stone."""

    return fountain_sdf(points, _to_fountain(parameters))


def generate_cibeles(
    parameters: CibelesParameters | None = None,
    *,
    grid_size: int | Sequence[int] = (112, 112, 64),
) -> Mesh:
    """Deprecated: ``generate_fountain(load_preset("cibeles"))``."""

    return generate_fountain(_to_fountain(parameters), grid_size=grid_size)
