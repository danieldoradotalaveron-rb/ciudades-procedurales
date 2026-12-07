from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("skimage")

from src.procgen import RegionStyle, generate_building
from src.procgen.grammar import GENERIC_STYLE, load_region_style

ROOT = Path(__file__).resolve().parents[2]
MADRID = ROOT / "presets/regions/madrid.json"
PARIS = ROOT / "presets/regions/paris.json"

# Top z (m) and face count of a 20 x 14 m building for seeds 0..5, recorded
# from the former hard-coded tables: the look must not change.
OLD_MADRID = [
    (25.42026, 42), (15.97026, 42), (22.27026, 42),
    (15.97026, 42), (19.36, 48), (19.36, 48),
]
OLD_PARIS = [
    (23.71326, 46), (23.71326, 46), (26.76326, 42),
    (23.71326, 46), (23.71326, 46), (23.71326, 46),
]


@pytest.mark.parametrize(
    "path,expected,material",
    [(MADRID, OLD_MADRID, "madrid_warm_masonry"), (PARIS, OLD_PARIS, "paris_limestone_slate")],
)
def test_profiles_reproduce_old_dimensions(path, expected, material) -> None:
    for region in (path, load_region_style(path), str(path)):
        for seed, (top, faces) in enumerate(expected):
            mesh = generate_building(20.0, 14.0, region=region, seed=seed)
            lo, hi = mesh.bounds
            np.testing.assert_allclose(lo, (-10.0, -7.0, 0.0), atol=1e-5)
            np.testing.assert_allclose(hi, (10.0, 7.0, top), atol=1e-4)
            assert len(mesh.faces) == faces
            assert mesh.material == material


def test_from_profile_and_defaults() -> None:
    style = RegionStyle.from_profile(json.loads(MADRID.read_text()))
    assert style.key == "madrid" and style.floors == (4, 7)
    # A profile without grammar rules falls back to generic, keeping its own floor height.
    bare = RegionStyle.from_profile(
        {"id": "x", "architecture": {"floor_height_m": 4.0, "roof_pitch_deg": 10}}
    )
    assert bare.floors == GENERIC_STYLE.floors and bare.storey_height_m == 4.0
    assert bare.roof_pitch_deg == 10.0
    assert GENERIC_STYLE.key == "generic"


def test_bad_rules_rejected() -> None:
    with pytest.raises(ValueError):
        RegionStyle.from_profile({"id": "x", "architecture": {"grammar": {"roof_types": ["dome"]}}})
    with pytest.raises(ValueError):
        RegionStyle.from_profile({"id": "x", "architecture": {"grammar": {"floors": [5, 2]}}})
