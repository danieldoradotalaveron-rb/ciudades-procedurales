"""Per-look palette override of the pixel-art pass (pixel_art.palette)."""
from __future__ import annotations

import numpy as np
import pytest

from src.compositor.pixelart import ACCENT_GROUPS, build_palette


def test_override_changes_only_what_it_names():
    base, g = build_palette()
    sep, g2 = build_palette({"ramps": {"sky": [(0.05, 0.03, 0.02), (0.30, 0.22, 0.14)]}})
    assert np.array_equal(g, g2) and len(sep) == len(base)
    assert not np.allclose(sep[g == "sky"], base[g == "sky"])
    assert np.array_equal(sep[g != "sky"], base[g != "sky"])


def test_tint_spares_the_accents_and_bad_groups_fail():
    base, g = build_palette()
    t, _ = build_palette({"tint": [1.1, 0.95, 0.7]})
    acc = np.isin(g, list(ACCENT_GROUPS))
    assert np.array_equal(t[acc], base[acc]) and not np.allclose(t[~acc], base[~acc])
    with pytest.raises(ValueError):
        build_palette({"ramps": {"lasers": [(0, 0, 0), (1, 1, 1)]}})


def test_presets_can_extend_presets(tmp_path, monkeypatch):
    import json
    from src.scene import resolve
    (tmp_path / "looks").mkdir()
    (tmp_path / "looks" / "base.json").write_text(json.dumps({"grading": {"a": 1, "b": 2}, "pixel_art": {"x": 1}}))
    (tmp_path / "looks" / "warm.json").write_text(json.dumps({"extends": ["base"], "grading": {"b": 3}}))
    (tmp_path / "looks" / "loop.json").write_text(json.dumps({"extends": ["looks/loop"]}))
    monkeypatch.setattr(resolve, "PRESETS", tmp_path)
    assert resolve._load_preset("looks", "warm") == {"grading": {"a": 1, "b": 3}, "pixel_art": {"x": 1}}
    with pytest.raises(ValueError, match="cycle"):
        resolve._load_preset("looks", "loop")
