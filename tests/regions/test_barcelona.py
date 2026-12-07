import json
from copy import deepcopy
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = ROOT / "presets/regions/barcelona.json"
SCHEMA_PATH = ROOT / "presets/regions/region.schema.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source_references(value, path="$", references=None):
    """Collect every source id recursively instead of assuming fixed nesting."""
    if references is None:
        references = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}"
            if key == "_sources":
                references.extend((source_id, child_path) for source_id in child)
            source_references(child, child_path, references)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            source_references(child, f"{path}[{index}]", references)
    return references


def test_profile_validates_against_json_schema():
    jsonschema = pytest.importorskip("jsonschema")
    profile = load(PROFILE_PATH)
    schema = load(SCHEMA_PATH)

    validator_class = jsonschema.validators.validator_for(schema)
    validator_class.check_schema(schema)
    validator = validator_class(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(profile), key=lambda error: list(error.absolute_path))

    assert not errors, "\n".join(
        f"/{'/'.join(map(str, error.absolute_path))}: {error.message}"
        for error in errors
    )

    non_numeric_height = deepcopy(profile)
    non_numeric_height["building_heights"]["typical_height_m_by_osm_use"]["residential"] = [
        "production_convention"
    ]
    assert not validator.is_valid(non_numeric_height)

    incomplete_size = deepcopy(profile)
    incomplete_size["vegetation"]["tree_frame"]["outer_size_m"] = [1.2]
    assert not validator.is_valid(incomplete_size)

    incomplete_temperature_range = deepcopy(profile)
    incomplete_temperature_range["lighting"]["allowed_colour_temperature_k"] = [2100]
    assert not validator.is_valid(incomplete_temperature_range)


def test_profile_has_all_contract_sections_and_source_traceability():
    profile = load(PROFILE_PATH)
    required = {
        "architecture", "building_heights", "streets", "vegetation",
        "furniture", "signage", "lighting",
    }
    assert required <= profile.keys()
    catalog = profile["source_catalog"]
    for name in required | {"building_heights", "streets"}:
        assert profile[name]["_sources"]
        assert set(profile[name]["_sources"]) <= catalog.keys()
    assert set(profile["_sources"]) <= catalog.keys()
    assert set(profile["building_heights"]["typical_height_m_by_osm_use"]["_sources"]) <= catalog.keys()
    assert set(profile["streets"]["width_m_by_highway_class"]["_sources"]) <= catalog.keys()
    assert set(profile["vegetation"]["tree_frame"]["_sources"]) <= catalog.keys()


def test_every_source_reference_resolves_and_catalog_has_no_orphans():
    profile = load(PROFILE_PATH)
    catalog_ids = set(profile["source_catalog"])
    references = source_references(profile)
    unresolved = [(source_id, path) for source_id, path in references
                  if source_id not in catalog_ids]

    assert not unresolved
    assert {source_id for source_id, _ in references} == catalog_ids


def test_profile_values_are_sane_for_engine_consumers():
    profile = load(PROFILE_PATH)
    heights = profile["building_heights"]["typical_height_m_by_osm_use"]
    widths = profile["streets"]["width_m_by_highway_class"]
    assert all(value > 0 for key, value in heights.items() if key != "_sources")
    assert all(value > 0 for key, value in widths.items() if key != "_sources")
    assert widths["motorway"] > widths["primary"] > widths["residential"] > widths["footway"]
    assert 2100 <= profile["lighting"]["colour_temperature_k"] <= 3000
    assert profile["signage"]["locale"] == profile["locale"]


def test_ensanche_block_geometry_is_consistent():
    profile = load(PROFILE_PATH)
    arch = profile["architecture"]
    geo = arch["block_geometry"]
    assert arch["preferred_block_style"] == geo["style"] == "ensanche"
    assert geo["block_side_m"] + geo["street_width_m"] == pytest.approx(geo["grid_pitch_m"], abs=0.05)
    assert geo["street_width_m"] == 20.0 and geo["chamfer_angle_deg"] == 45.0
    legs = geo["chamfer_length_m"] / 2 ** 0.5
    assert 0 < legs < geo["block_side_m"] / 4
    assert geo["courtyard"]["inset_m"] * 2 < geo["block_side_m"]
    assert geo["floors"]["min"] <= geo["floors"]["typical"] <= geo["floors"]["max"]


def test_block_geometry_rejected_when_incomplete():
    jsonschema = pytest.importorskip("jsonschema")
    schema = load(SCHEMA_PATH)
    validator = jsonschema.validators.validator_for(schema)(schema)
    broken = load(PROFILE_PATH)
    del broken["architecture"]["block_geometry"]["chamfer_angle_deg"]
    assert not validator.is_valid(broken)
    assert validator.is_valid(load(ROOT / "presets/regions/madrid.json"))


def test_schema_declares_the_profile_contract():
    schema = load(SCHEMA_PATH)
    assert schema["$schema"].endswith("2020-12/schema")
    assert schema["additionalProperties"] is False
    assert {"architecture", "building_heights", "streets", "vegetation", "furniture", "signage", "lighting"} <= set(schema["required"])
