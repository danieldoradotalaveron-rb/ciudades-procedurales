"""The generator refactor gate: Paris renders bit-identical to tests/golden/paris.json.

Needs the GPU and ~90 s, so it is opt-in:

    PAC_GOLDEN=1 python -m pytest tests/test_golden.py
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("PAC_GOLDEN") != "1", reason="set PAC_GOLDEN=1 (GPU, ~90 s)")


def test_paris_is_bit_identical():
    from src.validation.golden import STAGES, check
    ok, report = check(STAGES)
    assert ok, "\n".join(report)
