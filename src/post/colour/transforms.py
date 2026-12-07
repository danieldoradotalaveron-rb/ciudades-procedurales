"""Display transform and ASC CDL operators."""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray


def _image(image: ArrayLike) -> NDArray[np.float32]:
    value = np.asarray(image, dtype=np.float32)
    if value.ndim < 1 or value.shape[-1] != 3:
        raise ValueError("expected float RGB values with a final dimension of 3")
    return value


def aces_fitted(image: ArrayLike) -> NDArray[np.float32]:
    """Apply the compact ACES filmic fit to a linear RGB image.

    This is the common Narkowicz fitted curve, not a full OCIO/ACES RRT+ODT.
    """

    value = np.maximum(_image(image), 0.0)
    a, b, c, d, e = 2.51, 0.03, 2.43, 0.59, 0.14
    mapped = (value * (a * value + b)) / (value * (c * value + d) + e)
    return np.clip(mapped, 0.0, 1.0).astype(np.float32)


def asc_cdl(
    image: ArrayLike,
    *,
    slope: ArrayLike = (1.0, 1.0, 1.0),
    offset: ArrayLike = (0.0, 0.0, 0.0),
    power: ArrayLike = (1.0, 1.0, 1.0),
    saturation: float = 1.0,
) -> NDArray[np.float32]:
    """Apply slope/offset/power followed by ASC saturation in linear RGB."""

    value = _image(image)
    slope_v = np.asarray(slope, dtype=np.float32)
    offset_v = np.asarray(offset, dtype=np.float32)
    power_v = np.asarray(power, dtype=np.float32)
    if slope_v.shape != (3,) or offset_v.shape != (3,) or power_v.shape != (3,):
        raise ValueError("slope, offset and power must each contain three values")
    if np.any(power_v <= 0):
        raise ValueError("ASC CDL power values must be positive")
    sop = np.maximum(value * slope_v + offset_v, 0.0) ** power_v
    luma = np.sum(sop * np.array((0.2126, 0.7152, 0.0722), dtype=np.float32), axis=-1, keepdims=True)
    return (luma + float(saturation) * (sop - luma)).astype(np.float32)
