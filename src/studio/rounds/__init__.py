"""Rounds of five proposals. A proposal is a merge patch + seed + how it was made + what it costs + a thumbnail.

    scenes/<slug>/studio/proposals/<round>/round.json            {id, stage, action, parent, seed, proposals: [...]}
    scenes/<slug>/studio/proposals/<round>/<n>/thumb_<i>.jpg     what the proposal looks like (cheapest step that tells them apart)

Each stage module (look.py, ...) exposes ``propose(ctx, action, **kw) -> Round``; the selection of five that really
differ (farthest-point over thumbnail features) and the numeric helpers on patches live here.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from src.studio.state import SceneState, StudioError, now


def patch_hash(patch: dict) -> str:
    return hashlib.sha1(json.dumps(patch, sort_keys=True).encode()).hexdigest()[:10]


# ----------------------------------------------------------------------------- rounds on disk
def rounds_dir(st: SceneState) -> Path:
    return st.dir / "proposals"


def list_rounds(st: SceneState) -> list[dict]:
    out = []
    for f in sorted(rounds_dir(st).glob("r*/round.json")):
        out.append(json.loads(f.read_text()))
    return out


def load_round(st: SceneState, rid: str) -> dict:
    f = rounds_dir(st) / rid / "round.json"
    if not f.exists():
        raise StudioError(f"unknown round {rid}")
    return json.loads(f.read_text())


def save_round(st: SceneState, rnd: dict) -> dict:
    d = rounds_dir(st) / rnd["id"]
    d.mkdir(parents=True, exist_ok=True)
    st._ensure_dir()
    (d / "round.json").write_text(json.dumps(rnd, indent=1, ensure_ascii=False) + "\n")
    for i, p in enumerate(rnd["proposals"], 1):
        pd = d / str(i)
        pd.mkdir(exist_ok=True)
        (pd / "proposal.json").write_text(json.dumps(p, indent=1, ensure_ascii=False) + "\n")
    return rnd


def next_round_id(st: SceneState) -> str:
    return f"r{len(list_rounds(st)) + 1:04d}"


def seen_patches(st: SceneState, stage: str) -> set[str]:
    return {patch_hash(p["patch"]) for r in list_rounds(st) if r["stage"] == stage for p in r["proposals"]}


# ----------------------------------------------------------------------------- numeric patches
def is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def blend(a: Any, b: Any, t: float) -> Any:
    """Leaf-wise interpolation of two patches: numbers and number lists lerp (ints stay ints), the rest comes from a."""
    if isinstance(a, dict) and isinstance(b, dict):
        return {k: blend(a[k], b[k], t) if k in b else a[k] for k in a} | {k: b[k] for k in b if k not in a}
    if is_num(a) and is_num(b):
        v = a + (b - a) * t
        return round(v) if isinstance(a, int) and isinstance(b, int) else round(v, 4)
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(is_num(x) for x in a + b):
        return [blend(x, y, t) for x, y in zip(a, b)]
    return a


def jitter(patch: Any, rng: np.random.Generator, amount: float, _key: str = "") -> Any:
    """Bounded random walk on the numeric leaves (relative ``amount``); ints and booleans are left alone."""
    if isinstance(patch, dict):
        return {k: jitter(v, rng, amount, k) for k, v in patch.items()}
    if isinstance(patch, list) and patch and all(is_num(x) for x in patch) and not all(isinstance(x, int) for x in patch):
        return [float(np.clip(x * (1 + rng.uniform(-amount, amount)) + rng.uniform(-amount, amount) * 0.1,
                              0.0, 1.0 if max(patch) <= 1.0 else max(patch) * 2)) for x in patch]
    if isinstance(patch, float):
        d = abs(patch) * rng.uniform(-amount, amount) + rng.uniform(-amount, amount) * 0.02
        v = patch + d
        return round(max(0.0, v) if patch >= 0 else min(0.0, v), 4)
    return patch


def leaves(patch: Any, prefix: str = "") -> dict[str, float]:
    out = {}
    if isinstance(patch, dict):
        for k, v in patch.items():
            out.update(leaves(v, f"{prefix}.{k}" if prefix else k))
    elif is_num(patch):
        out[prefix] = float(patch)
    elif isinstance(patch, list) and all(is_num(x) for x in patch):
        for i, x in enumerate(patch):
            out[f"{prefix}[{i}]"] = float(x)
    return out


def patch_distance(a: dict, b: dict) -> float:
    """Mean relative difference over the numeric leaves both patches carry (0 = same, ~1 = very far)."""
    la, lb = leaves(a), leaves(b)
    keys = la.keys() & lb.keys()
    if not keys:
        return 1.0
    return float(np.mean([abs(la[k] - lb[k]) / (abs(la[k]) + abs(lb[k]) + 1e-6) for k in keys]))


# ----------------------------------------------------------------------------- diversity
def farthest_point(features: np.ndarray, k: int, anchor: np.ndarray | None = None) -> list[int]:
    """Indices of ``k`` rows that are as spread out as possible; the first is the one farthest from ``anchor``
    (the current state) so that none of the five is just 'what you already have'."""
    n = len(features)
    k = min(k, n)
    if anchor is not None:
        first = int(np.argmax(np.linalg.norm(features - anchor, axis=1)))
    else:
        first = int(np.argmax(np.linalg.norm(features - features.mean(0), axis=1)))
    chosen = [first]
    dist = np.linalg.norm(features - features[first], axis=1)
    while len(chosen) < k:
        if anchor is not None:
            dist_eff = np.minimum(dist, np.linalg.norm(features - anchor, axis=1))
        else:
            dist_eff = dist
        dist_eff[chosen] = -1
        nxt = int(np.argmax(dist_eff))
        chosen.append(nxt)
        dist = np.minimum(dist, np.linalg.norm(features - features[nxt], axis=1))
    return chosen


def image_features(img: np.ndarray, grid=(8, 14)) -> np.ndarray:
    """A thumbnail as a small colour grid in a roughly perceptual space (mean over cells), flattened."""
    import cv2
    small = cv2.resize(img, grid, interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).astype(np.float32)
    return lab.reshape(-1)


# ----------------------------------------------------------------------------- merging patches (mix)
class Incompatible(StudioError):
    def __init__(self, conflicts: list[str]):
        super().__init__("the two proposals set the same values differently: " + ", ".join(conflicts[:6]))
        self.conflicts = conflicts


def mix_patches(a: dict, b: dict) -> dict:
    """The union of two merge patches; raises Incompatible when both set the same leaf to different values."""
    conflicts: list[str] = []

    def walk(x, y, path):
        out = dict(x)
        for k, v in y.items():
            p = f"{path}.{k}" if path else k
            if k in out and isinstance(out[k], dict) and isinstance(v, dict):
                out[k] = walk(out[k], v, p)
            elif k in out and out[k] != v:
                conflicts.append(p)
            else:
                out[k] = v
        return out
    merged = walk(a, b, "")
    if conflicts:
        raise Incompatible(conflicts)
    return merged


def diff_patch(before: Any, after: Any) -> Any:
    """The merge patch that turns ``before`` into ``after`` (arrays and scalars are replaced whole)."""
    if isinstance(before, dict) and isinstance(after, dict):
        out = {}
        for k in after:
            if k not in before:
                out[k] = after[k]
            elif before[k] != after[k]:
                out[k] = diff_patch(before[k], after[k])
        for k in before:
            if k not in after:
                out[k] = None
        return out
    return after
