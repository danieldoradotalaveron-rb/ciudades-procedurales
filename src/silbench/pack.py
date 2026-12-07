"""Loader for the imported silhouette pack (data/silhouettes/pack_v1, immutable user data).

`load_pack(split)` returns the sequences (three keyframes each) with the metadata of the manifest and of cities.json.
`validate_pack` runs every image through the key contract (`src/scene/keys.py`, `src/keys_prep`).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from src.silgen.families import on_theme

PACK_DIR = Path(__file__).resolve().parents[2] / "data" / "silhouettes" / "pack_v1"
SPLITS = ("train", "val", "test")
N_KEYS = 3
ASPECT = 540 / 960


@dataclass(frozen=True)
class Key:
    path: Path
    meta: dict

    @property
    def keyframe(self) -> int:
        return self.meta["keyframe"]

    @property
    def beat(self) -> str:
        return self.meta["beat"]

    def mask(self) -> np.ndarray:
        """bool (H, W), True = silhouette (black)."""
        from src.scene.keys import load_key
        return load_key(self.path)


@dataclass(frozen=True)
class Sequence:
    scene_id: str
    split: str
    family: str
    hero: str
    event: str
    seed: int
    city: dict
    keys: tuple[Key, Key, Key]

    @property
    def on_theme(self) -> bool:
        return on_theme(self.family)

    @property
    def paths(self) -> list[Path]:
        return [k.path for k in self.keys]


def _read(pack_dir: Path) -> tuple[list[dict], dict[str, dict]]:
    with open(pack_dir / "manifest.jsonl", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    cities = {c["scene_id"]: c for c in json.loads((pack_dir / "cities.json").read_text(encoding="utf-8"))}
    return rows, cities


def load_pack(split: str | None = None, pack_dir: Path | str = PACK_DIR) -> list[Sequence]:
    """Sequences of the pack ordered by scene id; `split` in train/val/test, or None for all."""
    if split is not None and split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}, got {split!r}")
    pack_dir = Path(pack_dir)
    rows, cities = _read(pack_dir)
    by_scene: dict[str, list[dict]] = {}
    for r in rows:
        by_scene.setdefault(r["scene_id"], []).append(r)
    out = []
    for sid in sorted(by_scene):
        frames = sorted(by_scene[sid], key=lambda r: r["keyframe"])
        first = frames[0]
        if split is not None and first["split"] != split:
            continue
        if [r["keyframe"] for r in frames] != [1, 2, 3]:
            raise ValueError(f"{sid}: expected keyframes 1..3, got {[r['keyframe'] for r in frames]}")
        keys = tuple(Key(pack_dir / r["file"], r) for r in frames)
        out.append(Sequence(sid, first["split"], first["family"], first["hero"], first["event"], first["seed"],
                            cities[sid], keys))
    return out


def validate_pack(pack_dir: Path | str = PACK_DIR) -> list[str]:
    """Contract errors of every image (empty list = valid), plus strict binarity and manifest consistency."""
    import cv2
    from src.scene.keys import check_key_image
    errors = []
    for seq in load_pack(None, pack_dir):
        for k in seq.keys:
            errors += check_key_image(k.path, ASPECT)
            vals = np.unique(cv2.imread(str(k.path), cv2.IMREAD_UNCHANGED))
            if not set(vals.tolist()) <= {0, 255}:
                errors.append(f"{k.path.name}: not strictly binary ({vals.tolist()[:6]})")
            frac = float(k.mask().mean())
            if abs(frac - k.meta["black_pixel_fraction"]) > 1e-3:
                errors.append(f"{k.path.name}: black fraction {frac:.4f} != manifest {k.meta['black_pixel_fraction']}")
    return errors
