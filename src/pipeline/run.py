"""Stage runners + the production manifest (scenes/<slug>/manifest.json).

Each runner computes its stage key (src/pipeline/graph.py), skips what is already cached under that key, records the
result in the manifest and returns the output path. Frames are tasks: a crashed or interrupted render resumes where
it stopped (AOVs are written atomically), and each frame is logged.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from src.core.common import load_config
from src.core.scene import ROOT, paths, set_scene
from src.pipeline.graph import stage_dirs, stage_keys


# ----------------------------------------------------------------------------- manifest
def manifest_path(p):
    return p.root / "manifest.json"


def read_manifest(p) -> dict:
    m = manifest_path(p)
    return json.loads(m.read_text()) if m.exists() else {"scene": p.slug, "stages": {}, "versions": []}


def record(p, stage, key, path, **extra):
    m = read_manifest(p)
    rel = Path(path).resolve()
    rel = rel.relative_to(p.root.resolve()).as_posix() if rel.is_relative_to(p.root.resolve()) else str(rel)
    m["stages"][stage] = {"key": key, "path": rel, "updated": time.strftime("%Y-%m-%dT%H:%M:%S"), **extra}
    manifest_path(p).write_text(json.dumps(m, indent=1) + "\n")


def plan(slug=None) -> dict:
    """{stage: {"key", "path", "cached"}} for the scene as it is now."""
    set_scene(slug) if slug else None
    p, cfg = paths(), load_config()
    keys, dirs = stage_keys(cfg, p), None
    dirs = stage_dirs(keys, p)
    n = int(cfg["output"]["frames"])
    out = {}
    for st, k in keys.items():
        d = dirs[st]
        if st in ("render", "post"):
            ext = ".npz" if st == "render" else ".png"
            have = sum((d / f"f{i:04d}{ext}").exists() for i in range(n)) if d.exists() else 0
            out[st] = {"key": k, "path": d, "cached": have, "of": n}
        elif st == "loops":
            total = n * int(cfg["output"].get("loops", 1))
            have = len(list(d.glob("f*.png"))) if d.exists() else 0
            out[st] = {"key": k, "path": d, "cached": have, "of": total}
        else:
            out[st] = {"key": k, "path": d, "cached": int(d.exists() if st == "audio" else
                                                          read_manifest(p)["stages"].get("encode", {}).get("key") == k),
                       "of": 1}
    return out


# ----------------------------------------------------------------------------- render (GPU) -> AOV cache
def _render_worker(job):
    slug, frames, outdir, stage = job
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    os.environ["SCENE"] = slug
    from src.render_frame import FrameContext
    from src.rendering import aov
    ctx = FrameContext(load_config(), stage=stage)
    for f in frames:
        t0 = time.time()
        aov.save(Path(outdir) / f"f{f:04d}.npz", ctx.render_aov(f))
        print(f"[render] frame {f:4d} done in {time.time() - t0:.2f}s", flush=True)
    return len(frames)


def _pool_map(fn, jobs):
    if len(jobs) == 1:
        return [fn(jobs[0])]
    with mp.get_context("spawn").Pool(len(jobs)) as pool:
        return pool.map(fn, jobs)


def render(frames=None, workers=4, stage="final"):
    p, cfg = paths(), load_config()
    key = stage_keys(cfg, p)["render"]
    out = stage_dirs({**stage_keys(cfg, p)}, p)["render"]
    out.mkdir(parents=True, exist_ok=True)
    n = int(cfg["output"]["frames"])
    frames = list(range(n)) if frames is None else list(frames)
    todo = [f for f in frames if not (out / f"f{f:04d}.npz").exists()]
    t0 = time.time()
    if todo:
        w = max(1, min(workers, len(todo)))
        from src.infer.hooks import gpu_work
        # before/after_render_all (src/infer/hooks.py): no model stays resident while the film renders (a short
        # --frames render is a preview and may share the GPU with the small model)
        with gpu_work("render", len(frames), 3000 * w):
            _pool_map(_render_worker, [(p.slug, todo[i::w], str(out), stage) for i in range(w)])
    done = sum((out / f"f{i:04d}.npz").exists() for i in range(n))
    dt = time.time() - t0
    timing = {"seconds": round(dt, 1), "s_per_frame": round(dt / len(todo), 3), "workers": workers} if todo else {}
    prev = read_manifest(p)["stages"].get("render", {})
    record(p, "render", key, out, frames=done, of=n, status="done" if done == n else "partial",
           **(timing or {k: prev[k] for k in ("seconds", "s_per_frame", "workers") if k in prev}))
    _record_relief(p)
    print(f"[render] {len(todo)} rendered, {len(frames) - len(todo)} cached, {time.time() - t0:.1f}s -> {out}")
    return out


def _record_relief(p):
    """manifest["relief"]: the elevation source the scene was built on (credits read it); none for analytic."""
    from src.core.scene import context
    rel = context().terrain_height
    if getattr(rel, "source", None) is None and hasattr(rel, "grid"):
        rel.grid                                           # loads the cached DEM and its source
    if getattr(rel, "source", None):
        m = read_manifest(p)
        m["relief"] = {"source": rel.source, "license": rel.license, "url": None, "attribution": rel.license}
        manifest_path(p).write_text(json.dumps(m, indent=1) + "\n")


# ----------------------------------------------------------------------------- post (CPU) over the AOV cache
_POST = None


def _post_init(slug):
    global _POST
    os.environ["SCENE"] = slug
    from src.compositor.post import PostPipeline
    _POST = (PostPipeline(load_config()),)


def _post_frame(job):
    import cv2
    import numpy as np
    from src.rendering import aov
    src, dst = job
    img, _ = _POST[0].process(aov.load(src), with_text=True)
    tmp = Path(dst).with_suffix(".tmp.png")
    cv2.imwrite(str(tmp), np.ascontiguousarray(img[:, :, ::-1]))
    tmp.replace(dst)
    return dst


def post(frames=None, workers=None):
    p, cfg = paths(), load_config()
    keys = stage_keys(cfg, p)
    dirs = stage_dirs(keys, p)
    src, out = dirs["render"], dirs["post"]
    n = int(cfg["output"]["frames"])
    frames = list(range(n)) if frames is None else list(frames)
    missing = [f for f in frames if not (src / f"f{f:04d}.npz").exists()]
    if missing:
        raise SystemExit(f"[post] {len(missing)} AOV frames missing under render key {keys['render']} "
                         f"(e.g. {missing[:5]}): run `python -m src.cli render` first")
    out.mkdir(parents=True, exist_ok=True)
    todo = [(str(src / f"f{f:04d}.npz"), str(out / f"f{f:04d}.png")) for f in frames if not (out / f"f{f:04d}.png").exists()]
    t0 = time.time()
    if todo:
        workers = workers or max(1, min(12, (os.cpu_count() or 2) - 1))
        with mp.get_context("spawn").Pool(workers, initializer=_post_init, initargs=(p.slug,)) as pool:
            for k, _ in enumerate(pool.imap_unordered(_post_frame, todo, chunksize=2), 1):
                if k % 50 == 0 or k == len(todo):
                    print(f"[post] {k}/{len(todo)}", flush=True)
    done = sum((out / f"f{i:04d}.png").exists() for i in range(n))
    dt = time.time() - t0
    prev = read_manifest(p)["stages"].get("post", {})
    timing = {"seconds": round(dt, 1), "s_per_frame": round(dt / len(todo), 3)} if todo else \
        {k: prev[k] for k in ("seconds", "s_per_frame") if k in prev}
    record(p, "post", keys["post"], out, frames=done, of=n, render_key=keys["render"],
           status="done" if done == n else "partial", **timing)
    print(f"[post] {len(todo)} composited, {len(frames) - len(todo)} cached, {time.time() - t0:.1f}s -> {out}")
    return out


# ----------------------------------------------------------------------------- loops, encode, verify
def loops():
    from src.typography.loops import assemble
    p, cfg = paths(), load_config()
    keys = stage_keys(cfg, p)
    dirs = stage_dirs(keys, p)
    order = cfg["text"].get("languages", {}).get("loop_order", ["en", "es", "fr"])
    n_loops = int(cfg["output"].get("loops", len(order)))
    order = [order[k % len(order)] for k in range(n_loops)]
    out = dirs["loops"]
    total = int(cfg["output"]["frames"]) * len(order)
    if not (out.exists() and len(list(out.glob("f*.png"))) == total):
        if out.exists():
            shutil.rmtree(out)
        assemble(dirs["post"], out, order, cfg)
    record(p, "loops", keys["loops"], out, frames=total, post_key=keys["post"])
    return out


def deliver():
    """loops -> encode (Instagram profile, audio synthesised and muxed) -> verify."""
    p, cfg = paths(), load_config()
    keys = stage_keys(cfg, p)
    src = loops()
    env = dict(os.environ, SCENE=p.slug)
    subprocess.run([sys.executable, "-m", "src.validation.encode", "--frames", str(src)], cwd=ROOT, env=env, check=True)
    from src.deliver.scene_credits import credits_for_scene
    (p.output / "CREDITS.md").write_text(credits_for_scene(p.slug))
    r = subprocess.run([sys.executable, "-m", "src.validation.verify"], cwd=ROOT, env=env)
    record(p, "encode", keys["encode"], p.output, loops_key=keys["loops"], verify="pass" if r.returncode == 0 else "fail")
    return r.returncode


# ----------------------------------------------------------------------------- versions and cleaning
def version(notes: str = ""):
    """Snapshot the current state as scenes/<slug>/versions/vNNN/ (immutable)."""
    from src.scene.resolve import resolve
    p, cfg = paths(), load_config()
    vroot = p.root / "versions"
    n = 1 + max([int(d.name[1:]) for d in vroot.glob("v[0-9][0-9][0-9]")] or [0])
    v = vroot / f"v{n:03d}"
    v.mkdir(parents=True)
    raw = json.loads(p.scene_json.read_text())
    (v / "resolved.json").write_text(json.dumps(resolve(raw), indent=1, ensure_ascii=False) + "\n")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "src"], cwd=ROOT, capture_output=True, text=True).stdout.strip())
    meta = {"version": v.name, "git": head, "src_dirty": dirty, "keys": stage_keys(cfg, p),
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "manifest": read_manifest(p)["stages"]}
    (v / "version.json").write_text(json.dumps(meta, indent=1) + "\n")
    for name in (f"{p.basename}_contact_sheet.png", f"{p.basename}_preview.mp4"):
        if (p.output / name).exists():
            shutil.copy2(p.output / name, v / name)
    (v / "notes.md").write_text(notes.strip() + "\n" if notes else "")
    m = read_manifest(p)
    m.setdefault("versions", []).append({"version": v.name, "keys": meta["keys"], "created": meta["created"]})
    manifest_path(p).write_text(json.dumps(m, indent=1) + "\n")
    print(f"[version] {v.relative_to(ROOT)}  git {head[:8]}{' (src dirty)' if dirty else ''}")
    return v


def clean(keep_versions=True, dry_run=False):
    """Delete cached AOV / post / loops directories that are neither current nor (optionally) pinned by a version."""
    p, cfg = paths(), load_config()
    keep = set(stage_keys(cfg, p).values())
    if keep_versions:
        for v in read_manifest(p).get("versions", []):
            keep |= set(v["keys"].values())
    freed = 0
    for sub in ("aov", "post", "loops"):
        for d in sorted((p.renders / sub).glob("*")) if (p.renders / sub).exists() else []:
            if d.is_dir() and d.name not in keep:
                size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                freed += size
                print(f"[clean] {'would remove' if dry_run else 'remove'} {d.relative_to(p.root)}  {size / 1e9:.1f} GB")
                if not dry_run:
                    shutil.rmtree(d)
    print(f"[clean] {freed / 1e9:.1f} GB {'reclaimable' if dry_run else 'freed'}")
