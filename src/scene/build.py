"""Assemble the static scene (city, ground, tower) with on-disk caching."""
from __future__ import annotations

import hashlib
import json
import math

import numpy as np

from src.architecture.city import build_city, build_ground, load_features, STRIDE
from src.architecture.landmarks import build_landmarks
from src.core.common import to_local, camera_state
from src.core.scene import context


def _builder_code():
    """Hash of the code that builds the static geometry: a cache built by older code is never reused."""
    from src.pipeline.graph import _code_hash
    return _code_hash(("src/architecture", "src/procgen", "src/geo", "src/scene/build.py", "src/core"))


def _heights_file():
    p = context().paths.data / "heights.json"
    return hashlib.md5(p.read_bytes()).hexdigest()[:8] if p.exists() else None


def static_geometry(cfg: dict, force=False) -> dict:
    key = hashlib.md5(json.dumps({k: cfg.get(k) for k in ("seed", "camera", "geo", "fires", "place", "landmarks", "city_style", "region")} | {"heights": _heights_file(), "code": _builder_code()} | {"terrain": 2}, sort_keys=True).encode()).hexdigest()[:10]
    path = context().paths.cache / f"static_{key}.npz"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not force:
        d = np.load(path)
        return {k: d[k] for k in d.files}
    feats = load_features()
    cam = camera_state(cfg, 0.0)
    cam_xy = cam["pos"][:2]
    fire_sources = cfg["fires"]["large"]
    print("[scene] building city ...")
    city = build_city(cfg, feats, cam_xy, cam["yaw"], fire_sources)
    print("[scene] building ground / roads / water ...")
    ground = build_ground(cfg, feats, cam_xy, cam["yaw"])
    print("[scene] building landmarks ...")
    out = {**city, **ground, **build_landmarks(cfg, feats)}
    for k, v in out.items():
        print(f"[scene]   {k:10s} {len(v):>9d} verts")
    np.savez_compressed(path, **out)
    return out
