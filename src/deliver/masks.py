"""Render normalized UI exclusion rectangles as binary PNG masks."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{label} must be a positive integer")
    return value


def validate_mask_spec(data: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and return a normalized-rectangle mask specification."""

    if data.get("coordinate_space") != "normalized_top_left":
        raise ValueError("unsupported mask coordinate space")
    canvas = data.get("canvas_px")
    if not isinstance(canvas, list) or len(canvas) != 2:
        raise ValueError("mask canvas_px must be [width, height]")
    _positive_int(canvas[0], "mask canvas width")
    _positive_int(canvas[1], "mask canvas height")
    rectangles = data.get("rectangles")
    if not isinstance(rectangles, list):
        raise ValueError("mask rectangles must be an array")
    seen_ids: set[str] = set()
    for index, rectangle in enumerate(rectangles):
        if not isinstance(rectangle, Mapping):
            raise ValueError(f"mask rectangle {index} must be an object")
        rectangle_id = rectangle.get("id")
        if not isinstance(rectangle_id, str) or not rectangle_id:
            raise ValueError(f"mask rectangle {index} needs a non-empty id")
        if rectangle_id in seen_ids:
            raise ValueError(f"duplicate mask rectangle id: {rectangle_id}")
        seen_ids.add(rectangle_id)
        values: dict[str, float] = {}
        for key in ("x", "y", "width", "height"):
            if isinstance(rectangle.get(key), bool):
                raise ValueError(f"mask rectangle {rectangle_id} has invalid {key}")
            try:
                values[key] = float(rectangle[key])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"mask rectangle {rectangle_id} has invalid {key}") from exc
            if not math.isfinite(values[key]):
                raise ValueError(f"mask rectangle {rectangle_id} has non-finite {key}")
        if values["x"] < 0 or values["y"] < 0:
            raise ValueError(f"mask rectangle {rectangle_id} starts outside normalized canvas")
        if values["width"] <= 0 or values["height"] <= 0:
            raise ValueError(f"mask rectangle {rectangle_id} must have positive size")
        if values["x"] + values["width"] > 1 or values["y"] + values["height"] > 1:
            raise ValueError(f"mask rectangle {rectangle_id} exceeds normalized canvas")
    return dict(data)


def load_mask_spec(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, Mapping):
        raise ValueError("mask specification must be a JSON object")
    return validate_mask_spec(data)


def rectangle_pixels(rectangle: Mapping[str, float], width: int, height: int) -> tuple[int, int, int, int]:
    """Convert normalized x/y/width/height to a clipped half-open pixel box."""

    x0 = max(0, min(width, round(float(rectangle["x"]) * width)))
    y0 = max(0, min(height, round(float(rectangle["y"]) * height)))
    x1 = max(x0, min(width, round((float(rectangle["x"]) + float(rectangle["width"])) * width)))
    y1 = max(y0, min(height, round((float(rectangle["y"]) + float(rectangle["height"])) * height)))
    return x0, y0, x1, y1


def render_mask(spec: Mapping[str, Any], output: str | Path) -> Path:
    """Write an 8-bit mask where UI exclusion zones are white."""

    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:  # pragma: no cover - dependency error is explicit
        raise RuntimeError("Pillow is required to render mask PNGs") from exc
    spec = validate_mask_spec(spec)
    width, height = (int(value) for value in spec["canvas_px"])
    image = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(image)
    for rectangle in spec["rectangles"]:
        x0, y0, x1, y1 = rectangle_pixels(rectangle, width, height)
        if x1 > x0 and y1 > y0:
            draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=255)
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, format="PNG", optimize=True)
    return destination
