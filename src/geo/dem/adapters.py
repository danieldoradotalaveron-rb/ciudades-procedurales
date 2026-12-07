"""Local CNIG/FABDEM and public Copernicus DEM adapters."""

from __future__ import annotations

import math
import os
from pathlib import Path
import tempfile
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import numpy as np

from .model import Heightfield


CNIG_LICENSE = "CC-BY-4.0-compatible (Orden FOM/2807/2015; attribution required)"
COPERNICUS_LICENSE = "Copernicus DEM free licence (attribution required)"
ICGC_MET2_LICENSE = (
    "CC BY 4.0 (ICGC; attribution required: Institut Cartogràfic i Geològic de Catalunya)"
)
ICGC_MET2_URL = (
    "https://datacloud.icgc.cat/datacloud/model-elevacions-terreny/tif_unzip/"
    "model-elevacions-terreny-lidar-catalunya-2m-2008-2011.tif"
)
ICGC_MET1_LICENSE = ICGC_MET2_LICENSE
ICGC_MET1_URL = (
    "https://datacloud.icgc.cat/datacloud/model-elevacions-terreny/tif_unzip/"
    "model-elevacions-terreny-lidar-catalunya-1m-2021-2023.tif"
)
FABDEM_LICENSE = "CC BY-NC-SA 4.0 (non-commercial; share-alike; attribution required)"


class DEMSourceError(RuntimeError):
    """A source could not supply an elevation grid for the requested bbox."""


def _require_rasterio():
    try:
        import rasterio
        from rasterio.merge import merge
        from rasterio.warp import transform, transform_bounds
    except ImportError as exc:  # pragma: no cover - depends on host environment
        raise RuntimeError(
            "GeoTIFF support requires rasterio; install src/geo/dem/REQUIREMENTS.txt"
        ) from exc
    return rasterio, merge, transform, transform_bounds


def _bbox(bbox_wgs84: Iterable[float]) -> tuple[float, float, float, float]:
    try:
        west, south, east, north = (float(value) for value in bbox_wgs84)
    except (TypeError, ValueError) as exc:
        raise ValueError("bbox_wgs84 must be (west, south, east, north)") from exc
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError(
            "bbox_wgs84 must be ordered, valid WGS84 coordinates; antimeridian "
            "bboxes must be split by the caller"
        )
    return west, south, east, north


def _haversine_m(lon_a: float, lat_a: float, lon_b: float, lat_b: float) -> float:
    radius_m = 6_371_008.8
    lat1, lat2 = math.radians(lat_a), math.radians(lat_b)
    dlat = lat2 - lat1
    dlon = math.radians(lon_b - lon_a)
    term = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2.0) ** 2
    )
    return 2.0 * radius_m * math.asin(min(1.0, math.sqrt(term)))


def _resolution_metres(crs, affine, width: int, height: int, warp_transform) -> float:
    col = max(0.5, width / 2.0)
    row = max(0.5, height / 2.0)
    points = [
        affine @ (col, row),
        affine @ (col + 1.0, row),
        affine @ (col, row + 1.0),
    ]
    xs, ys = zip(*points)
    lons, lats = warp_transform(crs, "EPSG:4326", xs, ys)
    dx = _haversine_m(lons[0], lats[0], lons[1], lats[1])
    dy = _haversine_m(lons[0], lats[0], lons[2], lats[2])
    return float((dx + dy) / 2.0)


def read_local_geotiffs(
    paths: Iterable[str | os.PathLike[str]],
    bbox_wgs84: Iterable[float],
    *,
    source: str,
    license_name: str,
) -> Heightfield:
    """Read, mosaic and crop one or more local GeoTIFFs.

    Files must share a CRS. Nodata samples are represented as ``NaN``.
    """

    rasterio, merge, warp_transform, transform_bounds = _require_rasterio()
    bbox = _bbox(bbox_wgs84)
    filenames = [Path(path).expanduser().resolve() for path in paths]
    if not filenames:
        raise DEMSourceError(f"{source}: no GeoTIFF files were found")
    missing = [str(path) for path in filenames if not path.is_file()]
    if missing:
        raise DEMSourceError(f"{source}: missing GeoTIFF: {missing[0]}")

    datasets = []
    try:
        for path in filenames:
            try:
                datasets.append(rasterio.open(path))
            except rasterio.errors.RasterioError as exc:
                message = f"{source}: cannot open {path.name}: {exc}"
                raise DEMSourceError(message) from exc
        first = datasets[0]
        if first.count < 1 or first.crs is None:
            raise DEMSourceError(f"{source}: GeoTIFF needs one band and a CRS")
        if any(dataset.crs != first.crs for dataset in datasets[1:]):
            raise DEMSourceError(f"{source}: all GeoTIFFs must use the same CRS")
        projected_bounds = transform_bounds(
            "EPSG:4326", first.crs, *bbox, densify_pts=21
        )
        try:
            mosaic, affine = merge(
                datasets,
                bounds=projected_bounds,
                indexes=[1],
                masked=True,
            )
        except (ValueError, rasterio.errors.RasterioError) as exc:
            message = f"{source}: bbox does not overlap the GeoTIFFs"
            raise DEMSourceError(message) from exc
        band = mosaic[0]
        if np.ma.isMaskedArray(band):
            array = band.astype(np.float32).filled(np.nan)
        else:
            array = np.asarray(band, dtype=np.float32)
            if first.nodata is not None:
                array[array == np.float32(first.nodata)] = np.nan
        if not np.isfinite(array).any():
            raise DEMSourceError(f"{source}: bbox contains no elevation samples")

        x0, y0 = affine @ (0.5, 0.5)
        origin_lon, origin_lat = warp_transform(
            first.crs, "EPSG:4326", [x0], [y0]
        )
        res_m = _resolution_metres(
            first.crs, affine, array.shape[1], array.shape[0], warp_transform
        )
        transform_tuple = (
            float(affine.a),
            float(affine.b),
            float(affine.c),
            float(affine.d),
            float(affine.e),
            float(affine.f),
        )
        return Heightfield(
            array=array,
            res_m=res_m,
            origin_lat=origin_lat[0],
            origin_lon=origin_lon[0],
            source=source,
            license=license_name,
            _crs=first.crs.to_string(),
            _transform=transform_tuple,
        )
    finally:
        for dataset in datasets:
            dataset.close()


