"""Engine-independent procedural meshes for monuments and regional buildings."""

from .cibeles import CibelesParameters, cibeles_sdf, generate_cibeles
from .fountain import (
    FountainParams,
    fountain_sdf,
    generate_fountain,
    list_presets as list_fountain_presets,
    load_preset as load_fountain_preset,
)
from .grid_block import GridBlockParameters, Parcel, grid_block, grid_block_parcels
from .grammar import (
    REGION_STYLES,
    BuildingRecipe,
    RegionStyle,
    available_regions,
    building_recipe,
    generate_building,
)
from .mesh import Mesh, make_mesh, merge_meshes, vertex_normals
from .spires import spire_cluster, spire_cluster_sdf

__all__ = [
    "GridBlockParameters",
    "Parcel",
    "grid_block",
    "grid_block_parcels",
    "REGION_STYLES",
    "BuildingRecipe",
    "CibelesParameters",
    "FountainParams",
    "Mesh",
    "RegionStyle",
    "available_regions",
    "building_recipe",
    "cibeles_sdf",
    "fountain_sdf",
    "generate_building",
    "generate_fountain",
    "list_fountain_presets",
    "load_fountain_preset",
    "generate_cibeles",
    "make_mesh",
    "merge_meshes",
    "spire_cluster",
    "spire_cluster_sdf",
    "vertex_normals",
]
