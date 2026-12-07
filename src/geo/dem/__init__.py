"""Terrain elevation acquisition and local-grid processing."""

from .adapters import (
    CNIG_LICENSE,
    COPERNICUS_LICENSE,
    FABDEM_LICENSE,
    ICGC_MET1_LICENSE,
    ICGC_MET2_LICENSE,
    DEMSourceError,
    copernicus_tile_name,
    copernicus_tile_url,
    fetch_dtm,
    read_local_geotiffs,
)
from .model import Heightfield
from .operations import flatten_under_footprints, to_local_grid

__all__ = [
    "CNIG_LICENSE",
    "COPERNICUS_LICENSE",
    "DEMSourceError",
    "FABDEM_LICENSE",
    "Heightfield",
    "ICGC_MET1_LICENSE",
    "ICGC_MET2_LICENSE",
    "copernicus_tile_name",
    "copernicus_tile_url",
    "fetch_dtm",
    "flatten_under_footprints",
    "read_local_geotiffs",
    "to_local_grid",
]
