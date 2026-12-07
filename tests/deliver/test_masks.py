import json
from pathlib import Path

from PIL import Image, ImageChops
import pytest

from src.deliver.masks import load_mask_spec, rectangle_pixels, render_mask, validate_mask_spec


ROOT = Path(__file__).resolve().parents[2]


def test_normalized_rectangles_and_committed_masks(tmp_path):
    source = ROOT / "presets/deliver/instagram_reels_mask.json"
    spec = load_mask_spec(source)
    assert rectangle_pixels(spec["rectangles"][0], 1080, 1920) == (0, 0, 1080, 221)
    generated = render_mask(spec, tmp_path / "mask.png")
    with Image.open(generated) as image:
        assert image.mode == "L"
        assert image.size == (1080, 1920)
        assert image.getpixel((10, 10)) == 255
        assert image.getpixel((540, 960)) == 0
    for name in ("instagram_reels_mask.png", "instagram_stories_mask.png"):
        preset_dir = ROOT / "presets/deliver"
        with Image.open(preset_dir / name) as image:
            assert image.size == (1080, 1920)
            assert image.mode == "L"
            regenerated = render_mask(
                load_mask_spec(preset_dir / name.replace(".png", ".json")),
                tmp_path / f"regenerated-{name}",
            )
            with Image.open(regenerated) as expected:
                assert ImageChops.difference(image, expected).getbbox() is None


def test_specs_reject_non_normalized_and_malformed_rectangles(tmp_path):
    valid = {
        "coordinate_space": "normalized_top_left",
        "canvas_px": [1080, 1920],
        "rectangles": [{"id": "top", "x": 0, "y": 0, "width": 1, "height": 0.1}],
    }
    assert validate_mask_spec(valid) == valid

    outside = {
        **valid,
        "rectangles": [{"id": "bad", "x": 0.9, "y": 0, "width": 0.2, "height": 0.1}],
    }
    with pytest.raises(ValueError, match="exceeds normalized canvas"):
        validate_mask_spec(outside)
    duplicate = {
        **valid,
        "rectangles": [valid["rectangles"][0], valid["rectangles"][0]],
    }
    with pytest.raises(ValueError, match="duplicate"):
        validate_mask_spec(duplicate)

    path = tmp_path / "array.json"
    path.write_text(json.dumps([]), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        load_mask_spec(path)
