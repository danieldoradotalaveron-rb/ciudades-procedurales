"""Vision capabilities: images travel beside the JSON, never inside it.

A capability with ``requires_vision = true`` and ``images_key = "images"`` takes a list of image paths under that key of
its input. The router removes the key from the text the model reads, loads each file (PNG or JPEG, size-capped) and
sends it as an image part of the same chat message. The output is still JSON validated by schema and semantic validator.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGES = 4
IMAGE_TOKENS_ESTIMATE = 800  # budget accounting per image, until I8 measures it
_MIME = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}


class ImageError(ValueError):
    pass


def data_uri(path: str | Path) -> str:
    source = Path(path)
    try:
        raw = source.read_bytes()
    except OSError as exc:
        raise ImageError(f"cannot read image {source}: {exc}") from exc
    if len(raw) > MAX_IMAGE_BYTES:
        raise ImageError(f"image {source.name} is {len(raw)} bytes (max {MAX_IMAGE_BYTES})")
    mime = next((m for magic, m in _MIME.items() if raw.startswith(magic)), None)
    if mime is None:
        raise ImageError(f"image {source.name} is not a PNG or JPEG")
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def split_images(images_key: str | None, value: Any) -> tuple[Any, list[str]]:
    """(value without the images key, data URIs). Without a key the value is returned untouched."""

    if not images_key or not isinstance(value, dict) or images_key not in value:
        return value, []
    paths = value[images_key]
    if not isinstance(paths, list) or not paths or len(paths) > MAX_IMAGES:
        raise ImageError(f"{images_key!r} must be a list of 1 to {MAX_IMAGES} image paths")
    text = {k: v for k, v in value.items() if k != images_key}
    return text, [data_uri(p) for p in paths]
