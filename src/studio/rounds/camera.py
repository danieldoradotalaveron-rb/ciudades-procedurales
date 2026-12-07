"""Stage 4, camera: five framings that fit the three key silhouettes, each shown as the hero's silhouette over the keys.

The solutions come from B's ``camera_fit`` (several seeds; the ranked starts of each run), previews are drawn on the CPU
from the same projection the fit scores (no GPU, no render): per key, the key in red, the landmark's silhouette in green,
and the IoU. It is a proxy of the clay frame, and it says so; the real clay of the chosen one is a ``frame`` job.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.studio import rounds as R

STAGE = "camera"
BUDGET = 150
SEEDS = 2


def _problem(ctx):
    from src.agent import camera_fit as C
    from src.agent.layout import load_scene
    st = ctx["st"]
    raw = json.loads((st.root / "scene.json").read_text())
    cfg = load_scene(raw)
    keys = C.load_keys(cfg, st.root)
    feats = json.loads((st.root / "data" / "features_local.json").read_text()) if (st.root / "data" / "features_local.json").exists() else None
    hero, notes = C.build_hero(cfg)
    if hero is None or not keys:
        from src.studio.state import StudioError
        raise StudioError("camera rounds need three keys and a hero landmark in the scene")
    context, _ = C.build_context(cfg, feats, hero)
    return {"cfg": cfg, "keys": keys, "hero": hero, "context": context, "pb": C.Problem(cfg, keys, hero, context), "C": C}


def _get(ctx):
    if "_cam" not in ctx:
        ctx["_cam"] = _problem(ctx)
    return ctx["_cam"]


def _note(patch: dict) -> str:
    parts = []
    for blk, v in patch.items():
        if isinstance(v, dict):
            parts += [f"{blk}.{k}={x if not isinstance(x, dict) else '…'}" for k, x in v.items()]
        else:
            parts.append(f"{blk}={v}")
    return ", ".join(parts)[:140] or "sin cambios"


def _jit(patch, rng, amount, key=""):
    """Bounded jitter of a camera patch: ints stay ints (distance, height), bearings move by degrees."""
    if isinstance(patch, dict):
        return {k: _jit(v, rng, amount, k) for k, v in patch.items()}
    if isinstance(patch, bool) or not isinstance(patch, (int, float)):
        return patch
    if "bearing" in key or "yaw" in key:
        return round((patch + rng.uniform(-1, 1) * amount * 200) % 360.0, 1)
    v = patch * (1 + rng.uniform(-amount, amount))
    if isinstance(patch, int):
        n = max(1, round(v))
        return n if n != patch else patch + int(rng.choice([-1, 1]))     # a small int must still move
    return round(v, 2)


def candidates(ctx, action, seed, around=None, exclude=frozenset()):
    cam = _get(ctx)
    C, pb = cam["C"], cam["pb"]
    out, got = [], set()

    def add(patch, how):
        h = R.patch_hash(patch)
        if h in got or h in exclude or not patch:
            return
        got.add(h)
        ev = pb.evaluate(C.x_of(pb, patch))
        out.append({"id": f"cam-{h[:6]}", "title": f"Cámara · IoU {float(np.mean(ev['iou'])):.2f}", "note": _note(patch),
                    "patch": patch, "by": {"kind": "code", "how": how}, "metrics": {"iou": [round(float(i), 3) for i in ev["iou"]]}})

    if action == "more_like":
        rng = np.random.default_rng(seed)
        for i in range(14):
            add(_jit(around["patch"], rng, float(rng.uniform(0.01, 0.05))), f"jitter seed {seed}.{i}")
        return out
    base = around["patch"] if action == "mix" else None
    for s in range(SEEDS):
        patch, report = C.fit_camera(cam["cfg"], cam["keys"], hero=cam["hero"], budget=BUDGET, seed=seed + s,
                                     context=cam["context"], min_gain=0.0)
        add(patch, f"camera-fit seed {seed + s}")
        for c in report.get("_candidates", []):
            add(c, f"camera-fit start, seed {seed + s}")
    return out


def baseline(ctx):
    return {"id": "current", "title": "Actual", "patch": {}, "by": {"kind": "code", "how": "current camera"}}


def _overlay(pb, hero, cfg_after, C) -> np.ndarray:
    import cv2
    w, h = pb.size
    tiles = []
    for k in pb.keys:
        sil = C.silhouette(cfg_after, hero, k["t"], pb.size)
        img = np.zeros((h, w, 3), np.uint8)
        img[k["mask"]] = (200, 60, 60)
        img[sil] = (60, 200, 90)
        both = k["mask"] & sil
        img[both] = (230, 220, 90)
        iou = both.sum() / max(1, (k["mask"] | sil).sum())
        cv2.putText(img, f"{k['id']} {iou:.2f}", (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(img)
    return np.hstack(tiles)


def previews(ctx, cands, emit):
    import cv2
    cam = _get(ctx)
    C, pb, hero = cam["C"], cam["pb"], cam["hero"]
    st = ctx["st"]
    out = st.dir / "thumbcache"
    out.mkdir(parents=True, exist_ok=True)
    import time
    for i, c in enumerate(cands):
        t0 = time.time()
        x = C.x_of(pb, c["patch"])
        cfg_after = pb.config(x)
        img = _overlay(pb, hero, cfg_after, C)
        path = out / f"cam_{R.patch_hash(c['patch'])}.jpg"
        cv2.imwrite(str(path), img[:, :, ::-1])
        c["thumbs"] = [str(path)]
        c["feat"] = R.image_features(np.ascontiguousarray(img))
        c["preview_s"] = round(time.time() - t0, 2)
        emit(0.1 + 0.8 * (i + 1) / len(cands), f"{i + 1}/{len(cands)} framings")
