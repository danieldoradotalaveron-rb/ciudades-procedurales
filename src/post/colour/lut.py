"""Read .cube files and apply 3D LUTs with tetrahedral interpolation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shlex
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray


@dataclass(frozen=True)
class LUT3D:
    table: NDArray[np.float32]
    domain_min: NDArray[np.float32]
    domain_max: NDArray[np.float32]
    title: str | None = None

    @property
    def size(self) -> int:
        return int(self.table.shape[0])


def read_cube(path: str | Path) -> LUT3D:
    """Parse the 3D subset of the common IRIDAS .cube format."""

    size: int | None = None
    title: str | None = None
    domain_min = np.zeros(3, dtype=np.float32)
    domain_max = np.ones(3, dtype=np.float32)
    rows: list[list[float]] = []
    with Path(path).open("r", encoding="utf-8-sig") as handle:
        for number, original in enumerate(handle, 1):
            line = original.split("#", 1)[0].strip()
            if not line:
                continue
            parts = shlex.split(line)
            keyword = parts[0].upper()
            try:
                if keyword == "TITLE":
                    title = " ".join(parts[1:])
                elif keyword == "LUT_3D_SIZE":
                    size = int(parts[1])
                elif keyword == "LUT_1D_SIZE":
                    raise ValueError("1D .cube files are not supported")
                elif keyword == "DOMAIN_MIN":
                    domain_min = np.asarray(parts[1:4], dtype=np.float32)
                elif keyword == "DOMAIN_MAX":
                    domain_max = np.asarray(parts[1:4], dtype=np.float32)
                elif len(parts) == 3:
                    rows.append([float(item) for item in parts])
                else:
                    raise ValueError(f"unknown directive {parts[0]!r}")
            except (IndexError, ValueError) as exc:
                raise ValueError(f"invalid .cube line {number}: {original.rstrip()}") from exc
    if size is None or size < 2:
        raise ValueError(".cube is missing a valid LUT_3D_SIZE")
    if len(rows) != size**3:
        raise ValueError(f"expected {size**3} LUT rows, found {len(rows)}")
    if np.any(domain_max <= domain_min):
        raise ValueError("DOMAIN_MAX must be greater than DOMAIN_MIN")
    # The file order has red changing fastest, then green, then blue.
    raw = np.asarray(rows, dtype=np.float32).reshape(size, size, size, 3)
    table = raw.transpose(2, 1, 0, 3).copy()
    return LUT3D(table, domain_min, domain_max, title)


def apply_lut3d(image: ArrayLike, lut: LUT3D) -> NDArray[np.float32]:
    """Apply *lut* using vectorized tetrahedral interpolation."""

    value = np.asarray(image, dtype=np.float32)
    if value.shape[-1:] != (3,):
        raise ValueError("expected an RGB array with a final dimension of 3")
    scaled = np.clip((value - lut.domain_min) / (lut.domain_max - lut.domain_min), 0.0, 1.0)
    coordinate = scaled * (lut.size - 1)
    low = np.minimum(np.floor(coordinate).astype(np.intp), lut.size - 2)
    fraction = coordinate - low
    r, g, b = (low[..., channel] for channel in range(3))
    fr, fg, fb = (fraction[..., channel, None] for channel in range(3))
    table = lut.table
    c000 = table[r, g, b]
    c100 = table[r + 1, g, b]
    c010 = table[r, g + 1, b]
    c001 = table[r, g, b + 1]
    c110 = table[r + 1, g + 1, b]
    c101 = table[r + 1, g, b + 1]
    c011 = table[r, g + 1, b + 1]
    c111 = table[r + 1, g + 1, b + 1]

    output = np.empty_like(value, dtype=np.float32)
    cases: list[tuple[NDArray[np.bool_], NDArray[np.float32]]] = [
        ((fr >= fg) & (fg >= fb), c000 + fr * (c100 - c000) + fg * (c110 - c100) + fb * (c111 - c110)),
        ((fr >= fb) & (fb > fg), c000 + fr * (c100 - c000) + fb * (c101 - c100) + fg * (c111 - c101)),
        ((fb > fr) & (fr >= fg), c000 + fb * (c001 - c000) + fr * (c101 - c001) + fg * (c111 - c101)),
        ((fb >= fg) & (fg > fr), c000 + fb * (c001 - c000) + fg * (c011 - c001) + fr * (c111 - c011)),
        ((fg > fb) & (fb > fr), c000 + fg * (c010 - c000) + fb * (c011 - c010) + fr * (c111 - c011)),
        ((fg > fr) & (fr >= fb), c000 + fg * (c010 - c000) + fr * (c110 - c010) + fb * (c111 - c110)),
    ]
    assigned = np.zeros(value.shape[:-1], dtype=bool)
    for condition, result in cases:
        mask = np.squeeze(condition, axis=-1) & ~assigned
        output[mask] = result[mask]
        assigned |= mask
    if not np.all(assigned):  # defensive against NaNs in the input
        output[~assigned] = np.nan
    return output
