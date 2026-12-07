from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

rasterio = pytest.importorskip("rasterio")
from rasterio.transform import from_origin

from src.geo.dem import (
    DEMSourceError,
    Heightfield,
    copernicus_tile_name,
    copernicus_tile_url,
    fetch_dtm,
    flatten_under_footprints,
    to_local_grid,
)
from src.geo.dem import adapters


@pytest.fixture()
def synthetic_geotiff(tmp_path: Path) -> tuple[Path, tuple[float, float, float, float]]:
    path = tmp_path / "synthetic_64.tif"
    west, north = -3.71, 40.43
    pixel_degrees = 0.0001
    rows, cols = np.mgrid[:64, :64]
    terrain = (620.0 + cols * 0.25 - rows * 0.1).astype(np.float32)
    transform = from_origin(west, north, pixel_degrees, pixel_degrees)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=64,
        width=64,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
        nodata=-9999.0,
    ) as dataset:
        dataset.write(terrain, 1)
    bbox = (west, north - 64 * pixel_degrees, west + 64 * pixel_degrees, north)
    return path, bbox


def test_heightfield_normalizes_dtype_and_validates_shape() -> None:
    hf = Heightfield(np.ones((2, 3)), 1, 40, -3, "test", "test")
    assert hf.array.dtype == np.float32
    assert hf.shape == (2, 3)
    with pytest.raises(ValueError, match="non-empty"):
        Heightfield(np.ones(3), 1, 40, -3, "test", "test")


def test_cnig_adapter_reads_synthetic_64x64_geotiff(
    synthetic_geotiff, tmp_path: Path
) -> None:
    path, bbox = synthetic_geotiff
    hf = fetch_dtm(bbox, [f"cnig:{path}"], tmp_path / "cache")
    assert hf.array.shape == (64, 64)
    assert hf.array.dtype == np.float32
    assert hf.source == "CNIG MDT local"
    assert "CC-BY-4.0" in hf.license
    assert 7.0 < hf.res_m < 13.0
    np.testing.assert_allclose(hf.array[20, 30], 625.5, atol=1e-5)


def test_fetch_uses_sources_in_priority_order(
    synthetic_geotiff, tmp_path: Path
) -> None:
    path, bbox = synthetic_geotiff
    hf = fetch_dtm(
        bbox,
        ["cnig:/definitely/missing", f"fabdem:{path}"],
        tmp_path / "cache",
    )
    assert hf.source == "FABDEM local (non-commercial)"
    assert "CC BY-NC-SA 4.0" in hf.license
    assert "non-commercial" in hf.license


def test_fetch_reports_all_failures(tmp_path: Path) -> None:
    with pytest.raises(DEMSourceError, match="all DEM sources failed"):
        fetch_dtm((0, 0, 1, 1), ["cnig:/missing", "unknown"], tmp_path)


def test_copernicus_adapter_uses_anonymous_cache_without_network(
    synthetic_geotiff, tmp_path: Path, monkeypatch
) -> None:
    path, bbox = synthetic_geotiff

    def fake_download(url: str, destination: Path) -> None:
        assert "copernicus-dem-30m.s3.amazonaws.com" in url
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)

    monkeypatch.setattr(adapters, "_download", fake_download)
    hf = fetch_dtm(bbox, ["copernicus-glo-30"], tmp_path / "cache")
    assert hf.source == "Copernicus GLO-30 AWS Open Data"
    assert list((tmp_path / "cache" / "copernicus-glo-30").glob("*.tif"))


def test_icgc_met2_priority_licence_and_cache_without_network(
    synthetic_geotiff, tmp_path: Path, monkeypatch
) -> None:
    path, bbox = synthetic_geotiff
    calls = []

    def fake_window(bbox_wgs84, destination: Path, url: str = "") -> None:
        calls.append(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)

    monkeypatch.setattr(adapters, "_fetch_icgc_window", fake_window)
    sources = ["icgc_met2", "cnig:/missing", "copernicus-glo-30"]
    hf = fetch_dtm(bbox, sources, tmp_path / "cache")
    assert hf.source == "ICGC MET2 2 m DTM"
    assert "CC BY 4.0" in hf.license
    assert hf.array.shape == (64, 64)
    fetch_dtm(bbox, sources, tmp_path / "cache")
    assert len(calls) == 1  # second call served from cache


def test_icgc_met2_failure_falls_through_to_next_source(
    synthetic_geotiff, tmp_path: Path, monkeypatch
) -> None:
    path, bbox = synthetic_geotiff

    def broken(bbox_wgs84, destination: Path, url: str = "") -> None:
        raise OSError("offline")

    monkeypatch.setattr(adapters, "_fetch_icgc_window", broken)
    hf = fetch_dtm(bbox, ["icgc_met2", f"cnig:{path}"], tmp_path / "cache")
    assert hf.source == "CNIG MDT local"


