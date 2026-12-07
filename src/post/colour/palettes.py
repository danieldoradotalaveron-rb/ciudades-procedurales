"""Palette file readers, gradient mapping and deterministic Oklab k-means."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Sequence

import numpy as np
from numpy.typing import ArrayLike, NDArray

from .colourspaces import linear_rgb_to_oklab, oklab_to_linear_rgb, srgb_to_linear


_HEX = re.compile(r"(?:#|0x)?([0-9a-fA-F]{6})(?:\s.*)?$")


def read_hex(path: str | Path) -> NDArray[np.float32]:
    """Read one six-digit sRGB colour per line and return linear RGB."""

    colours: list[list[int]] = []
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        for number, original in enumerate(handle, 1):
            line = original.strip()
            if not line or line.startswith(";"):
                continue
            match = _HEX.fullmatch(line)
            if not match:
                raise ValueError(f"invalid HEX colour on line {number}")
            token = match.group(1)
            colours.append([int(token[index : index + 2], 16) for index in (0, 2, 4)])
    if not colours:
        raise ValueError("palette contains no colours")
    return srgb_to_linear(np.asarray(colours, dtype=np.float32) / 255.0)


def read_gpl(path: str | Path) -> NDArray[np.float32]:
    """Read a GIMP .gpl sRGB palette and return linear RGB."""

    colours: list[list[int]] = []
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        lines = iter(enumerate(handle, 1))
        try:
            _, header = next(lines)
        except StopIteration as exc:
            raise ValueError("empty GPL palette") from exc
        if header.strip() != "GIMP Palette":
            raise ValueError("not a GIMP Palette file")
        for number, original in lines:
            line = original.strip()
            if not line or line.startswith("#") or ":" in line.split(maxsplit=1)[0]:
                continue
            parts = line.split()
            if len(parts) < 3:
                continue
            try:
                rgb = [int(value) for value in parts[:3]]
            except ValueError as exc:
                raise ValueError(f"invalid GPL colour on line {number}") from exc
            if any(value < 0 or value > 255 for value in rgb):
                raise ValueError(f"GPL colour outside 0..255 on line {number}")
            colours.append(rgb)
    if not colours:
        raise ValueError("palette contains no colours")
    return srgb_to_linear(np.asarray(colours, dtype=np.float32) / 255.0)


def ramp(
    image: ArrayLike,
    palette: ArrayLike,
    *,
    stops: Sequence[float] | None = None,
) -> NDArray[np.float32]:
    """Map Rec.709 luminance to a piecewise-linear palette ramp."""

    value = np.asarray(image, dtype=np.float32)
    colours = np.asarray(palette, dtype=np.float32)
    if value.shape[-1:] != (3,) or colours.ndim != 2 or colours.shape[1] != 3 or len(colours) < 2:
        raise ValueError("image and palette must be RGB; palette needs at least two colours")
    positions = np.linspace(0.0, 1.0, len(colours), dtype=np.float32) if stops is None else np.asarray(stops, dtype=np.float32)
    if positions.shape != (len(colours),) or np.any(np.diff(positions) <= 0):
        raise ValueError("stops must be strictly increasing and match the palette")
    luminance = np.clip(np.sum(value * (0.2126, 0.7152, 0.0722), axis=-1), positions[0], positions[-1])
    output = np.stack([np.interp(luminance, positions, colours[:, channel]) for channel in range(3)], axis=-1)
    return output.astype(np.float32)


def _initial_centres(points: NDArray[np.float32], count: int) -> NDArray[np.float32]:
    centres = [points[np.argmin(points[:, 0])]]
    distance = np.sum((points - centres[0]) ** 2, axis=1)
    for _ in range(1, count):
        index = int(np.argmax(distance))
        centres.append(points[index])
        distance = np.minimum(distance, np.sum((points - points[index]) ** 2, axis=1))
    return np.asarray(centres, dtype=np.float32)


def extract_palette(
    image: ArrayLike,
    count: int = 8,
    *,
    max_samples: int = 65_536,
    max_iterations: int = 40,
    tolerance: float = 1e-5,
) -> NDArray[np.float32]:
    """Extract a deterministic, population-sorted palette by k-means in Oklab."""

    value = np.asarray(image, dtype=np.float32)
    if value.ndim != 3 or value.shape[-1] != 3:
        raise ValueError("image must have shape H x W x 3")
    if count < 1:
        raise ValueError("count must be positive")
    pixels = np.clip(value.reshape(-1, 3), 0.0, 1.0)
    if not len(pixels):
        raise ValueError("image is empty")
    if len(pixels) > max_samples:
        indices = np.linspace(0, len(pixels) - 1, max_samples, dtype=np.intp)
        pixels = pixels[indices]
    points = linear_rgb_to_oklab(pixels)
    unique = np.unique(points, axis=0)
    if count > len(unique):
        raise ValueError("count exceeds the number of distinct colours")
    centres = _initial_centres(unique, count)
    labels = np.zeros(len(points), dtype=np.intp)
    for _ in range(max_iterations):
        distances = np.sum((points[:, None, :] - centres[None, :, :]) ** 2, axis=2)
        labels = np.argmin(distances, axis=1)
        updated = centres.copy()
        for index in range(count):
            members = points[labels == index]
            if len(members):
                updated[index] = members.mean(axis=0)
        if float(np.max(np.abs(updated - centres))) <= tolerance:
            centres = updated
            break
        centres = updated
    populations = np.bincount(labels, minlength=count)
    order = np.argsort(-populations, kind="stable")
    return np.clip(oklab_to_linear_rgb(centres[order]), 0.0, 1.0).astype(np.float32)
