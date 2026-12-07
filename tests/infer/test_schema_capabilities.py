from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.infer.capabilities import CapabilityRegistry
from src.infer.schema import SchemaError, validate


class SchemaTests(unittest.TestCase):
    def test_nested_object_and_array(self) -> None:
        schema = {
            "type": "object", "required": ["items"], "additionalProperties": False,
            "properties": {"items": {"type": "array", "minItems": 1,
                                      "items": {"type": "integer", "minimum": 0}}},
        }
        validate({"items": [0, 4]}, schema)
        with self.assertRaisesRegex(SchemaError, r"\$\.items\[1\]"):
            validate({"items": [0, -1]}, schema)

    def test_boolean_is_not_integer(self) -> None:
        with self.assertRaises(SchemaError):
            validate(True, {"type": "integer"})

    def test_unknown_keyword_fails_closed(self) -> None:
        with self.assertRaisesRegex(SchemaError, "unsupported schema keyword"):
            validate("x", {"type": "string", "madeUp": True})

    def test_any_of(self) -> None:
        schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
        validate("yes", schema)
        validate(2, schema)
        with self.assertRaises(SchemaError):
            validate([], schema)


class CapabilityTests(unittest.TestCase):
    def test_default_echo_contract_and_semantics(self) -> None:
        capability = CapabilityRegistry().get("echo_structured")
        value = {"message": "hola", "tags": ["one"]}
        capability.validate_input(value)
        capability.validate_output(value, value)
        self.assertEqual(capability.max_retries, 2)
        self.assertFalse(capability.allow_remote_fallback)
        with self.assertRaises(SchemaError):
            capability.validate_output(value, {"message": "changed", "tags": ["one"]})

    def test_retry_contract_is_capped_at_two(self) -> None:
        contract = '''
[capability]
name = "cap"
[schemas]
input = '{"type":"object"}'
output = '{"type":"object"}'
[policy]
max_retries = 99
[budget]
[[models]]
model = "small"
'''
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "cap.toml").write_text(contract, encoding="utf-8")
            capability = CapabilityRegistry(directory).get("cap")
        self.assertEqual(capability.max_retries, 2)


if __name__ == "__main__":
    unittest.main()