def test_icgc_met2_local_path(synthetic_geotiff, tmp_path: Path) -> None:
    path, bbox = synthetic_geotiff
    hf = fetch_dtm(bbox, [f"icgc_met2:{path}"], tmp_path / "cache")
    assert hf.source == "ICGC MET2 2 m DTM"


def test_icgc_met1_priority_url_licence_and_cache_without_network(
    synthetic_geotiff, tmp_path: Path, monkeypatch
) -> None:
    path, bbox = synthetic_geotiff
    calls = []

    def fake_window(bbox_wgs84, destination: Path, url: str = "") -> None:
        calls.append((destination, url))
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)

    monkeypatch.setattr(adapters, "_fetch_icgc_window", fake_window)
    sources = ["icgc_met1", "icgc_met2", "cnig:/missing"]
    hf = fetch_dtm(bbox, sources, tmp_path / "cache")
    assert hf.source == "ICGC MET1 1 m DTM"
    assert "CC BY 4.0" in hf.license
    assert calls[0][1].endswith("catalunya-1m-2021-2023.tif")
    assert calls[0][0].parent.name == "icgc-met1"
    fetch_dtm(bbox, sources, tmp_path / "cache")
    assert len(calls) == 1


def test_icgc_met1_failure_falls_through_to_met2(
    synthetic_geotiff, tmp_path: Path, monkeypatch
) -> None:
    path, bbox = synthetic_geotiff

    def flaky(bbox_wgs84, destination: Path, url: str = adapters.ICGC_MET2_URL) -> None:
        if "1m" in url:
            raise OSError("offline")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)

    monkeypatch.setattr(adapters, "_fetch_icgc_window", flaky)
    hf = fetch_dtm(bbox, ["icgc_met1", "icgc_met2"], tmp_path / "cache")
    assert hf.source == "ICGC MET2 2 m DTM"


def test_icgc_met1_local_path(synthetic_geotiff, tmp_path: Path) -> None:
    path, bbox = synthetic_geotiff
    hf = fetch_dtm(bbox, [f"icgc_met1:{path}"], tmp_path / "cache")
    assert hf.source == "ICGC MET1 1 m DTM"


def test_to_local_grid_has_requested_geometry(
    synthetic_geotiff, tmp_path: Path
) -> None:
    path, bbox = synthetic_geotiff
    source = fetch_dtm(bbox, [f"cnig:{path}"], tmp_path / "cache")
    origin_lat = (bbox[1] + bbox[3]) / 2.0
    origin_lon = (bbox[0] + bbox[2]) / 2.0
    local = to_local_grid(source, origin_lat, origin_lon, (320.0, 240.0), 10.0)
    assert local.shape == (24, 32)
    assert local.res_m == 10.0
    assert local.array.dtype == np.float32
    assert np.isfinite(local.array).all()
    assert "Azimuthal_Equidistant" in local._crs


def test_flatten_interpolates_building_and_does_not_mutate_input(
    synthetic_geotiff, tmp_path: Path
) -> None:
    path, bbox = synthetic_geotiff
    source = fetch_dtm(bbox, [f"cnig:{path}"], tmp_path / "cache")
    lat = (bbox[1] + bbox[3]) / 2.0
    lon = (bbox[0] + bbox[2]) / 2.0
    local = to_local_grid(source, lat, lon, 400.0, 5.0)
    raised = local.array.copy()
    raised[32:48, 32:48] += 30.0
    dsm = local.with_array(raised)
    footprint = np.array([[-40, -40], [40, -40], [40, 40], [-40, 40]])

    flattened = flatten_under_footprints(dsm, [footprint], margin_m=10.0)

    assert flattened is not dsm
    assert dsm.array[40, 40] - flattened.array[40, 40] > 25.0
    assert abs(flattened.array[40, 40] - local.array[40, 40]) < 1.0
    np.testing.assert_array_equal(dsm.array, raised)
    assert np.isfinite(flattened.array).all()


@pytest.mark.parametrize(
    ("lat", "lon", "resolution", "token"),
    [
        (40, -4, 30, "Copernicus_DSM_COG_10_N40_00_W004_00_DEM"),
        (-1, 7, 90, "Copernicus_DSM_COG_30_S01_00_E007_00_DEM"),
    ],
)
def test_copernicus_public_tile_naming(lat, lon, resolution, token) -> None:
    assert copernicus_tile_name(lat, lon, resolution) == token
    url = copernicus_tile_url(lat, lon, resolution)
    assert url == (
        f"https://copernicus-dem-{resolution}m.s3.amazonaws.com/{token}/{token}.tif"
    )
