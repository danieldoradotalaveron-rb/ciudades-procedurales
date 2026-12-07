"""Deterministic regional grammar for building massing and roof silhouettes."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from types import MappingProxyType

import numpy as np

from .mesh import Mesh, make_mesh, merge_meshes


@dataclass(frozen=True, slots=True)
class RegionStyle:
    key: str
    floors: tuple[int, int]
    storey_height_m: float
    upper_setback_m: float
    upper_setback_floors: int
    roof_types: tuple[str, ...]
    roof_pitch_deg: float
    material: str

    @classmethod
    def from_profile(cls, profile: dict) -> "RegionStyle":
        """Build a style from a regional profile (``architecture`` fields)."""

        return _style_from_profile(profile)


@dataclass(frozen=True, slots=True)
class BuildingRecipe:
    region: str
    floors: int
    storey_height_m: float
    upper_setback_m: float
    upper_setback_floors: int
    roof_type: str
    roof_pitch_deg: float
    material: str

    @property
    def wall_height_m(self) -> float:
        return self.floors * self.storey_height_m


GENERIC_STYLE = RegionStyle(
    "generic",
    (3, 8),
    3.1,
    0.8,
    1,
    ("flat", "gable", "hip", "mansard"),
    30.0,
    "generic_masonry",
)

REGION_STYLES = MappingProxyType({"generic": GENERIC_STYLE})
_REGIONS_DIR = Path(__file__).resolve().parents[2] / "presets" / "regions"
_ROOFS = ("flat", "gable", "hip", "mansard")


def _style_from_profile(profile: dict) -> RegionStyle:
    if not isinstance(profile, dict):
        raise ValueError("region profile must be a mapping")
    arch = profile.get("architecture") or {}
    rules = arch.get("grammar") or {}
    base = GENERIC_STYLE
    floors = tuple(int(v) for v in rules.get("floors", base.floors))
    roofs = tuple(rules.get("roof_types", base.roof_types))
    if len(floors) != 2 or floors[0] < 1 or floors[1] < floors[0]:
        raise ValueError("grammar floors must be [min, max] with 1 <= min <= max")
    if not roofs or any(r not in _ROOFS for r in roofs):
        raise ValueError(f"grammar roof_types must be drawn from {_ROOFS}")
    return RegionStyle(
        key=str(profile.get("id", base.key)),
        floors=floors,  # type: ignore[arg-type]
        storey_height_m=float(
            rules.get("storey_height_m", arch.get("floor_height_m", base.storey_height_m))
        ),
        upper_setback_m=float(rules.get("upper_setback_m", base.upper_setback_m)),
        upper_setback_floors=int(
            rules.get("upper_setback_floors", base.upper_setback_floors)
        ),
        roof_types=roofs,
        roof_pitch_deg=float(
            rules.get("roof_pitch_deg", arch.get("roof_pitch_deg", base.roof_pitch_deg))
        ),
        material=str(rules.get("material", base.material)),
    )


def load_region_style(path: str | Path) -> RegionStyle:
    """Load a regional profile JSON and return its building style."""

    return _style_from_profile(json.loads(Path(path).read_text(encoding="utf-8")))


def available_regions() -> tuple[str, ...]:
    """Built-in style names plus the profiles shipped in presets/regions."""

    shipped = sorted(p.stem for p in _REGIONS_DIR.glob("*.json"))
    return tuple(REGION_STYLES) + tuple(n for n in shipped if n not in REGION_STYLES)


def resolve_style(region: "str | Path | RegionStyle") -> RegionStyle:
    """Accept a RegionStyle, ``"generic"``, a profile path or a shipped profile id."""

    if isinstance(region, RegionStyle):
        return region
    if isinstance(region, str) and region in REGION_STYLES:
        return REGION_STYLES[region]
    path = Path(region)
    if not path.is_file() and isinstance(region, str):
        path = _REGIONS_DIR / f"{region}.json"
    if not path.is_file():
        choices = ", ".join(available_regions())
        raise ValueError(f"unknown region {str(region)!r}; expected one of: {choices}")
    return load_region_style(path)


def _stable_pick(key: str, seed: int, count: int, channel: str) -> int:
    payload = f"pac-procgen:{key}:{int(seed)}:{channel}".encode("utf-8")
    value = int.from_bytes(hashlib.blake2b(payload, digest_size=8).digest(), "big")
    return value % count


def building_recipe(
    region: "str | Path | RegionStyle",
    *,
    floors: int | None = None,
    seed: int = 0,
) -> BuildingRecipe:
    """Resolve a deterministic regional production rule."""

    style = resolve_style(region)
    key = style.key
    if floors is None:
        span = style.floors[1] - style.floors[0] + 1
        selected_floors = style.floors[0] + _stable_pick(key, seed, span, "floors")
    else:
        selected_floors = int(floors)
        if selected_floors < 1:
            raise ValueError("floors must be at least one")
    roof_index = _stable_pick(key, seed, len(style.roof_types), "roof")
    return BuildingRecipe(
        region=key,
        floors=selected_floors,
        storey_height_m=style.storey_height_m,
        upper_setback_m=style.upper_setback_m,
        upper_setback_floors=min(style.upper_setback_floors, selected_floors - 1),
        roof_type=style.roof_types[roof_index],
        roof_pitch_deg=style.roof_pitch_deg,
        material=style.material,
    )


def _box(width: float, depth: float, z0: float, z1: float, material: str) -> Mesh:
    x, y = width / 2.0, depth / 2.0
    vertices = np.array(
        [
            (-x, -y, z0),
            (x, -y, z0),
            (x, y, z0),
            (-x, y, z0),
            (-x, -y, z1),
            (x, -y, z1),
            (x, y, z1),
            (-x, y, z1),
        ],
        dtype=np.float32,
    )
    faces = np.array(
        [
            (0, 2, 1),
            (0, 3, 2),
            (4, 5, 6),
            (4, 6, 7),
            (0, 1, 5),
            (0, 5, 4),
            (1, 2, 6),
            (1, 6, 5),
            (2, 3, 7),
            (2, 7, 6),
            (3, 0, 4),
            (3, 4, 7),
        ],
        dtype=np.int32,
    )
    return make_mesh(vertices, faces, material)


def _gable_roof(
    width: float, depth: float, z: float, height: float, material: str
) -> Mesh:
    x, y = width / 2.0, depth / 2.0
    if width >= depth:
        vertices = np.array(
            [
                (-x, -y, z),
                (x, -y, z),
                (x, y, z),
                (-x, y, z),
                (-x, 0, z + height),
                (x, 0, z + height),
            ]
        )
        faces = np.array(
            [(0, 1, 5), (0, 5, 4), (3, 4, 5), (3, 5, 2), (0, 4, 3), (1, 2, 5)]
        )
    else:
        vertices = np.array(
            [
                (-x, -y, z),
                (x, -y, z),
                (x, y, z),
                (-x, y, z),
                (0, -y, z + height),
                (0, y, z + height),
            ]
        )
        faces = np.array(
            [(0, 4, 1), (3, 2, 5), (0, 3, 5), (0, 5, 4), (1, 4, 5), (1, 5, 2)]
        )
    return make_mesh(vertices, faces, material)


def _hip_roof(
    width: float, depth: float, z: float, height: float, material: str
) -> Mesh:
    x, y = width / 2.0, depth / 2.0
    if width >= depth:
        ridge = max(0.0, x - y)
        vertices = np.array(
            [
                (-x, -y, z),
                (x, -y, z),
                (x, y, z),
                (-x, y, z),
                (-ridge, 0, z + height),
                (ridge, 0, z + height),
            ]
        )
    else:
        ridge = max(0.0, y - x)
        vertices = np.array(
            [
                (-x, -y, z),
                (x, -y, z),
                (x, y, z),
                (-x, y, z),
                (0, -ridge, z + height),
                (0, ridge, z + height),
            ]
        )
    faces = np.array([(0, 1, 5), (0, 5, 4), (1, 2, 5), (2, 3, 4), (2, 4, 5), (3, 0, 4)])
    return make_mesh(vertices, faces, material)


def _mansard_roof(
    width: float, depth: float, z: float, height: float, material: str
) -> Mesh:
    inset = min(width, depth) * 0.19
    x0, y0 = width / 2.0, depth / 2.0
    x1, y1 = x0 - inset, y0 - inset
    vertices = np.array(
        [
            (-x0, -y0, z),
            (x0, -y0, z),
            (x0, y0, z),
            (-x0, y0, z),
            (-x1, -y1, z + height),
            (x1, -y1, z + height),
            (x1, y1, z + height),
            (-x1, y1, z + height),
        ]
    )
    faces = np.array(
        [
            (0, 1, 5),
            (0, 5, 4),
            (1, 2, 6),
            (1, 6, 5),
            (2, 3, 7),
            (2, 7, 6),
            (3, 0, 4),
            (3, 4, 7),
            (4, 5, 6),
            (4, 6, 7),
        ]
    )
    return make_mesh(vertices, faces, material)


def generate_building(
    width_m: float,
    depth_m: float,
    *,
    region: "str | Path | RegionStyle" = "generic",
    floors: int | None = None,
    seed: int = 0,
) -> Mesh:
    """Generate regional massing and a roof as one engine-neutral mesh."""

    width, depth = float(width_m), float(depth_m)
    if not np.isfinite([width, depth]).all() or min(width, depth) <= 2.0:
        raise ValueError("width_m and depth_m must be finite and greater than 2 m")
    recipe = building_recipe(region, floors=floors, seed=seed)
    wall_top = recipe.wall_height_m
    upper_floors = recipe.upper_setback_floors
    lower_top = wall_top - upper_floors * recipe.storey_height_m
    parts = [_box(width, depth, 0.0, lower_top, recipe.material)]
    upper_width, upper_depth = width, depth
    if upper_floors:
        inset = min(recipe.upper_setback_m, (min(width, depth) - 2.0) / 2.0)
        upper_width = width - 2.0 * inset
        upper_depth = depth - 2.0 * inset
        parts.append(
            _box(upper_width, upper_depth, lower_top, wall_top, recipe.material)
        )

    # A thin cornice keeps roof and wall silhouettes readable at low LOD.
    parts.append(
        _box(
            upper_width + 0.25,
            upper_depth + 0.25,
            wall_top,
            wall_top + 0.18,
            recipe.material,
        )
    )
    roof_z = wall_top + 0.18
    short_span = min(upper_width, upper_depth)
    roof_height = max(
        0.35, short_span * 0.5 * np.tan(np.radians(recipe.roof_pitch_deg))
    )
    if recipe.roof_type == "flat":
        roof = _box(upper_width, upper_depth, roof_z, roof_z + 0.28, recipe.material)
    elif recipe.roof_type == "gable":
        roof = _gable_roof(
            upper_width, upper_depth, roof_z, roof_height, recipe.material
        )
    elif recipe.roof_type == "hip":
        roof = _hip_roof(upper_width, upper_depth, roof_z, roof_height, recipe.material)
    elif recipe.roof_type == "mansard":
        roof = _mansard_roof(
            upper_width, upper_depth, roof_z, roof_height, recipe.material
        )
    else:  # pragma: no cover - guarded by the region table
        raise AssertionError(f"unsupported roof rule: {recipe.roof_type}")
    parts.append(roof)
    return merge_meshes(parts)
