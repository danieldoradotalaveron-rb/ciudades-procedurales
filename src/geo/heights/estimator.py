"""Building-height enrichment and imputation."""

from __future__ import annotations

import json
import re
import zlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from .clients import ExternalHeight
from scipy.spatial import cKDTree

from .geometry import EARTH_RADIUS_M, area_perimeter_m, bounds, centroid_lonlat, distance_m, polygon_rings
from .model import GradientBoostingHeightModel

FLOOR_HEIGHT_M = 3.0


class HeightClient(Protocol):
    def fetch(self, bbox: tuple[float, float, float, float]) -> Sequence[ExternalHeight]: ...


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value) if float(value) > 0 else None
    if not isinstance(value, str):
        return None
    match = re.search(r"[-+]?\d+(?:\.\d+)?", value.replace(",", "."))
    if not match:
        return None
    number = float(match.group())
    if "ft" in value.lower() or "feet" in value.lower():
        number *= 0.3048
    return number if number > 0 else None


def _features(document: Mapping[str, Any]) -> list[dict[str, Any]]:
    if document.get("type") != "FeatureCollection":
        raise ValueError("footprints_geojson must be a GeoJSON FeatureCollection")
    features = list(document.get("features") or [])
    if not features:
        return []
    for index, feature in enumerate(features):
        properties = feature.get("properties") or {}
        if properties.get("osm_id", feature.get("id")) is None:
            raise ValueError(f"footprint {index} needs properties.osm_id or feature.id")
        if not polygon_rings(feature["geometry"]):
            raise ValueError(f"footprint {index} geometry has no polygon rings")
    return features


def _load(value: Mapping[str, Any] | str | Path) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    with Path(value).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _use(properties: Mapping[str, Any]) -> str:
    return str(
        properties.get("building:use")
        or properties.get("building")
        or properties.get("amenity")
        or "unknown"
    ).lower()


def _match_external(
    feature: Mapping[str, Any], records: Sequence[ExternalHeight]
) -> ExternalHeight | None:
    if not records:
        return None
    properties = feature.get("properties") or {}
    osm_id = properties.get("osm_id", feature.get("id"))
    direct = [record for record in records if record.osm_id is not None and str(record.osm_id) == str(osm_id)]
    if direct:
        return max(direct, key=lambda item: item.confidence)
    centre = centroid_lonlat(feature["geometry"])
    spatial = [record for record in records if record.geometry is not None]
    if not spatial:
        return None
    nearest = min(spatial, key=lambda item: distance_m(centre, centroid_lonlat(item.geometry or {})))
    area, _ = area_perimeter_m(feature["geometry"])
    tolerance = max(8.0, np.sqrt(area) * 0.75)
    return nearest if distance_m(centre, centroid_lonlat(nearest.geometry or {})) <= tolerance else None


def _known_value(feature: Mapping[str, Any]) -> tuple[float, int, str, float] | None:
    properties = feature.get("properties") or {}
    height = _number(properties.get("height"))
    floors_value = _number(properties.get("building:levels", properties.get("levels")))
    floors = max(1, round(floors_value)) if floors_value else None
    if height is not None:
        return height, floors or max(1, round(height / FLOOR_HEIGHT_M)), "osm_height", 0.86
    if floors is not None:
        return floors * FLOOR_HEIGHT_M, floors, "osm_levels", 0.75
    return None


def _external_value(record: ExternalHeight) -> tuple[float, int, str, float] | None:
    if record.height_m is None and record.floors is None:
        return None
    floors = record.floors or max(1, round(float(record.height_m) / FLOOR_HEIGHT_M))
    height = record.height_m or floors * FLOOR_HEIGHT_M
    return float(height), int(floors), record.source, record.confidence


def _centre(document: Mapping[str, Any], centroids: Sequence[tuple[float, float]]) -> tuple[float, float]:
    explicit = document.get("center") or (document.get("properties") or {}).get("center")
    if isinstance(explicit, Mapping):
        return float(explicit["lon"]), float(explicit["lat"])
    if isinstance(explicit, Sequence) and len(explicit) >= 2:
        return float(explicit[0]), float(explicit[1])
    return tuple(np.mean(np.asarray(centroids), axis=0))  # type: ignore[return-value]


