"""Batch renderer with multi-process GPU workers.

  python -m src.render_all                       # all frames -> scenes/<slug>/renders/frames/
  python -m src.render_all --frames 0,45,120     # selected frames
  python -m src.render_all --workers 4
"""
from __future__ import annotations

import argparse
import multiprocessing as mp
import os
import time
from pathlib import Path

import cv2
import numpy as np

from src.core.common import load_config
from src.core.scene import add_scene_arg, paths, use_scene_arg


def _worker(args):
    frames, outdir, with_text = args[:3]
    stage = args[3] if len(args) > 3 else "final"
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    from src.render_frame import FrameContext
    cfg = load_config()
    ctx = FrameContext(cfg, stage=stage)
    for f in frames:
        t0 = time.time()
        if stage == "viewport":
            img = ctx.render_viewport(f)
        else:
            img, cls, info = ctx.render_final(f, with_text=with_text)
        cv2.imwrite(str(Path(outdir) / f"f{f:04d}.png"), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        print(f"[render] frame {f:4d} done in {time.time()-t0:.2f}s", flush=True)
    return len(frames)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", default=None, help="comma separated frame list (default: all)")
    ap.add_argument("--start", type=int, default=None, help="first frame index (with --count)")
    ap.add_argument("--count", type=int, default=None, help="number of frames from --start")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="renders/frames")
    ap.add_argument("--stage", default="final", choices=("final", "viewport"))
    ap.add_argument("--no-text", action="store_true")
    add_scene_arg(ap)
    args = ap.parse_args()
    use_scene_arg(args)                                   # workers inherit $SCENE
    cfg = load_config()
    n = cfg["output"]["frames"]
    if args.frames is not None:
        frames = [int(x) for x in args.frames.split(",")]
    elif args.start is not None:
        count = n - args.start if args.count is None else args.count
        frames = list(range(args.start, args.start + count))
    else:
        frames = list(range(n))
    outdir = paths().resolve(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    w = max(1, min(args.workers, len(frames)))
    chunks = [frames[i::w] for i in range(w)]
    t0 = time.time()
    jobs = [(c, str(outdir), not args.no_text, args.stage) for c in chunks]
    if w == 1:
        _worker(jobs[0])
    else:
        ctx = mp.get_context("spawn")
        with ctx.Pool(w) as pool:
            pool.map(_worker, jobs)
    print(f"[render] {len(frames)} frames in {time.time()-t0:.1f}s -> {outdir}")


if __name__ == "__main__":
    main()
