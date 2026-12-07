"""Alternative render styles of the art pass (src/compositor/styles.py)."""
from __future__ import annotations

import numpy as np
import pytest

from src.compositor import styles

C_FIRE = 2


def _img():
    r = np.random.default_rng(0)
    return (r.random((64, 36, 3)) * 0.3).astype(np.float32), np.zeros((64, 36), np.int64)


def test_spec_defaults_and_rejects_unknown():
    assert styles.spec({})["kind"] == "pixel" and styles.spec({"style": "mono"})["kind"] == "mono"
    with pytest.raises(ValueError):
        styles.spec({"style": "watercolour"})


def test_mono_has_levels_and_keeps_fire():
    img, cls = _img()
    cls[:8] = C_FIRE
    out = styles.mono(img, cls, {"levels": 4}, C_FIRE)
    assert len(np.unique(out[8:].reshape(-1, 3), axis=0)) <= 4
    assert np.array_equal(out[:8], img[:8])


def test_halftone_is_two_colours_and_deterministic():
    img, cls = _img()
    a, b = styles.halftone(img, cls, {"cell": 4}, C_FIRE), styles.halftone(img, cls, {"cell": 4}, C_FIRE)
    assert np.array_equal(a, b) and len(np.unique(a.reshape(-1, 3), axis=0)) <= 2


def test_suggest_levels_spans_the_measured_range():
    r = np.random.default_rng(1)
    night = (r.random((40, 30, 3)) * 0.12 * 255).astype(np.uint8)
    lv = styles.suggest_levels([night])
    assert 0.0 <= lv["black"] < lv["white"] <= 0.13
    out = styles.halftone(night.astype(np.float32) / 255, np.zeros((40, 30), np.int64), {"cell": 4, **lv}, C_FIRE)
    ink = (out.sum(-1) > 1.0).mean()
    assert 0.05 < ink < 0.95                                # a closed night now spreads over the screen
