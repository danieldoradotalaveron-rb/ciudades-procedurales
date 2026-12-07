from pathlib import Path

import numpy as np

from src.post.colour import extract_palette, ramp, read_gpl, read_hex


def test_hex_and_gpl_are_decoded_to_linear(tmp_path: Path):
    hex_path = tmp_path / "look.hex"
    hex_path.write_text("#000000\n#808080 mid grey\n#ffffff\n", encoding="utf-8")
    palette = read_hex(hex_path)
    assert palette.shape == (3, 3)
    np.testing.assert_allclose(palette[1], 0.21586, atol=2e-4)

    gpl_path = tmp_path / "look.gpl"
    gpl_path.write_text("GIMP Palette\nName: test\n# comment\n255 0 0 red\n", encoding="utf-8")
    np.testing.assert_allclose(read_gpl(gpl_path), [[1, 0, 0]], atol=1e-7)


def test_ramp_maps_luminance_endpoints():
    image = np.array([[[0, 0, 0], [1, 1, 1]]], dtype=np.float32)
    palette = np.array([[0.1, 0.2, 0.3], [0.8, 0.7, 0.6]], dtype=np.float32)
    np.testing.assert_allclose(ramp(image, palette), palette[None, ...], atol=1e-7)


def test_palette_extraction_is_deterministic_and_population_sorted():
    image = np.zeros((10, 10, 3), dtype=np.float32)
    image[:2] = (1.0, 0.0, 0.0)
    image[2:] = (0.0, 0.0, 1.0)
    first = extract_palette(image, 2)
    second = extract_palette(image, 2)
    np.testing.assert_allclose(first, second)
    np.testing.assert_allclose(first[0], (0.0, 0.0, 1.0), atol=2e-5)
    np.testing.assert_allclose(first[1], (1.0, 0.0, 0.0), atol=2e-5)
