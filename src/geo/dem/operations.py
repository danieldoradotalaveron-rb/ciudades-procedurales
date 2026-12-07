"""Projection and building-footprint cleanup for heightfields."""

from __future__ import annotations

import math
from typing import Iterable, Mapping, Sequence

import numpy as np

from .model import Heightfield


def _require_projection_stack():
    try:
        from rasterio.crs import CRS
        from rasterio.transform import Affine
        from rasterio.warp import Resampling, reproject
    except ImportError as exc:  # pragma: no cover - depends on host environment
        raise RuntimeError(
            "reprojection requires rasterio; install src/geo/dem/REQUIREMENTS.txt"
        ) from exc
    return CRS, Affine, Resampling, reproject


def _source_georeferencing(hf: Heightfield, Affine):
    if hf._crs is not None and hf._transform is not None:
        return hf._crs, Affine(*hf._transform)

    # Useful for hand-constructed Heightfields: origin is the NW pixel centre.
    metres_lat = 111_132.0
    metres_lon = max(1.0, 111_320.0 * math.cos(math.radians(hf.origin_lat)))
    dx = hf.res_m / metres_lon
    dy = hf.res_m / metres_lat
    transform = Affine(
        dx,
        0.0,
        hf.origin_lon - dx / 2.0,
        0.0,
        -dy,
        hf.origin_lat + dy / 2.0,
    )
    return "EPSG:4326", transform


def to_local_grid(
    hf: Heightfield,
    origin_lat: float,
    origin_lon: float,
    extent_m: float | Sequence[float],
    res_m: float,
) -> Heightfield:
    """Reproject ``hf`` to an azimuthal-equidistant local tangent grid.

    ``extent_m`` is either a square side length or ``(width_m, height_m)``.
    The local origin is at the centre, X points east, Y points north, and row 0
    is the northern edge. Bilinear interpolation is used.
    """

    if not (-90 <= float(origin_lat) <= 90 and -180 <= float(origin_lon) <= 180):
        raise ValueError("origin latitude/longitude is outside WGS84 bounds")
    if np.isscalar(extent_m):
        width_m = height_m = float(extent_m)
    else:
        try:
            width_m, height_m = (float(value) for value in extent_m)
        except (TypeError, ValueError) as exc:
            message = "extent_m must be a number or (width_m, height_m)"
            raise ValueError(message) from exc
    res_m = float(res_m)
    if width_m <= 0 or height_m <= 0 or not np.isfinite([width_m, height_m]).all():
        raise ValueError("extent_m must be finite and greater than zero")
    if res_m <= 0 or not np.isfinite(res_m):
        raise ValueError("res_m must be finite and greater than zero")

    CRS, Affine, Resampling, reproject = _require_projection_stack()
    width = max(1, int(math.ceil(width_m / res_m)))
    height = max(1, int(math.ceil(height_m / res_m)))
    actual_width = width * res_m
    actual_height = height * res_m
    destination_transform = Affine(
        res_m, 0.0, -actual_width / 2.0, 0.0, -res_m, actual_height / 2.0
    )
    destination_crs = CRS.from_proj4(
        f"+proj=aeqd +lat_0={float(origin_lat):.12f} "
        f"+lon_0={float(origin_lon):.12f} +datum=WGS84 +units=m +no_defs"
    )
    source_crs, source_transform = _source_georeferencing(hf, Affine)
    destination = np.full((height, width), np.nan, dtype=np.float32)
    reproject(
        source=hf.array,
        destination=destination,
        src_transform=source_transform,
        src_crs=source_crs,
        src_nodata=np.nan,
        dst_transform=destination_transform,
        dst_crs=destination_crs,
        dst_nodata=np.nan,
        resampling=Resampling.bilinear,
    )
    return Heightfield(
        array=destination,
        res_m=res_m,
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        source=hf.source,
        license=hf.license,
        _crs=destination_crs.to_string(),
        _transform=(
            destination_transform.a,
            destination_transform.b,
            destination_transform.c,
            destination_transform.d,
            destination_transform.e,
            destination_transform.f,
        ),
    )


