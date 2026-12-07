import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BLOCKS = ("grading", "pixel_art")


def test_look_matches_scene():
    look = json.loads((ROOT / "presets/looks/collapse-noir-pixel.json").read_text())
    scene = json.loads((ROOT / "scenes/paris-after-collapse/scene.json").read_text())
    assert isinstance(look["_description"], str) and look["_description"]
    for b in BLOCKS:
        assert look[b] == scene[b]


LOOKS = sorted((ROOT / "presets/looks").glob("*.json"))
RGB_KEYS = ("bloom_tint", "halation_tint", "shadow_tint")
# key -> (min, max), inclusive, for the numeric fields of the grading block
GRADING_RANGES = {
    "exposure": (0.2, 3.0), "breathing_amplitude": (0.0, 0.2), "bloom_threshold": (0.5, 3.0),
    "bloom_amount": (0.0, 0.5), "bloom_sigma_px": (1.0, 100.0), "halation_amount": (0.0, 0.5),
    "halation_sigma_px": (0.5, 50.0), "shadow_lift": (0.0, 0.1), "warm_bias": (-0.2, 0.2),
    "saturation": (0.0, 2.5), "contrast": (0.5, 2.5), "s_curve": (0.0, 1.0), "vignette": (0.0, 1.0),
    "chromatic_px": (0, 4),
}
MATRIX_RANGES = {"tint_strength": (0.0, 0.5), "scanline_strength": (0.0, 0.5),
                 "scanline_period": (1, 8), "green_bloom": (0.0, 1.0), "grain": (0.0, 4.0)}
CLUSTER_KEYS = {"sky", "smoke", "distant", "mid", "near", "water", "fire", "thin"}


def _in(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def test_there_are_alternative_looks():
    assert {"collapse-noir-pixel", "dawn", "overcast"} <= {p.stem for p in LOOKS}


@pytest.mark.parametrize("path", LOOKS, ids=lambda p: p.stem)
def test_look_has_required_blocks_and_ranges(path):
    look = json.loads(path.read_text())
    assert isinstance(look["_description"], str) and look["_description"]
    assert set(BLOCKS) <= set(look)
    g, px = look["grading"], look["pixel_art"]
    assert isinstance(g["tonemap"], str) and g["tonemap"]
    for k, (lo, hi) in GRADING_RANGES.items():
        assert _in(g[k], lo, hi), (k, g[k])
    for k in RGB_KEYS:
        assert len(g[k]) == 3 and all(_in(c, 0.0, 1.0) for c in g[k]), k
    for k, (lo, hi) in MATRIX_RANGES.items():
        assert _in(g["matrix"][k], lo, hi), k
    assert isinstance(g["matrix"]["enabled"], bool) and isinstance(g["mobile"]["enabled"], bool)
    assert set(px["cluster_sizes"]) == CLUSTER_KEYS
    assert all(isinstance(v, int) and 1 <= v <= 8 for v in px["cluster_sizes"].values())
    assert 0 < px["mid_m"] < px["distant_m"]
    assert all(_in(v, 0.0, 0.1) for v in px["dither_amplitude"].values())
    assert isinstance(px["palette_size"], int) and 8 <= px["palette_size"] <= 256
    assert px["edge_preserve"] and all(isinstance(s, str) for s in px["edge_preserve"])
