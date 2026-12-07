"""Small WGS84 polygon measurements with no geometry-engine dependency."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

EARTH_RADIUS_M = 6_371_008.8


def polygon_rings(geometry: Mapping[str, Any]) -> list[list[list[float]]]:
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates", [])
    if kind == "Polygon":
        return [ring for ring in coordinates if len(ring) >= 3]
    if kind == "MultiPolygon":
        return [ring for polygon in coordinates for ring in polygon if len(ring) >= 3]
    raise ValueError(f"footprint geometry must be Polygon or MultiPolygon, got {kind!r}")


def _polygon_parts(geometry: Mapping[str, Any]) -> list[list[list[list[float]]]]:
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates", [])
    if kind == "Polygon":
        return [coordinates]
    if kind == "MultiPolygon":
        return list(coordinates)
    raise ValueError(f"footprint geometry must be Polygon or MultiPolygon, got {kind!r}")


def geometry_points(geometry: Mapping[str, Any]) -> np.ndarray:
    rings = polygon_rings(geometry)
    if not rings:
        raise ValueError("footprint geometry has no polygon rings")
    return np.asarray([point[:2] for ring in rings for point in ring], dtype=np.float64)


def centroid_lonlat(geometry: Mapping[str, Any]) -> tuple[float, float]:
    points = geometry_points(geometry)
    mean = points.mean(axis=0)
    return float(mean[0]), float(mean[1])


def _local_ring(ring: Sequence[Sequence[float]], origin: tuple[float, float]) -> np.ndarray:
    lon0, lat0 = origin
    coords = np.asarray([point[:2] for point in ring], dtype=np.float64)
    x = np.deg2rad(coords[:, 0] - lon0) * EARTH_RADIUS_M * math.cos(math.radians(lat0))
    y = np.deg2rad(coords[:, 1] - lat0) * EARTH_RADIUS_M
    return np.column_stack((x, y))


def area_perimeter_m(geometry: Mapping[str, Any], origin: tuple[float, float] | None = None) -> tuple[float, float]:
    if origin is None:
        origin = centroid_lonlat(geometry)
    area = 0.0
    perimeter = 0.0
    for polygon in _polygon_parts(geometry):
        for index, ring in enumerate(polygon):
            if len(ring) < 3:
                continue
            xy = _local_ring(ring, origin)
            if not bool(np.all(np.abs(xy[0] - xy[-1]) <= 1e-8 + 1e-5 * np.abs(xy[-1]))):  # np.allclose, without its overhead
                xy = np.vstack((xy, xy[0]))
            signed = 0.5 * np.sum(xy[:-1, 0] * xy[1:, 1] - xy[1:, 0] * xy[:-1, 1])
            area += abs(float(signed)) * (1.0 if index == 0 else -1.0)
            perimeter += float(np.sum(np.linalg.norm(np.diff(xy, axis=0), axis=1)))
    return max(area, 0.0), perimeter


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lon0, lat0 = a
    lon1, lat1 = b
    mean_lat = math.radians((lat0 + lat1) * 0.5)
    x = math.radians(lon1 - lon0) * EARTH_RADIUS_M * math.cos(mean_lat)
    y = math.radians(lat1 - lat0) * EARTH_RADIUS_M
    return math.hypot(x, y)


def bounds(features: Sequence[Mapping[str, Any]]) -> tuple[float, float, float, float]:
    points = np.concatenate([geometry_points(feature["geometry"]) for feature in features])
    return (
        float(np.min(points[:, 0])),
        float(np.min(points[:, 1])),
        float(np.max(points[:, 0])),
        float(np.max(points[:, 1])),
    )
