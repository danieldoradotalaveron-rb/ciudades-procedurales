"""Clay previews shared by the rounds whose proposals change the scene geometry (planes, intent): every candidate becomes
a throwaway scene and one worker process (src/studio/preview_worker.py) draws them all."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from src.studio import rounds as R
from src.studio import scenes as S
from src.studio.state import StudioError


def _run_worker(argv, env):
    return subprocess.run(argv, cwd=Path(__file__).resolve().parents[3], env=env, capture_output=True, text=True)


def clay_previews(ctx, cands, emit, prefix="pl"):
    """Clay frames of every candidate in ONE worker process (src/studio/preview_worker.py), from throwaway scenes."""
    import cv2
    st = ctx["st"]
    raw = json.loads((st.root / "scene.json").read_text())
    from src.agent.patch import merge_patch
    run = ctx.get("frame_runner", _run_worker)
    fr = ctx["info"].get("clay_frames") or clay_frames(ctx)
    out = st.dir / "thumbcache"
    out.mkdir(parents=True, exist_ok=True)
    jobs, made = [], []
    for c in cands:
        h = R.patch_hash(c["patch"])
        c["_paths"] = [out / f"{prefix}_{h}_f{f:04d}.jpg" for f in fr]
        if not all(p.exists() for p in c["_paths"]):
            name = S.preview_scene(ctx["scenes_root"], st.slug, merge_patch(raw, c["patch"]) if c["patch"] else raw, h[:8])
            made.append(name)
            jobs.append({"scene": name, "frames": fr, "outs": [str(p) for p in c["_paths"]]})
    t0 = time.time()
    try:
        if jobs:
            spec = out / "preview_jobs.json"
            spec.write_text(json.dumps(jobs))
            emit(0.15, f"drawing {len(jobs)} candidates in one engine process")
            r = run([sys.executable, "-m", "src.studio.preview_worker", str(spec)], dict(os.environ))
            if r.returncode != 0:
                raise StudioError(f"preview worker failed: {(r.stdout + r.stderr)[-400:]}")
    finally:
        for name in made:
            S.drop_scene(ctx["scenes_root"], name)
    for c in cands:
        if not all(p.exists() for p in c["_paths"]):                        # that one scene could not be drawn
            c["_skip"] = True
            continue
        c["thumbs"] = [str(p) for p in c["_paths"]]
        c["feat"] = R.image_features(np.ascontiguousarray(cv2.imread(c["thumbs"][0])[:, :, ::-1]))
        c["preview_s"] = round((time.time() - t0) / max(1, len(jobs)), 1)
    cands[:] = [c for c in cands if not c.pop("_skip", False)]
    emit(0.95, "previews done")


def clay_frames(ctx):
    info = ctx["info"]
    ks = [k["frame"] for k in info.get("keys", []) if k.get("frame") is not None]
    n = int((info.get("output") or {}).get("frames", 450))
    return (ks or [n // 4, n // 2])[:2]