def _coordinate_token(value: int, *, latitude: bool) -> str:
    if latitude:
        return f"{'N' if value >= 0 else 'S'}{abs(value):02d}_00"
    return f"{'E' if value >= 0 else 'W'}{abs(value):03d}_00"


def copernicus_tile_name(latitude: int, longitude: int, resolution_m: int) -> str:
    """Return the official 1-degree AWS tile stem for GLO-30 or GLO-90."""

    arc_seconds = {30: 10, 90: 30}.get(int(resolution_m))
    if arc_seconds is None:
        raise ValueError("Copernicus resolution must be 30 or 90 metres")
    lat = _coordinate_token(latitude, latitude=True)
    lon = _coordinate_token(longitude, latitude=False)
    return f"Copernicus_DSM_COG_{arc_seconds}_{lat}_{lon}_DEM"


def copernicus_tile_url(latitude: int, longitude: int, resolution_m: int) -> str:
    """Return the anonymous HTTPS URL in the AWS Open Data bucket."""

    stem = copernicus_tile_name(latitude, longitude, resolution_m)
    return f"https://copernicus-dem-{resolution_m}m.s3.amazonaws.com/{stem}/{stem}.tif"


def _download(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"User-Agent": "pac-dem/1"})
    temporary: Path | None = None
    try:
        with urlopen(request, timeout=90) as response:
            with tempfile.NamedTemporaryFile(
                dir=destination.parent, prefix=f".{destination.name}.", delete=False
            ) as output:
                temporary = Path(output.name)
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _copernicus_files(
    bbox_wgs84: Iterable[float], resolution_m: int, cache_dir: Path
) -> list[Path]:
    west, south, east, north = _bbox(bbox_wgs84)
    files: list[Path] = []
    errors: list[str] = []
    for latitude in range(math.floor(south), math.ceil(north)):
        for longitude in range(math.floor(west), math.ceil(east)):
            stem = copernicus_tile_name(latitude, longitude, resolution_m)
            destination = cache_dir / f"copernicus-glo-{resolution_m}" / f"{stem}.tif"
            if not destination.is_file():
                try:
                    _download(
                        copernicus_tile_url(latitude, longitude, resolution_m),
                        destination,
                    )
                except (HTTPError, URLError, TimeoutError, OSError) as exc:
                    errors.append(f"{stem}: {exc}")
                    continue
            files.append(destination)
    if not files:
        detail = f" ({errors[0]})" if errors else ""
        message = f"Copernicus GLO-{resolution_m}: no tiles available{detail}"
        raise DEMSourceError(message)
    return files


def _fetch_icgc_window(bbox_wgs84, destination: Path, url: str = ICGC_MET2_URL) -> None:
    """Crop the bbox from the remote ICGC 2 m GeoTIFF (EPSG:25831) by HTTP
    range reads and write it as a small local float32 GeoTIFF."""

    rasterio, _, _, transform_bounds = _require_rasterio()
    from rasterio.windows import from_bounds

    west, south, east, north = _bbox(bbox_wgs84)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.part")
    try:
        with rasterio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
        ):
            with rasterio.open(f"/vsicurl/{url}") as src:
                bounds = transform_bounds(
                    "EPSG:4326", src.crs, west, south, east, north, densify_pts=21
                )
                window = from_bounds(*bounds, transform=src.transform)
                window = window.round_offsets().round_lengths()
                data = src.read(1, window=window, boundless=False).astype(np.float32)
                nodata = src.nodata if src.nodata is not None else -9999.0
                data[data == np.float32(nodata)] = np.nan
                profile = dict(
                    driver="GTiff",
                    height=data.shape[0],
                    width=data.shape[1],
                    count=1,
                    dtype="float32",
                    crs=src.crs,
                    transform=src.window_transform(window),
                    nodata=float("nan"),
                    compress="deflate",
                )
        with rasterio.open(temporary, "w", **profile) as out:
            out.write(data, 1)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _icgc_files(
    bbox_wgs84: Iterable[float], cache_dir: Path, tag: str, url: str | None = None
) -> list[Path]:
    """Cached remote crop for the ICGC product ``tag`` (``met1`` or ``met2``)."""

    west, south, east, north = _bbox(bbox_wgs84)
    name = f"{tag}_{west:.5f}_{south:.5f}_{east:.5f}_{north:.5f}.tif"
    destination = cache_dir / f"icgc-{tag}" / name
    if not destination.is_file():
        try:
            if url is None:
                _fetch_icgc_window((west, south, east, north), destination)
            else:
                _fetch_icgc_window((west, south, east, north), destination, url)
        except Exception as exc:  # network, rasterio and window failures
            raise DEMSourceError(
                f"ICGC {tag.upper()}: download failed: {exc}"
            ) from exc
    return [destination]


