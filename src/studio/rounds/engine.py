"""The generic round: a stage module supplies candidates and their previews; this picks the five that differ, adds the
cost and the origin, saves the round. Same actions as the look round: start | other | more_like | mix.

A stage module defines:
    STAGE                                  "camera", "timeline", ...
    candidates(ctx, action, seed, around=None, exclude=frozenset()) -> [cand]
        cand = {id, title, note, patch, by}      (``around``: the proposal to stay close to, for more_like)
    previews(ctx, cands, emit) -> None     sets cand["thumbs"] (absolute paths) and cand["feat"] (1-D array) on each
    baseline(ctx) -> cand | None           the current state, previewed the same way (optional)
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from src.studio import rounds as R
from src.studio import taste_bridge
from src.studio.state import StudioError, now


def propose(ctx: dict, mod, action: str = "start", *, emit=None, of: str | None = None, n: int | None = None,
            mix: tuple[int, int] | None = None, seed: int | None = None, k: int = 5, plan_fn=None,
            axis: str | None = None) -> dict:
    st = ctx["st"]
    emit = emit or (lambda *a, **kw: None)
    seed = int(seed if seed is not None else time.time()) % 2**31
    seen = R.seen_patches(st, mod.STAGE)
    parent, around = None, None
    if action in ("more_like", "mix"):
        base = R.load_round(st, of)
        parent = {"round": of}
        if action == "more_like":
            around = base["proposals"][(n or 1) - 1]
            parent["proposal"] = n
        else:
            a, b = (base["proposals"][i - 1] for i in mix)
            around = {"id": f"{a['id']}x{b['id']}", "title": f"{a['title']} × {b['title']}", "note": "mix",
                      "patch": R.mix_patches(a["patch"], b["patch"]), "by": {"kind": "code", "how": "mix"}}
            parent["mix"] = list(mix)
    elif action not in ("start", "other"):
        raise StudioError(f"unknown action {action}")
    emit(0.02, "candidates")
    ctx["axis"] = axis
    cands = mod.candidates(ctx, action, seed, around=around, exclude=frozenset(seen))
    if action == "mix":
        cands = [around] + cands
    cands = [c for c in cands if R.patch_hash(c["patch"]) not in seen or action == "start"] or cands
    uniq = {}
    for c in cands:
        uniq.setdefault(R.patch_hash(c["patch"]), c)
    cands = list(uniq.values())
    if not cands:
        raise StudioError("no candidates for this stage in this scene")
    base_c = mod.baseline(ctx) if hasattr(mod, "baseline") else None
    emit(0.1, f"previewing {len(cands)} candidates")
    mod.previews(ctx, ([base_c] if base_c else []) + cands, emit)
    feats = np.stack([c["feat"] for c in cands]).astype(np.float32)
    anchor = base_c["feat"].astype(np.float32) if base_c else None
    for c in cands:
        c["features"] = taste_bridge.features_for(c)
    axis = axis if axis in taste_bridge.AXES else taste_bridge.STAGE_AXIS.get(mod.STAGE)
    pick, biased = taste_bridge.pick(cands, feats, anchor, k, seed, axis)
    rel = lambda t: Path(t).relative_to(st.root).as_posix()                     # noqa: E731
    proposals = []
    for i in pick:
        c = cands[i]
        cost = None
        if plan_fn:
            try:
                p = plan_fn(st.slug, c["patch"])
                cost = {"stages": p["stages"], "frames": p["frames"], "seconds": p["seconds"]}
            except Exception as e:                                               # noqa: BLE001
                cost = {"error": f"{type(e).__name__}: {e}"}
        proposals.append({"id": c["id"], "title": c["title"], "note": c.get("note", ""), "patch": c["patch"],
                          "thumbs": [rel(t) for t in c.get("thumbs", [])], "by": c["by"],
                          "preview_s": c.get("preview_s"), "cost": cost, "metrics": c.get("metrics"), "features": c["features"], **({"intent": c["intent"], "explanation": c["explanation"]} if c.get("intent") else {}),
                          "needs_render": bool(cost and "render" in cost.get("stages", []))})
    rnd = {"id": R.next_round_id(st), "stage": mod.STAGE, "action": action, "seed": seed, "parent": parent,
           "axis": axis, "taste": biased,
           "created": now(), "head": st.head(), "frames": getattr(mod, "frames", lambda c: [])(ctx),
           "baseline": [rel(t) for t in (base_c or {}).get("thumbs", [])], "proposals": proposals}
    R.save_round(st, rnd)
    emit(1.0, f"round {rnd['id']}")
    return rnd
