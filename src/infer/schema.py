"""Small dependency-free JSON Schema validator.

It implements the validation vocabulary used by capability contracts.  Unsupported
keywords fail closed, which is safer than silently accepting an unvalidated result.
"""

from __future__ import annotations

import math
import re
from typing import Any


class SchemaError(ValueError):
    """Raised when a value does not satisfy its declared contract."""


class SemanticError(SchemaError):
    """The value has the right shape but fails a semantic validator (ids that do not exist, nonsense values)."""


_SUPPORTED = {
    "$schema", "title", "description", "type", "properties", "required",
    "additionalProperties", "items", "minItems", "maxItems", "minLength",
    "maxLength", "pattern", "minimum", "maximum", "exclusiveMinimum",
    "exclusiveMaximum", "enum", "const", "anyOf", "oneOf", "allOf",
}


def validate(value: Any, schema: dict[str, Any], path: str = "$") -> None:
    """Validate *value* or raise :class:`SchemaError` with a useful JSON path."""

    unknown = set(schema) - _SUPPORTED
    if unknown:
        raise SchemaError(f"{path}: unsupported schema keyword(s): {', '.join(sorted(unknown))}")

    if "allOf" in schema:
        for branch in schema["allOf"]:
            validate(value, branch, path)
    if "anyOf" in schema:
        if not any(_valid(value, branch, path) for branch in schema["anyOf"]):
            raise SchemaError(f"{path}: value does not match anyOf")
    if "oneOf" in schema:
        count = sum(_valid(value, branch, path) for branch in schema["oneOf"])
        if count != 1:
            raise SchemaError(f"{path}: value must match exactly one oneOf branch")
    if "const" in schema and value != schema["const"]:
        raise SchemaError(f"{path}: expected constant {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path}: expected one of {schema['enum']!r}")

    expected = schema.get("type")
    if isinstance(expected, list):
        if not any(_is_type(value, item) for item in expected):
            raise SchemaError(f"{path}: expected one of types {expected!r}")
    elif expected and not _is_type(value, expected):
        raise SchemaError(f"{path}: expected {expected}, got {type(value).__name__}")

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                raise SchemaError(f"{path}: missing required property {name!r}")
        additional = schema.get("additionalProperties", True)
        for name, child in value.items():
            if name in properties:
                validate(child, properties[name], f"{path}.{name}")
            elif additional is False:
                raise SchemaError(f"{path}: unexpected property {name!r}")
            elif isinstance(additional, dict):
                validate(child, additional, f"{path}.{name}")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise SchemaError(f"{path}: too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise SchemaError(f"{path}: too many items")
        if isinstance(schema.get("items"), dict):
            for index, child in enumerate(value):
                validate(child, schema["items"], f"{path}[{index}]")
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise SchemaError(f"{path}: string is too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise SchemaError(f"{path}: string is too long")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            raise SchemaError(f"{path}: string does not match pattern")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value):
            raise SchemaError(f"{path}: number must be finite")
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(f"{path}: number is below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(f"{path}: number is above maximum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            raise SchemaError(f"{path}: number is below exclusiveMinimum")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            raise SchemaError(f"{path}: number is above exclusiveMaximum")


def _valid(value: Any, schema: dict[str, Any], path: str) -> bool:
    try:
        validate(value, schema, path)
        return True
    except SchemaError:
        return False


def _is_type(value: Any, expected: str) -> bool:
    checks = {
        "null": value is None,
        "boolean": isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "string": isinstance(value, str),
        "array": isinstance(value, list),
        "object": isinstance(value, dict),
    }
    if expected not in checks:
        raise SchemaError(f"unsupported schema type {expected!r}")
    return checks[expected]
