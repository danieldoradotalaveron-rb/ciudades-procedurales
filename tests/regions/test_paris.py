import json
from copy import deepcopy
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = ROOT / "presets/regions/paris.json"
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
    assert widths["primary"] > widths["residential"] > widths["footway"]
    assert profile["lighting"]["allowed_colour_temperature_k"][0] <= profile["lighting"]["colour_temperature_k"] <= profile["lighting"]["allowed_colour_temperature_k"][1]
    assert profile["signage"]["locale"] == profile["locale"]


def test_schema_declares_the_profile_contract():
    schema = load(SCHEMA_PATH)
    assert schema["$schema"].endswith("2020-12/schema")
    assert schema["additionalProperties"] is False
    assert {"architecture", "building_heights", "streets", "vegetation", "furniture", "signage", "lighting"} <= set(schema["required"])


# Copied from src/core/ground.py (ROAD_WIDTH); keep in sync by hand.
ENGINE_ROAD_WIDTH = {"motorway": 22, "trunk": 20, "primary": 26, "secondary": 18, "tertiary": 14,
                     "residential": 10, "unclassified": 9, "living_street": 7, "pedestrian": 8, "service": 6,
                     "footway": 4, "path": 3, "cycleway": 3, "track": 4}


def test_street_widths_match_engine_road_width():
    widths = load(PROFILE_PATH)["streets"]["width_m_by_highway_class"]
    common = ENGINE_ROAD_WIDTH.keys() & widths.keys()
    assert common == ENGINE_ROAD_WIDTH.keys()
    for key in common:
        assert widths[key] == ENGINE_ROAD_WIDTH[key], key
