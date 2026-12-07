"""Small vectorized signed-distance-function toolkit."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
from numpy.typing import NDArray


Points = NDArray[np.floating]


def sphere(points: Points, centre, radius: float) -> NDArray[np.float64]:
    p = np.asarray(points, dtype=np.float64) - np.asarray(centre, dtype=np.float64)
    return np.linalg.norm(p, axis=-1) - float(radius)


def ellipsoid(points: Points, centre, radii) -> NDArray[np.float64]:
    """Stable approximate ellipsoid SDF with an exact zero isosurface."""

    p = np.asarray(points, dtype=np.float64) - np.asarray(centre, dtype=np.float64)
    r = np.asarray(radii, dtype=np.float64)
    if r.shape != (3,) or np.any(r <= 0):
        raise ValueError("ellipsoid radii must be three positive numbers")
    return (np.linalg.norm(p / r, axis=-1) - 1.0) * float(r.min())


def rounded_box(
    points: Points, centre, half_size, radius: float
) -> NDArray[np.float64]:
    p = np.asarray(points, dtype=np.float64) - np.asarray(centre, dtype=np.float64)
    half = np.asarray(half_size, dtype=np.float64)
    radius = float(radius)
    q = np.abs(p) - half + radius
    outside = np.linalg.norm(np.maximum(q, 0.0), axis=-1)
    inside = np.minimum(np.max(q, axis=-1), 0.0)
    return outside + inside - radius


def cylinder_z(
    points: Points, centre, radius: float, half_height: float
) -> NDArray[np.float64]:
    p = np.asarray(points, dtype=np.float64) - np.asarray(centre, dtype=np.float64)
    q = np.stack(
        (np.linalg.norm(p[..., :2], axis=-1) - radius, np.abs(p[..., 2]) - half_height),
        axis=-1,
    )
    return np.linalg.norm(np.maximum(q, 0.0), axis=-1) + np.minimum(
        np.max(q, axis=-1), 0.0
    )


def torus_z(points: Points, centre, major: float, minor: float) -> NDArray[np.float64]:
    p = np.asarray(points, dtype=np.float64) - np.asarray(centre, dtype=np.float64)
    q = np.stack((np.linalg.norm(p[..., :2], axis=-1) - major, p[..., 2]), axis=-1)
    return np.linalg.norm(q, axis=-1) - minor


def torus_x(points: Points, centre, major: float, minor: float) -> NDArray[np.float64]:
    p = np.asarray(points, dtype=np.float64) - np.asarray(centre, dtype=np.float64)
    q = np.stack(
        (np.linalg.norm(p[..., 1:3], axis=-1) - major, p[..., 0]), axis=-1
    )
    return np.linalg.norm(q, axis=-1) - minor


def capsule(points: Points, start, end, radius: float) -> NDArray[np.float64]:
    p = np.asarray(points, dtype=np.float64)
    a = np.asarray(start, dtype=np.float64)
    b = np.asarray(end, dtype=np.float64)
    segment = b - a
    denominator = float(np.dot(segment, segment))
    if denominator <= 0:
        return sphere(p, a, radius)
    relative = p - a
    t = np.clip(np.sum(relative * segment, axis=-1) / denominator, 0.0, 1.0)
    nearest = a + t[..., None] * segment
    return np.linalg.norm(p - nearest, axis=-1) - float(radius)


def union(fields: Iterable[NDArray[np.floating]]) -> NDArray[np.float64]:
    values = tuple(np.asarray(field, dtype=np.float64) for field in fields)
    if not values:
        raise ValueError("union requires at least one SDF")
    result = values[0]
    for value in values[1:]:
        result = np.minimum(result, value)
    return result
