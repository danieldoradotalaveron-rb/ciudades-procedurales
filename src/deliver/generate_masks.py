"""Regenerate committed interface masks from their JSON source."""

from pathlib import Path

from .masks import load_mask_spec, render_mask


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    preset_dir = root / "presets" / "deliver"
    for source in sorted(preset_dir.glob("instagram_*_mask.json")):
        render_mask(load_mask_spec(source), source.with_suffix(".png"))


if __name__ == "__main__":
    main()
