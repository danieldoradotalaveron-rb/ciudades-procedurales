"""Stage 5, planes: five combinations of plane recipes (presets/planes, src/planes_lib), one frame each in clay
(``cli frame --stage blocking``). The GPU draws them, so a round is a GPU job; every candidate is drawn from a
throwaway preview scene so the real scene.json is untouched.

Only what the engine consumes today is in the patch: detail groups and layer blocks. People and events of a recipe wait
for A11/A14 (presets/planes/README.md) and are not offered here.
"""
from __future__ import annotations

import copy
import json

import numpy as np

from src.studio import rounds as R

STAGE = "planes"
PLANE_ORDER = ("xfg", "fg", "mid", "bg", "far")


def _scene(ctx):
    return json.loads((ctx["st"].root / "scene.json").read_text())


def frames(ctx):
    info = ctx["info"]
    ks = [k["frame"] for k in info.get("keys", []) if k.get("frame") is not None]
    n = int((info.get("output") or {}).get("frames", 450))
    return (ks or [n // 4, n // 2])[:2]


def _combo(raw, rng, density, how):
    from src import planes_lib
    rows = planes_lib.list_recipes()
    by_plane: dict[str, list] = {}
    for r in rows:
        by_plane.setdefault(r["plane"], []).append(r["name"])
    planes = [p for p in PLANE_ORDER if p in by_plane]
    chosen_planes = sorted(rng.choice(planes, size=int(rng.integers(2, min(4, len(planes)) + 1)), replace=False).tolist(),
                           key=PLANE_ORDER.index)
    scene = copy.deepcopy(raw)
    names = []
    for pl in chosen_planes:
        name = str(rng.choice(by_plane[pl]))
        exp = planes_lib.expand_recipe(name, int(rng.integers(0, 2**31 - 1)), density=density,
                                       duration_s=float(raw["output"]["frames"]) / float(raw["output"]["fps"]))
        scene = planes_lib.merge_into_scene(scene, exp)
        names.append(name)
    return R.diff_patch(raw, scene), names


def candidates(ctx, action, seed, around=None, exclude=frozenset()):
    raw = _scene(ctx)
    rng = np.random.default_rng(seed)
    out = []
    for i in range(10):
        density = float(rng.choice([0.5, 0.75, 1.0]))
        try:
            patch, names = _combo(raw, rng, density, action)
        except Exception:                                                  # noqa: BLE001 - a recipe the scene cannot take
            continue
        if not patch:
            continue
        out.append({"id": "pl-" + R.patch_hash(patch)[:6], "title": " · ".join(n.replace("_", " ") for n in names),
                    "note": f"densidad {density:g}: " + ", ".join(names), "patch": patch,
                    "features": [f"plane:{n}" for n in names],
                    "by": {"kind": "code", "how": f"planes_lib seed {seed}.{i}"}})
    return out


def baseline(ctx):
    return {"id": "current", "title": "Actual", "patch": {}, "by": {"kind": "code", "how": "current planes"}}


def previews(ctx, cands, emit):
    from src.studio.rounds import clay
    clay.clay_previews(ctx, cands, emit, "pl")
