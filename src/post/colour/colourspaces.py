"""Small, dependency-free sRGB and Oklab conversions."""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray


FloatArray = NDArray[np.float32]


def _float_rgb(rgb: ArrayLike) -> FloatArray:
    value = np.asarray(rgb, dtype=np.float32)
    if value.shape[-1:] != (3,):
        raise ValueError("expected an RGB array with a final dimension of 3")
    return value


def srgb_to_linear(rgb: ArrayLike) -> FloatArray:
    value = _float_rgb(rgb)
    result = np.where(value <= 0.04045, value / 12.92, ((value + 0.055) / 1.055) ** 2.4)
    return result.astype(np.float32)


def linear_to_srgb(rgb: ArrayLike) -> FloatArray:
    value = _float_rgb(rgb)
    positive = np.maximum(value, 0.0)
    result = np.where(positive <= 0.0031308, 12.92 * positive, 1.055 * positive ** (1.0 / 2.4) - 0.055)
    return result.astype(np.float32)


def linear_rgb_to_oklab(rgb: ArrayLike) -> FloatArray:
    value = _float_rgb(rgb)
    l = 0.4122214708 * value[..., 0] + 0.5363325363 * value[..., 1] + 0.0514459929 * value[..., 2]
    m = 0.2119034982 * value[..., 0] + 0.6806995451 * value[..., 1] + 0.1073969566 * value[..., 2]
    s = 0.0883024619 * value[..., 0] + 0.2817188376 * value[..., 1] + 0.6299787005 * value[..., 2]
    l_, m_, s_ = np.cbrt(l), np.cbrt(m), np.cbrt(s)
    return np.stack(
        (
            0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
        ),
        axis=-1,
    ).astype(np.float32)


def oklab_to_linear_rgb(lab: ArrayLike) -> FloatArray:
    value = _float_rgb(lab)
    ll = value[..., 0] + 0.3963377774 * value[..., 1] + 0.2158037573 * value[..., 2]
    mm = value[..., 0] - 0.1055613458 * value[..., 1] - 0.0638541728 * value[..., 2]
    ss = value[..., 0] - 0.0894841775 * value[..., 1] - 1.2914855480 * value[..., 2]
    l, m, s = ll**3, mm**3, ss**3
    return np.stack(
        (
            4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
        ),
        axis=-1,
    ).astype(np.float32)
