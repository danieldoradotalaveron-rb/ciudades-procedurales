"""Details instancer: thousands of small meshes (rubble, wrecks, furniture, personal objects ...) scattered over the
visible ground, from `scene.json::details` (or a plane recipe expanded into it).

    "details": {"groups": [
      {"generator": "rubble_pile", "preset": "brick_heap", "params": {...}, "count": 300, "depth_m": [3, 60],
       "on": "any", "scale": [0.7, 1.4], "yaw": "random", "material": "concrete_broken", "spacing_m": 3}
    ]}

`generator` names src/details/<generator>.py, which exposes `generate(params: dict, seed: int) -> Mesh | list[Mesh]`
(variants; the src/procgen Mesh contract: metres, Z up, origin at the base). A preset lives in
presets/details/<generator>/<preset>.json and `params` override it. Materials are the engine's generic detail
materials (DETAIL_MATERIALS, ids 90-97) or the mesh's own `material` name when it is one of them. Instances smaller
than half an art pixel are culled (figure_px), so far groups cost nothing.
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path

import numpy as np

PRESETS = Path(__file__).resolve().parents[2] / "presets" / "details"
DETAIL_MATERIALS = {"concrete_broken": 90, "metal_burnt": 91, "cloth": 92, "glass": 93, "wood": 94, "ash": 95,
                    "metal_painted": 96, "plastic": 97}


def _generator(name):
    if name.startswith("kit:"):                         # a recursive kit of src/kits (GRAMÁTICA)
        from src.kits.adapter import instancer_generate
        return lambda params, seed: instancer_generate(name, params, seed)
    if name == "primitive_blocks":
        return _primitive_blocks
    try:
        return importlib.import_module(f"src.details.{name}").generate
    except ModuleNotFoundError as e:
        raise ValueError(f"details: no generator src/details/{name}.py") from e


def _primitive_blocks(params, seed):
    """Engine fallback / test generator: a few chunky blocks (rubble stand-in)."""
    from src.procgen.mesh import make_mesh
    r = np.random.default_rng(seed)
    out = []
    for _ in range(int(params.get("variants", 3))):
        P, F = [], []
        for k in range(int(params.get("blocks", 4))):
            w, d, h = r.uniform(0.3, 1.2, 3) * params.get("size_m", 1.0)
            ox, oy = r.uniform(-0.8, 0.8, 2)
            base = len(P)
            P += [(ox + sx * w / 2, oy + sy * d / 2, sz * h) for sz in (0, 1) for sy in (-1, 1) for sx in (-1, 1)]
            F += [(base + a, base + b, base + c) for a, b, c in
                  ((0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4), (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6),
                   (1, 3, 5), (3, 7, 5))]
        out.append(make_mesh(np.asarray(P, np.float32), np.asarray(F, np.int32), material="concrete_broken"))
    return out


def build_details(cfg: dict, feats: dict) -> np.ndarray:
    from src.architecture.city import STRIDE
    from src.architecture.landmarks import mesh_to_verts
    from src.core.common import camera_state, rng
    from src.core.placement import figure_px, scatter
    groups = cfg.get("details", {}).get("groups", [])
    cam = camera_state(cfg, 0.0)["pos"]
    parts = []
    for gi, g in enumerate(groups):
        params = {}
        if g.get("preset") and g["generator"].startswith("kit:"):
            from src.kits.adapter import instancer_preset
            params = {k: v for k, v in instancer_preset(g["generator"], g["preset"]).items() if not k.startswith("_")}
        elif g.get("preset"):
            p = PRESETS / g["generator"] / f"{g['preset']}.json"
            if not p.exists():
                raise ValueError(f"details: preset {g['generator']}/{g['preset']} not found")
            params = {k: v for k, v in json.loads(p.read_text()).items() if not k.startswith("_")}
        params.update(g.get("params", {}))
        meshes = _generator(g["generator"])(params, int(g.get("seed", 100 + gi)))
        meshes = meshes if isinstance(meshes, (list, tuple)) else [meshes]
        pts = scatter(cfg, g, feats, seed=gi)
        if len(pts) and g.get("plane"):
            near = float(np.hypot(pts[:, 0] - cam[0], pts[:, 1] - cam[1]).min())
            if near > float(g["depth_m"][1]) * 0.9:
                print(f"[details] plane {g['plane']!r}: the camera sees ground only from ~{near:.0f} m")
        if not len(pts):
            print(f"[details] group {gi} ({g['generator']}): no visible ground in depth_m {g.get('depth_m')} on "
                  f"{g.get('on', 'any')!r}; nothing placed")
        r = rng(int(cfg["seed"]), 7101, gi)
        lo, hi = g.get("scale", (1.0, 1.0))
        for k, (x, y, z, yaw) in enumerate(pts):
            m = meshes[int(r.integers(0, len(meshes)))]
            s = float(lo + (hi - lo) * r.random())
            height = float(np.asarray(m.positions)[:, 2].max()) * s
            if figure_px(cfg, max(np.hypot(x - cam[0], y - cam[1]), 1.0), max(height, 0.05)) < 0.5:
                continue
            mat_name = g.get("material") or getattr(m, "material", "concrete_broken")
            mat = DETAIL_MATERIALS.get(mat_name, DETAIL_MATERIALS["concrete_broken"])
            parts.append(mesh_to_verts(m, x, y, z, float(np.degrees(yaw)), mat, float(r.random()), scale=s))
    return np.concatenate(parts).astype(np.float32) if parts else np.zeros((0, STRIDE), np.float32)
