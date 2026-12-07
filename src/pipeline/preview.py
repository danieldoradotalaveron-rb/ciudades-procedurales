"""Cheap previews: a handful of frames at any stage, and the playblast.

The playblast is every frame of the loop in the clay viewport, at 270x480, with the timeline drawn on it (events,
the three silhouette keys, the playhead), the outline of each key silhouette around its moment and the Reels
interface zones. It decides camera, rhythm and the loop seam before light and volumes are paid for.
"""
from __future__ import annotations

import multiprocessing as mp
import os
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

from src.core.common import load_config
from src.core.scene import ROOT, paths

PB_W, PB_H = 270, 480


def _rel(p):
    """Repo-relative for printing when inside the repo, absolute otherwise."""
    p = Path(p).resolve()
    return p.relative_to(ROOT) if p.is_relative_to(ROOT) else p
KEY_WINDOW_S = 0.3


def frames(frame_list, stage="final", out="previews/frames", with_text=True):
    from src.infer.hooks import preview
    with preview("frame"):                      # before/after_preview: shares the GPU with the small model only
        return _frames(frame_list, stage, out, with_text)


def _frames(frame_list, stage, out, with_text):
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    import cv2
    from src.render_frame import FrameContext, tonemap_preview
    cfg = load_config()
    outdir = paths().resolve(out)
    outdir.mkdir(parents=True, exist_ok=True)
    ctx = FrameContext(cfg, stage=stage)
    o = cfg["output"]
    for f in frame_list or [0]:
        t0 = time.time()
        if stage == "viewport":
            img = ctx.render_viewport(f)
        elif stage == "final":
            img, _, _ = ctx.render_final(f, with_text=with_text)
        else:
            hdr, _, _ = ctx.render(f)
            img = cv2.resize(tonemap_preview(hdr), (o["width"], o["height"]), interpolation=cv2.INTER_AREA)
        dst = outdir / f"{stage}_f{f:04d}.png"
        cv2.imwrite(str(dst), np.ascontiguousarray(img[:, :, ::-1]))
        print(f"[frame] {_rel(dst)}  {time.time() - t0:.2f}s", flush=True)


def _pb_worker(job):
    slug, chunk, tmp = job
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    os.environ["SCENE"] = slug
    import cv2
    from src.render_frame import FrameContext
    from src.pipeline.masks import focus_materials
    cfg = load_config()
    mats = focus_materials(cfg)
    ctx = FrameContext(cfg, stage="viewport")
    for f in chunk:
        rgb, mat = ctx.render_viewport(f, with_material=True)
        img = cv2.resize(rgb, (PB_W, PB_H), interpolation=cv2.INTER_AREA)
        hit = np.zeros(mat.shape, np.float32)
        for m in mats:
            hit[np.abs(mat - m) < 0.5] = 1.0
        np.save(Path(tmp) / f"f{f:04d}.npy", img)
        np.save(Path(tmp) / f"m{f:04d}.npy", cv2.resize(hit, (PB_W, PB_H), interpolation=cv2.INTER_AREA) > 0.25)
    return len(chunk)


def _key_outlines(cfg, root):
    import cv2
    from src.scene.keys import load_key
    out = []
    for k in cfg.get("keys") or []:
        try:
            m = load_key(root / k["image"]).astype(np.uint8)
        except FileNotFoundError:
            continue
        m = cv2.resize(m, (PB_W, PB_H), interpolation=cv2.INTER_NEAREST)
        edge = cv2.morphologyEx(m, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0
        out.append((float(k["t_s"]), k["id"], edge))
    return out


def _ui_rects():
    import json
    spec = ROOT / "presets" / "deliver" / "instagram_reels_mask.json"
    if not spec.exists():
        return []
    d = json.loads(spec.read_text())
    return [(int(r["x"] * PB_W), int(r["y"] * PB_H), int((r["x"] + r["width"]) * PB_W), int((r["y"] + r["height"]) * PB_H))
            for r in d["rectangles"]]


def _annotate(img, f, n, fps, events, keys, rects):
    import cv2
    t = f / fps
    loop_s = n / fps
    im = img.copy()
    for x0, y0, x1, y1 in rects:                                  # interface zones: thin dim outline
        cv2.rectangle(im, (x0, y0), (x1 - 1, y1 - 1), (90, 90, 120), 1)
    for tk, kid, edge in keys:                                    # key silhouette around its moment
        if abs(t - tk) <= KEY_WINDOW_S:
            im[edge] = (255, 40, 40)
            cv2.putText(im, kid, (6, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 40, 40), 1, cv2.LINE_AA)
    bar_y = PB_H - 14                                             # timeline bar
    cv2.rectangle(im, (0, bar_y - 6), (PB_W, PB_H), (16, 16, 16), -1)
    X = lambda s: int(round(s / loop_s * (PB_W - 1)))
    for te, _ in events:
        cv2.line(im, (X(te), bar_y - 4), (X(te), bar_y + 4), (230, 200, 60), 1)
    for tk, _, _ in keys:
        cv2.line(im, (X(tk), bar_y - 6), (X(tk), bar_y + 6), (255, 40, 40), 2)
    cv2.line(im, (X(t), bar_y - 6), (X(t), PB_H), (255, 255, 255), 1)
    cv2.putText(im, f"{f:3d}  {t:5.2f}s", (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)
    return im


def playblast(out="previews/playblast.mp4", workers=2):
    from src.infer.hooks import preview
    with preview("playblast", 3000 * max(1, workers)):
        return _playblast(out, workers)


def _playblast(out, workers):
    from src.timeline import timeline
    p, cfg = paths(), load_config()
    n, fps = int(cfg["output"]["frames"]), int(cfg["output"]["fps"])
    events = [(e["t_s"], e["id"]) for e in timeline(cfg).entries if isinstance(e.get("t_s"), (int, float))]
    keys = _key_outlines(cfg, p.root)
    rects = _ui_rects()
    dst = p.resolve(out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        w = max(1, workers)
        jobs = [(p.slug, list(range(n))[i::w], tmp) for i in range(w)]
        if w == 1:
            _pb_worker(jobs[0])
        else:
            with mp.get_context("spawn").Pool(w) as pool:
                pool.map(_pb_worker, jobs)
        t1 = time.time()
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                               "-s", f"{PB_W}x{PB_H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-crf", "20",
                               "-pix_fmt", "yuv420p", str(dst)], stdin=subprocess.PIPE)
        import cv2
        clean = dst.with_name(dst.stem + "_frames")     # the clay frames without overlay (evaluation reads these)
        clean.mkdir(exist_ok=True)
        for f in range(n):
            img = np.load(Path(tmp) / f"f{f:04d}.npy")
            cv2.imwrite(str(clean / f"f{f:04d}.png"), np.ascontiguousarray(img[:, :, ::-1]))
            cv2.imwrite(str(clean / f"focus_f{f:04d}.png"), np.load(Path(tmp) / f"m{f:04d}.npy").astype(np.uint8) * 255)
            ff.stdin.write(_annotate(img, f, n, fps, events, keys, rects).tobytes())
        ff.stdin.close()
        if ff.wait() != 0:
            raise RuntimeError("ffmpeg failed")
    print(f"[playblast] {n} frames: render {t1 - t0:.1f}s, encode {time.time() - t1:.1f}s -> {_rel(dst)}")
    return dst