def _geometry(value, shape, Polygon):
    if hasattr(value, "geom_type"):
        return value
    if isinstance(value, Mapping):
        if value.get("type") == "Feature":
            value = value.get("geometry")
        return shape(value)
    points = np.asarray(value, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] != 2 or points.shape[0] < 3:
        message = "each footprint must be a polygon, GeoJSON, or Nx2 coordinates"
        raise ValueError(message)
    return Polygon(points)


def flatten_under_footprints(
    hf: Heightfield,
    polygons_local: Iterable[object],
    margin_m: float,
) -> Heightfield:
    """Remove raised objects under local-space building footprints.

    Free-ground samples surrounding each buffered footprint are linearly
    interpolated across it. The interpolation is feathered through
    ``margin_m`` so the replacement has no hard edge. The input is not mutated.
    """

    if margin_m < 0 or not np.isfinite(margin_m):
        raise ValueError("margin_m must be finite and non-negative")
    if hf._transform is None or hf._crs is None:
        message = "flatten_under_footprints expects a Heightfield from to_local_grid"
        raise ValueError(message)
    try:
        from rasterio.features import rasterize
        from rasterio.transform import Affine
        from scipy.interpolate import griddata
        from scipy.ndimage import binary_dilation, distance_transform_edt
        from shapely.geometry import Polygon, shape
        from shapely.ops import unary_union
    except ImportError as exc:  # pragma: no cover - depends on host environment
        raise RuntimeError(
            "footprint flattening requires rasterio, scipy and shapely; install "
            "src/geo/dem/REQUIREMENTS.txt"
        ) from exc

    geometries = []
    for value in polygons_local:
        geometry = _geometry(value, shape, Polygon)
        if not geometry.is_valid:
            geometry = geometry.buffer(0)
        if not geometry.is_empty:
            geometries.append(geometry)
    if not geometries:
        return hf.with_array(hf.array.copy())

    core_geometry = unary_union(geometries)
    influence_geometry = (
        core_geometry.buffer(float(margin_m)) if margin_m else core_geometry
    )
    transform = Affine(*hf._transform)
    influence = rasterize(
        [(influence_geometry, 1)],
        out_shape=hf.array.shape,
        transform=transform,
        fill=0,
        all_touched=True,
        dtype="uint8",
    ).astype(bool)
    if not influence.any():
        return hf.with_array(hf.array.copy())

    ring_pixels = max(2, int(math.ceil(max(margin_m, hf.res_m) / hf.res_m)) + 1)
    ring = binary_dilation(influence, iterations=ring_pixels) & ~influence
    ring &= np.isfinite(hf.array)
    target_rows, target_cols = np.nonzero(influence)
    sample_rows, sample_cols = np.nonzero(ring)
    if sample_rows.size < 3:
        raise ValueError("not enough free terrain surrounds the footprints")

    # Bound triangulation cost for large city blocks while retaining the ring.
    if sample_rows.size > 50_000:
        stride = int(math.ceil(sample_rows.size / 50_000))
        sample_rows = sample_rows[::stride]
        sample_cols = sample_cols[::stride]
    samples = np.column_stack((sample_rows, sample_cols))
    targets = np.column_stack((target_rows, target_cols))
    values = hf.array[sample_rows, sample_cols]
    interpolated = griddata(samples, values, targets, method="linear")
    missing = ~np.isfinite(interpolated)
    if missing.any():
        interpolated[missing] = griddata(
            samples, values, targets[missing], method="nearest"
        )

    if margin_m > 0:
        distance_in = distance_transform_edt(influence) * hf.res_m
        weights = np.clip(distance_in[target_rows, target_cols] / margin_m, 0.0, 1.0)
    else:
        weights = np.ones(target_rows.shape, dtype=np.float64)
    result = hf.array.copy()
    existing = result[target_rows, target_cols]
    existing = np.where(np.isfinite(existing), existing, interpolated)
    result[target_rows, target_cols] = (
        existing * (1.0 - weights) + interpolated * weights
    ).astype(np.float32)
    return hf.with_array(result)
