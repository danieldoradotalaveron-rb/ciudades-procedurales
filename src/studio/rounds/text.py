"""Stage 8, text: five placements and sizes of the statement inside the safe zone, drawn over real frames (post over the
AOV cache, CPU). The phrase itself is written by the user or, with a local model, by the free-text action.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.studio import rounds as R
from src.studio.rounds import look

STAGE = "text"


def _scene(ctx):
    return json.loads((ctx["st"].root / "scene.json").read_text())


def frames(ctx):
    raw = _scene(ctx)
    aov = look.aov_dir_for(ctx["scenes_root"], ctx["st"].slug)
    if aov is None:
        return []
    o, t = raw["output"], raw["text"]
    fps = o["fps"]
    marks = [t.get(f"line{i}", {}).get("in_s") for i in (2, 3)]
    want = [round((m + 1.2) * fps) for m in marks if isinstance(m, (int, float))] or [o["frames"] // 2]
    have = sorted(int(p.stem[1:]) for p in aov.glob("f*.npz"))
    return sorted({min(have, key=lambda h: abs(h - w)) for w in want} if have else [])[:2]


def candidates(ctx, action, seed, around=None, exclude=frozenset()):
    raw = _scene(ctx)
    t = raw["text"]
    lo, hi = t.get("safe_top", 250), t.get("safe_bottom", 1600) - 340
    rng = np.random.default_rng(seed)
    cur = t.get("block_top", lo)
    out = []
    lines = [k for k in t if k.startswith("line") and isinstance(t[k], dict) and "size" in t[k]]
    for i in range(14):
        if around is not None and action in ("more_like", "mix"):
            base = around["patch"]["text"]
            top = int(np.clip(base.get("block_top", cur) + rng.integers(-60, 61), lo, hi))
            scale = float(np.clip(base.get("_scale", 1.0) * rng.uniform(0.94, 1.06), 0.8, 1.3))
        else:
            top = int(rng.integers(lo, max(lo + 1, hi)))
            scale = float(rng.choice([0.9, 1.0, 1.1, 1.2]))
        patch = {"text": {"block_top": top, **{k: {"size": max(28, round(t[k]["size"] * scale))} for k in lines}}}
        out.append({"id": f"text-{top}-{scale:.2f}", "title": f"Bloque a {top}px · tamaño ×{scale:.2f}",
                    "note": f"block_top {top} (zona segura {lo}–{hi}), tamaños ×{scale:.2f}", "patch": patch,
                    "preview_patch": {"text": {**patch["text"], "bake": True}},
                    "by": {"kind": "code", "how": f"placement seed {seed}"}})
    return out


def baseline(ctx):
    return {"id": "current", "title": "Actual", "patch": {}, "preview_patch": {"text": {"bake": True}},
            "by": {"kind": "code", "how": "current text"}}


def previews(ctx, cands, emit):
    import cv2
    st = ctx["st"]
    aov = look.aov_dir_for(ctx["scenes_root"], st.slug)
    fr = frames(ctx)
    if aov is None or not fr:
        from src.studio.state import StudioError
        raise StudioError("text previews are drawn over the AOV cache; render a few frames first")
    look.render_thumbs(st, st.slug, aov, fr, cands, emit=emit, task_fn=ctx.get("task_fn", look._thumb_task),
                       pool_factory=ctx.get("pool_factory"))
    for c in cands:
        img = cv2.imread(c["thumbs"][0])[:, :, ::-1]
        c["feat"] = R.image_features(np.ascontiguousarray(img))
