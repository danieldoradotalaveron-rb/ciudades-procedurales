"""Capabilities from another directory + validators registered from outside src/infer (what src/studio/ does)."""
from __future__ import annotations

import pytest

from src.infer.capabilities import SEMANTIC_VALIDATORS, CapabilityRegistry, register_validator
from src.infer.schema import SchemaError

TOML = '[capability]\nname = "ext_cap"\ndescription = "Infrastructure smoke test: return the exact structured input."\nsystem_prompt = "Return the user JSON exactly, with no additions or prose."\nrequires_vision = false\ncontext_selector = "input"\nsemantic_validator = "ext_only_ok_test"\n\n[schemas]\ninput = \'\'\'\n{"type":"object","required":["message"],"additionalProperties":false,"properties":{"message":{"type":"string","minLength":1,"maxLength":2000},"tags":{"type":"array","maxItems":16,"items":{"type":"string","maxLength":80}}}}\n\'\'\'\noutput = \'\'\'\n{"type":"object","required":["message"],"additionalProperties":false,"properties":{"message":{"type":"string","minLength":1,"maxLength":2000},"tags":{"type":"array","maxItems":16,"items":{"type":"string","maxLength":80}}}}\n\'\'\'\n\n[policy]\nmax_retries = 2\nallow_remote_fallback = false\n\n[budget]\nmax_input_tokens = 1024\nmax_output_tokens = 1024\nmax_total_tokens = 2048\nmax_cost_eur = 0.0\nmax_seconds = 20.0\n\n[[models]]\nmodel = "qwen3.5:4b"\nbackend = "ollama"\nremote = false\nvision = true\ninput_eur_per_million = 0.0\noutput_eur_per_million = 0.0\n'


def _only_ok(request, response):
    if response.get("message") != "ok":
        raise SchemaError("$.message: not ok")


@pytest.fixture(autouse=True)
def _clean():
    yield
    SEMANTIC_VALIDATORS.pop("ext_only_ok_test", None)


def test_registry_from_another_directory_with_a_registered_validator(tmp_path):
    (tmp_path / "ext.toml").write_text(TOML)
    reg = CapabilityRegistry(tmp_path)
    cap = reg.get("ext_cap")
    with pytest.raises(SchemaError, match="unknown semantic validator"):       # not registered yet
        cap.validate_output({}, {"message": "ok"})
    register_validator("ext_only_ok_test", _only_ok)                          # after loading: still honoured
    cap.validate_output({}, {"message": "ok"})
    with pytest.raises(SchemaError, match="not ok"):
        cap.validate_output({}, {"message": "no"})
    assert [c["name"] for c in reg.list()] == ["ext_cap"]


def test_register_validator_refuses_to_shadow_silently():
    register_validator("ext_only_ok_test", _only_ok)
    register_validator("ext_only_ok_test", _only_ok)                          # same function: idempotent
    with pytest.raises(ValueError, match="already registered"):
        register_validator("ext_only_ok_test", lambda r, v: None)
    register_validator("ext_only_ok_test", lambda r, v: None, replace=True)
    with pytest.raises(ValueError):
        register_validator("", _only_ok)
