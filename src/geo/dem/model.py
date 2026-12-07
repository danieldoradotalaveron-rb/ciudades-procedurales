"""Data model shared by the DEM adapters and processing operations."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
from numpy.typing import NDArray


FloatGrid = NDArray[np.float32]


@dataclass(frozen=True, slots=True)
class Heightfield:
    """A north-up elevation grid whose values and resolution are in metres.

    The first six attributes are the public interchange contract. ``_crs`` and
    ``_transform`` are deliberately private transport metadata used to make
    reprojection exact; callers should not rely on them or serialize them.
    ``_transform`` contains the six coefficients of an affine transform mapping
    pixel corner coordinates ``(column, row)`` to the grid CRS.
    """

    array: FloatGrid
    res_m: float
    origin_lat: float
    origin_lon: float
    source: str
    license: str
    _crs: str | None = field(default=None, repr=False, compare=False)
    _transform: tuple[float, float, float, float, float, float] | None = field(
        default=None, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        grid = np.asarray(self.array, dtype=np.float32)
        if grid.ndim != 2 or min(grid.shape) < 1:
            raise ValueError("array must be a non-empty float32[H, W] grid")
        if not np.isfinite(self.res_m) or self.res_m <= 0:
            raise ValueError("res_m must be finite and greater than zero")
        if not -90.0 <= self.origin_lat <= 90.0:
            raise ValueError("origin_lat must be in [-90, 90]")
        if not -180.0 <= self.origin_lon <= 180.0:
            raise ValueError("origin_lon must be in [-180, 180]")
        if self._transform is not None and len(self._transform) != 6:
            raise ValueError("_transform must contain six affine coefficients")
        object.__setattr__(self, "array", np.ascontiguousarray(grid))
        object.__setattr__(self, "res_m", float(self.res_m))
        object.__setattr__(self, "origin_lat", float(self.origin_lat))
        object.__setattr__(self, "origin_lon", float(self.origin_lon))

    @property
    def shape(self) -> tuple[int, int]:
        return self.array.shape

    def with_array(self, array: Any) -> "Heightfield":
        """Return a copy with replacement samples and unchanged provenance."""

        return replace(self, array=np.asarray(array, dtype=np.float32))
