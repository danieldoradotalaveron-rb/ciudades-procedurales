"""Grammar tests never write to the real inference telemetry (~/.cache/paris-after-collapse/infer/calls.jsonl): P->G F4."""
import pytest


@pytest.fixture(autouse=True)
def _private_telemetry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    yield