def _icgc_met2_files(bbox_wgs84: Iterable[float], cache_dir: Path) -> list[Path]:
    return _icgc_files(bbox_wgs84, cache_dir, "met2")


def _icgc_met1_files(bbox_wgs84: Iterable[float], cache_dir: Path) -> list[Path]:
    return _icgc_files(bbox_wgs84, cache_dir, "met1", ICGC_MET1_URL)


def _local_files(specification: str, cache_dir: Path) -> tuple[str, list[Path]]:
    kind, separator, raw_path = specification.partition(":")
    kind = kind.lower()
    if not separator:
        root = cache_dir / kind
    else:
        root = Path(raw_path).expanduser()
    if root.is_file():
        return kind, [root]
    if root.is_dir():
        files = sorted(
            path for path in root.rglob("*") if path.suffix.lower() in {".tif", ".tiff"}
        )
        return kind, files
    return kind, []


def fetch_dtm(
    bbox_wgs84: Iterable[float],
    sources: list[str],
    cache_dir: str | os.PathLike[str],
) -> Heightfield:
    """Fetch the first available DTM/DSM source in priority order.

    Source specifications are ``icgc_met1`` (1 m, 2021-2023; same forms as
    ``icgc_met2``), ``icgc_met2`` (remote crop, cached) or
    ``icgc_met2:/path`` (local), ``cnig:/path``, ``fabdem:/path``,
    ``copernicus-glo-30`` and ``copernicus-glo-90``. A bare local ``.tif`` is
    treated as CNIG. Bare ``cnig`` and ``fabdem`` look below ``cache_dir``.
    """

    bbox = _bbox(bbox_wgs84)
    if not sources:
        raise ValueError("sources must contain at least one source")
    cache = Path(cache_dir).expanduser().resolve()
    cache.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []

    for specification in sources:
        spec = str(specification).strip()
        normalized = spec.lower().replace("_", "-")
        try:
            direct = Path(spec).expanduser()
            if normalized.startswith("icgc-met1"):
                if ":" in spec:
                    _, files = _local_files(spec, cache)
                else:
                    files = _icgc_met1_files(bbox, cache)
                return read_local_geotiffs(
                    files,
                    bbox,
                    source="ICGC MET1 1 m DTM",
                    license_name=ICGC_MET1_LICENSE,
                )
            if normalized.startswith("icgc-met2"):
                if ":" in spec:
                    _, files = _local_files(spec, cache)
                else:
                    files = _icgc_met2_files(bbox, cache)
                return read_local_geotiffs(
                    files,
                    bbox,
                    source="ICGC MET2 2 m DTM",
                    license_name=ICGC_MET2_LICENSE,
                )
            if normalized.startswith("cnig"):
                _, files = _local_files(spec, cache)
                return read_local_geotiffs(
                    files, bbox, source="CNIG MDT local", license_name=CNIG_LICENSE
                )
            if normalized.startswith("fabdem"):
                _, files = _local_files(spec, cache)
                return read_local_geotiffs(
                    files,
                    bbox,
                    source="FABDEM local (non-commercial)",
                    license_name=FABDEM_LICENSE,
                )
            if direct.suffix.lower() in {".tif", ".tiff"}:
                return read_local_geotiffs(
                    [direct], bbox, source="CNIG local", license_name=CNIG_LICENSE
                )
            if normalized in {"copernicus-glo-30", "copernicus-30", "glo-30"}:
                files = _copernicus_files(bbox, 30, cache)
                return read_local_geotiffs(
                    files,
                    bbox,
                    source="Copernicus GLO-30 AWS Open Data",
                    license_name=COPERNICUS_LICENSE,
                )
            if normalized in {"copernicus-glo-90", "copernicus-90", "glo-90"}:
                files = _copernicus_files(bbox, 90, cache)
                return read_local_geotiffs(
                    files,
                    bbox,
                    source="Copernicus GLO-90 AWS Open Data",
                    license_name=COPERNICUS_LICENSE,
                )
            raise DEMSourceError(f"unknown source specification: {spec!r}")
        except (DEMSourceError, RuntimeError, OSError) as exc:
            failures.append(f"{spec}: {exc}")

    raise DEMSourceError("all DEM sources failed: " + "; ".join(failures))