def _matrix(
    features: Sequence[Mapping[str, Any]],
    known: Sequence[tuple[float, int, str, float] | None],
    centre: tuple[float, float],
    centroids: Sequence[tuple[float, float]] | None = None,
) -> np.ndarray:
    if centroids is None:
        centroids = [centroid_lonlat(feature["geometry"]) for feature in features]
    areas_perimeters = [area_perimeter_m(feature["geometry"], centroids[i]) for i, feature in enumerate(features)]
    uses = [_use(feature.get("properties") or {}) for feature in features]
    categories = sorted(set(uses))
    count = len(features)
    cen = np.asarray(centroids, dtype=np.float64)
    # Local equirectangular plane (metres) around the collection: neighbour search with a k-d tree instead of
    # the all-pairs loop, which was quadratic and dominated the run time on tens of thousands of footprints.
    lat0 = float(np.mean(cen[:, 1]))
    scale = EARTH_RADIUS_M * np.pi / 180.0
    xy = np.column_stack(((cen[:, 0] - float(np.mean(cen[:, 0]))) * scale * np.cos(np.deg2rad(lat0)), (cen[:, 1] - lat0) * scale))
    known_indices = np.asarray([index for index, item in enumerate(known) if item is not None], dtype=np.int64)
    neighbour_height = np.full(count, 12.0)
    if len(known_indices):
        heights = np.asarray([known[int(i)][0] for i in known_indices], dtype=np.float64)
        k = min(6, len(known_indices))
        _, idx = cKDTree(xy[known_indices]).query(xy, k=k)
        idx = np.asarray(idx).reshape(count, k)
        own = known_indices[idx] == np.arange(count)[:, None]  # a known footprint is its own nearest neighbour
        order = np.argsort(own, axis=1, kind="stable")  # self (True) sorts last
        idx, own = np.take_along_axis(idx, order, axis=1), np.take_along_axis(own, order, axis=1)
        valid = (~own) & (np.arange(k)[None, :] < 5)
        total = valid.sum(axis=1)
        mean = (heights[idx] * valid).sum(axis=1) / np.maximum(total, 1)
        neighbour_height = np.where(total > 0, mean, 12.0)
    mean_lat = np.deg2rad((cen[:, 1] + centre[1]) * 0.5)
    dist_km = np.hypot(np.deg2rad(cen[:, 0] - centre[0]) * np.cos(mean_lat), np.deg2rad(cen[:, 1] - centre[1])) * EARTH_RADIUS_M / 1000.0
    area = np.log1p(np.asarray([a for a, _ in areas_perimeters]))
    perimeter = np.log1p(np.asarray([p for _, p in areas_perimeters]))
    columns = [area, perimeter, neighbour_height, dist_km]
    columns.extend(np.asarray([1.0 if use == category else 0.0 for use in uses]) for category in categories)
    return np.column_stack(columns).astype(np.float64)


_GENERIC_USES = {"unknown", "yes", "building", "residential", "apartments", "default", "terrace", "dormitory"}


def _way_number(osm_id: Any) -> int:
    """Stable integer for a way id such as ``123``, ``"123"`` or ``"way/123"`` (CRC32 of the text otherwise)."""
    match = re.search(r"\d+", str(osm_id))
    return int(match.group()) if match else zlib.crc32(str(osm_id).encode("utf-8"))


def _profile_priors(profile: Mapping[str, Any] | None, known_heights: Sequence[float]) -> dict[str, Any]:
    """Storey height, floor range and typical height per use from a regional profile (presets/regions/*.json).

    Without a profile the measured heights of the same collection stand in: median as typical, 10th-90th
    percentile as the range. Nothing here names a place."""
    profile = profile or {}
    architecture = profile.get("architecture") or {}
    floor_h = float(architecture.get("floor_height_m") or FLOOR_HEIGHT_M)
    by_use = {k: float(v) for k, v in ((profile.get("building_heights") or {}).get("typical_height_m_by_osm_use") or {}).items()
              if not k.startswith("_") and isinstance(v, (int, float))}
    floors = (architecture.get("block_geometry") or {}).get("floors") or {}
    if known_heights:
        arr = np.asarray(known_heights, dtype=np.float64)
        median, lo_m, hi_m = (float(np.median(arr)), *(float(v) for v in np.quantile(arr, [0.1, 0.9])))
    else:
        median, lo_m, hi_m = 12.0, 6.0, 24.0
    default_h = by_use.get("default") or (float(floors["typical"]) * floor_h if floors.get("typical") else median)
    return {"floor_h": floor_h, "by_use": by_use, "default_h": float(default_h),
            "profile_floors": (float(floors["min"]), float(floors["max"]), float(floors["typical"])) if {"min", "max", "typical"} <= set(floors) else None,
            "range_m": (lo_m, hi_m), "has_profile": bool(by_use or architecture)}


