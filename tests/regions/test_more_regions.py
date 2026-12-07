import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGIONS = ROOT / "presets/regions"
SCHEMA_PATH = REGIONS / "region.schema.json"
NAMES = ["new_york", "tokyo", "lisbon"]


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source_ids(value, out=None):
    out = [] if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "_sources":
                out.extend(v)
            source_ids(v, out)
    elif isinstance(value, list):
        for v in value:
            source_ids(v, out)
    return out


@pytest.mark.parametrize("name", NAMES)
def test_profile_validates(name):
    jsonschema = pytest.importorskip("jsonschema")
    schema = load(SCHEMA_PATH)
    cls = jsonschema.validators.validator_for(schema)
    validator = cls(schema, format_checker=jsonschema.FormatChecker())
    errors = list(validator.iter_errors(load(REGIONS / f"{name}.json")))
    assert not errors, "\n".join(e.message for e in errors)


@pytest.mark.parametrize("name", NAMES)
def test_sources_resolve_without_orphans(name):
    p = load(REGIONS / f"{name}.json")
    assert p["id"] == name
    assert p["signage"]["locale"] == p["locale"]
    refs = set(source_ids(p))
    catalog = set(p["source_catalog"])
    assert refs == catalog
    assert "production_convention" in refs
    for sid, s in p["source_catalog"].items():
        if sid != "production_convention":
            assert s["url"].startswith("https://") and s["retrieved"]


def test_profiles_are_distinct():
    ps = [load(REGIONS / f"{n}.json") for n in NAMES]
    assert len({p["locale"] for p in ps}) == 3
    assert len({p["architecture"]["preferred_block_style"] for p in ps}) == 3