def _impute_floors(use: str, prediction: float, priors: Mapping[str, Any], seed: int, way: int) -> int:
    """Floors of one building without data: a deterministic draw (seed + way id) around the profile's typical
    height for its use, nudged towards the neighbour-informed model prediction, bounded by the plausible range."""
    floor_h = priors["floor_h"]
    typical_h = priors["by_use"].get(use)
    if typical_h is None:
        typical_h = priors["default_h"]
    mode = max(1.0, typical_h / floor_h)
    lo, hi = max(1.0, 0.55 * mode), 1.4 * mode + 0.5
    if priors["profile_floors"] is not None and use in _GENERIC_USES:
        lo, hi, mode = priors["profile_floors"]
    elif not priors["has_profile"]:
        lo, hi = max(1.0, priors["range_m"][0] / floor_h), max(2.0, priors["range_m"][1] / floor_h)
        mode = min(max(mode, lo), hi)
    hi = max(hi, lo)
    nudged = 0.6 * mode + 0.4 * min(max(prediction / floor_h, lo), hi)
    nudged = min(max(nudged, lo), hi)
    if hi <= lo:
        return int(max(1, round(lo)))
    rng = np.random.default_rng([abs(int(seed)) % (2**32), way % (2**32), way >> 32])
    return int(max(1, round(float(rng.triangular(lo, nudged, hi)))))


def estimate_heights(
    footprints_geojson: Mapping[str, Any] | str | Path,
    *,
    catastro_client: HeightClient | None = None,
    overture_client: HeightClient | None = None,
    profile: Mapping[str, Any] | None = None,
    seed: int = 0,
) -> list[dict[str, Any]]:
    """Return one height result per input footprint, preserving input order.

    ``profile`` is a regional profile (``cfg["region"]``: ``architecture.floor_height_m``, the floor range and
    ``building_heights.typical_height_m_by_osm_use``); ``seed`` is the scene seed. Buildings without a measured
    height get a profile-shaped, per-building varied height (deterministic in ``seed`` + way id), never a wall
    of equal tall boxes. Measured values are untouched."""

    document = _load(footprints_geojson)
    features = _features(document)
    if not features:
        return []
    query_bbox = bounds(features)
    catastro = list(catastro_client.fetch(query_bbox)) if catastro_client else []
    overture = list(overture_client.fetch(query_bbox)) if overture_client else []
    known: list[tuple[float, int, str, float] | None] = []
    for feature in features:
        catastro_match = _match_external(feature, catastro)
        overture_match = _match_external(feature, overture)
        # Authoritative Catastro floors win, then measured Overture height, then OSM.
        value = _external_value(catastro_match) if catastro_match else None
        if value is None and overture_match:
            value = _external_value(overture_match)
        known.append(value or _known_value(feature))

    centroids = [centroid_lonlat(feature["geometry"]) for feature in features]
    matrix = _matrix(features, known, _centre(document, centroids), centroids)
    training = [index for index, item in enumerate(known) if item is not None]
    missing = [index for index, item in enumerate(known) if item is None]
    if missing and training:
        model = GradientBoostingHeightModel().fit(
            matrix[training], np.asarray([known[index][0] for index in training], dtype=np.float64)
        )
        predictions = model.predict(matrix[missing])
        spread = float(np.std([known[index][0] for index in training]))
        confidence = min(0.78, 0.45 + 0.025 * len(training))
        if spread > 20.0:
            confidence -= 0.08
        priors = _profile_priors(profile, [known[index][0] for index in training])
        source = "imputed_profile" if priors["has_profile"] else "imputed_gradient_boosting"
        for index, prediction in zip(missing, predictions):
            properties = features[index].get("properties") or {}
            way = _way_number(properties.get("osm_id", features[index].get("id")))
            floors = _impute_floors(_use(properties), float(prediction), priors, seed, way)
            known[index] = (floors * priors["floor_h"], floors, source, round(confidence, 3))
    elif missing:
        priors = _profile_priors(profile, [])
        for index in missing:
            if not priors["has_profile"]:
                known[index] = (12.0, 4, "regional_default", 0.25)
                continue
            properties = features[index].get("properties") or {}
            way = _way_number(properties.get("osm_id", features[index].get("id")))
            floors = _impute_floors(_use(properties), priors["default_h"], priors, seed, way)
            known[index] = (floors * priors["floor_h"], floors, "imputed_profile", 0.3)

    results: list[dict[str, Any]] = []
    for feature, value in zip(features, known):
        assert value is not None
        properties = feature.get("properties") or {}
        results.append(
            {
                "osm_id": properties.get("osm_id", feature.get("id")),
                "height_m": round(float(value[0]), 3),
                "floors": int(value[1]),
                "source": value[2],
                "confidence": float(value[3]),
            }
        )
    return results
