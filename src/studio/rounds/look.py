"""Stage 7, look: five grades of the same frames, post-processed over the AOV cache on the CPU (seconds, no GPU).

Candidates are the files of presets/looks/ and, once those are used up or asked for, blends and bounded jitters of
them. Only the blocks the post stage reads (``grading``, ``pixel_art``, ``tower_glitch``) are touched, so a look
choice redoes post, loops and encode and never the render.
"""
from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from src.studio import rounds as R
from src.studio import taste_bridge
from src.studio.state import SceneState, StudioError, now

LOOK_BLOCKS = ("grading", "pixel_art", "tower_glitch")
THUMB_W = 270


# ----------------------------------------------------------------------------- the frames to show
def pick_frames(info: dict, aov_dir: Path, n_frames: int, count: int = 2) -> list[int]:
    """Key frames if the scene has keys, else the moments of its timeline; only frames the AOV cache has."""
    want = [k["frame"] for k in info.get("keys", []) if k.get("frame") is not None]
    fps = (info.get("output") or {}).get("fps", 30)
    ev = {e["id"]: round(e["t_s"] * fps) for e in info.get("events", [])}
    want += [ev[i] for i in ("blast_1", "wave", "tower_fail") if i in ev]
    want += [n_frames // 4, n_frames // 2, (3 * n_frames) // 4]
    have = [f for f in dict.fromkeys(want) if 0 <= f < n_frames and (aov_dir / f"f{f:04d}.npz").exists()]
    if not have:                                   # a partial cache: whatever is there
        have = sorted(int(p.stem[1:]) for p in aov_dir.glob("f*.npz"))[:count]
    # spread them: first, then the one farthest in time
    out = have[:1]
    while len(out) < min(count, len(have)):
        out.append(max((f for f in have if f not in out), key=lambda f: min(abs(f - o) for o in out)))
    return sorted(out)


def aov_dir_for(scenes_root: Path, slug: str) -> Path | None:
    """The AOV cache to preview on: the current render key's if it exists, else the last render the manifest recorded."""
    root = Path(scenes_root) / slug
    try:
        m = json.loads((root / "manifest.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    rec = m.get("stages", {}).get("render")
    if not rec:
        return None
    d = root / rec["path"]
    return d if d.exists() else None


# ----------------------------------------------------------------------------- candidates
def preset_looks(root: Path) -> list[dict]:
    out = []
    for f in sorted((root / "presets" / "looks").glob("*.json")):
        doc = json.loads(f.read_text())
        patch = {k: doc[k] for k in LOOK_BLOCKS if k in doc}
        if "grading" in patch:
            out.append({"id": f.stem, "title": doc.get("_description", f.stem).split(":")[0].strip().capitalize(),
                        "note": doc.get("_description", ""), "patch": patch, "features": [f"look:{f.stem}"],
                        "by": {"kind": "code", "how": f"preset looks/{f.stem}"}})
    return out


def derived_looks(pool: list[dict], count: int, seed: int, around: dict | None = None) -> list[dict]:
    """Blends of two presets (or, with ``around``, jitters of one patch) drawn from ``seed``."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(count):
        if around is not None:
            patch = R.jitter(around["patch"], rng, amount=float(rng.uniform(0.05, 0.18)))
            out.append({"id": f"{around.get('id', 'x')}~{seed}.{i}", "title": f"Variante de {around['title']}",
                        "note": "bounded jitter of the chosen look", "patch": patch,
                        "features": [f"look:{around['id'].split('~')[0].split('+')[0]}"],
                        "by": {"kind": "code", "how": f"jitter seed {seed}.{i}"}})
        else:
            a, b = rng.choice(len(pool), size=2, replace=False)
            t = float(rng.uniform(0.3, 0.7))
            out.append({"id": f"{pool[a]['id']}+{pool[b]['id']}@{t:.2f}", "title": f"{pool[a]['title']} + {pool[b]['title']}",
                        "note": f"blend {1 - t:.0%}/{t:.0%}", "patch": R.blend(pool[a]["patch"], pool[b]["patch"], t),
                        "features": [f"look:{pool[a]['id']}", f"look:{pool[b]['id']}"],
                        "by": {"kind": "code", "how": f"blend seed {seed}"}})
    return out


# ----------------------------------------------------------------------------- thumbnails (CPU pool)
def _thumb_task(task):
    """In a worker: post-process ``frames`` of the AOV cache under ``patch``; returns [(path, seconds)]."""
    slug, aov_dir, frames, patch, outs = task
    os.environ["SCENE"] = slug
    import cv2
    from src.agent.patch import merge_patch
    from src.compositor.post import PostPipeline
    from src.core.common import load_config
    from src.rendering import aov
    cfg = merge_patch(load_config(), patch)
    pp = PostPipeline(cfg)
    res = []
    for f, out in zip(frames, outs):
        t0 = time.time()
        img, _ = pp.process(aov.load(Path(aov_dir) / f"f{f:04d}.npz"), with_text=True)
        h = round(img.shape[0] * THUMB_W / img.shape[1])
        small = cv2.resize(img, (THUMB_W, h), interpolation=cv2.INTER_AREA)
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out), np.ascontiguousarray(small[:, :, ::-1]), [cv2.IMWRITE_JPEG_QUALITY, 88])
        res.append((str(out), round(time.time() - t0, 2)))
    return res


def render_thumbs(st: SceneState, slug: str, aov_dir: Path, frames: list[int], cands: list[dict], emit=None,
                  workers: int | None = None, task_fn=_thumb_task, pool_factory=None) -> list[dict]:
    """Thumbnails for every candidate (cached by scene text, AOV dir, patch and frame); sets ``cand['thumbs']``."""
    scene_h = hashlib.sha1((st.root / "scene.json").read_bytes()).hexdigest()[:8]
    cache = st.dir / "thumbcache"
    tasks, todo = [], []
    for c in cands:
        pv = c.get("preview_patch", c["patch"])               # what to draw (a text preview needs text.bake on)
        outs = [cache / f"{scene_h}_{aov_dir.name}_{R.patch_hash(pv)}_f{f:04d}.jpg" for f in frames]
        c["thumbs"] = [str(o) for o in outs]
        if not all(o.exists() for o in outs):
            tasks.append((slug, str(aov_dir), frames, pv, [str(o) for o in outs]))
            todo.append(c)
    if tasks:
        st._ensure_dir()
        workers = workers or max(1, min(6, (os.cpu_count() or 2) - 1, len(tasks)))
        if workers == 1 or pool_factory == "inline":
            results = [task_fn(t) for t in tasks]
        else:
            with (pool_factory or (lambda: ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"))))() as ex:
                results = []
                for i, r in enumerate(ex.map(task_fn, tasks), 1):
                    results.append(r)
                    if emit:
                        emit(0.1 + 0.8 * i / len(tasks), f"{i}/{len(tasks)} looks")
        for c, r in zip(todo, results):
            c["preview_s"] = round(sum(s for _, s in r), 2)
    return cands


def features_of(c: dict) -> np.ndarray:
    import cv2
    img = cv2.imread(c["thumbs"][0])[:, :, ::-1]
    return R.image_features(np.ascontiguousarray(img))


# ----------------------------------------------------------------------------- the round
def propose(ctx: dict, action: str = "start", *, emit=None, of: str | None = None, n: int | None = None,
            mix: tuple[int, int] | None = None, seed: int | None = None, k: int = 5, task_fn=_thumb_task,
            pool_factory=None, plan_fn=None, axis: str | None = None) -> dict:
    """Build and save one round. ``ctx``: {st, scenes_root, root, info, plan_fn?}.

    action: start (the presets) | other (a fresh batch, nothing already shown) | more_like (jitters of proposal ``n``
    of round ``of``) | mix (blend of proposals ``mix`` of round ``of``)."""
    st: SceneState = ctx["st"]
    emit = emit or (lambda *a, **kw: None)
    aov_dir = aov_dir_for(ctx["scenes_root"], st.slug)
    if aov_dir is None:
        raise StudioError("this scene has no AOV cache to preview a look on; render it first (a few frames are enough)")
    info = ctx["info"]
    n_frames = int((info.get("output") or {}).get("frames", 0))
    frames = pick_frames(info, aov_dir, n_frames)
    if not frames:
        raise StudioError("the AOV cache has no frames")
    seed = int(seed if seed is not None else time.time()) % 2**31
    emit(0.02, "candidates")
    presets = preset_looks(ctx["root"])
    seen = R.seen_patches(st, "look")
    parent = None
    if action == "start":
        cands = presets
    elif action == "other":
        fresh = [c for c in presets if R.patch_hash(c["patch"]) not in seen]
        cands = fresh + derived_looks(presets, 14, seed)
    elif action in ("more_like", "mix"):
        base = R.load_round(st, of)
        parent = {"round": of}
        if action == "more_like":
            ref = base["proposals"][(n or 1) - 1]
            cands = derived_looks(presets, 12, seed, around=ref)
            parent["proposal"] = n
        else:
            a, b = (base["proposals"][i - 1] for i in mix)
            merged = {"id": f"{a['id']}x{b['id']}", "title": f"{a['title']} × {b['title']}", "note": "50/50 blend",
                      "patch": R.blend(a["patch"], b["patch"], 0.5), "by": {"kind": "code", "how": "mix"}}
            cands = [merged] + derived_looks(presets, 8, seed, around=merged)
            parent["mix"] = list(mix)
    else:
        raise StudioError(f"unknown look action {action}")
    cands = [c for c in cands if R.patch_hash(c["patch"]) not in seen or action == "start"] or cands
    baseline = {"id": "current", "title": "Actual", "patch": {}, "by": {"kind": "code", "how": "current scene"}}
    emit(0.05, f"previewing {len(cands)} looks on frames {frames}")
    render_thumbs(st, st.slug, aov_dir, frames, [baseline] + cands, emit=emit, task_fn=task_fn, pool_factory=pool_factory)
    feats = np.stack([features_of(c) for c in cands])
    for c in cands:
        c["features"] = taste_bridge.features_for(c)
    ax = axis if axis in taste_bridge.AXES else "aesthetic"
    pick, biased = taste_bridge.pick(cands, feats, features_of(baseline), k, seed, ax)
    chosen = [cands[i] for i in pick]
    plan_fn = plan_fn or ctx.get("plan_fn")
    proposals = []
    for c in chosen:
        cost = None
        if plan_fn:
            try:
                p = plan_fn(st.slug, c["patch"])
                cost = {"stages": p["stages"], "frames": p["frames"], "seconds": p["seconds"]}
            except Exception as e:                                           # noqa: BLE001
                cost = {"error": f"{type(e).__name__}: {e}"}
        proposals.append({"id": c["id"], "title": c["title"], "note": c.get("note", ""), "patch": c["patch"],
                          "thumbs": [Path(t).relative_to(st.root).as_posix() for t in c["thumbs"]],
                          "by": c["by"], "preview_s": c.get("preview_s"), "cost": cost, "features": c["features"]})
    rnd = {"id": R.next_round_id(st), "stage": "look", "action": action, "seed": seed, "frames": frames, "axis": ax, "taste": biased,
           "aov": aov_dir.name, "parent": parent, "created": now(), "head": st.head(),
           "baseline": [Path(t).relative_to(st.root).as_posix() for t in baseline["thumbs"]],
           "proposals": proposals}
    R.save_round(st, rnd)
    emit(1.0, f"round {rnd['id']}")
    return rnd


def text_round(ctx: dict, request: str, *, emit=None, text_fn=None, task_fn=_thumb_task, pool_factory=None,
               plan_fn=None, blocks: list[str] | None = None) -> dict:
    """Free text -> a merge patch (the ``scene_patch`` capability) -> a round with that one proposal, previewed when
    it only touches the look. The patch is validated with ``plan_change``'s resolver before it is shown."""
    from src.studio import agents
    st: SceneState = ctx["st"]
    emit = emit or (lambda *a, **kw: None)
    raw = json.loads((st.root / "scene.json").read_text())
    emit(0.05, "asking the local model")
    if text_fn is None:
        ctx_fn = (lambda r: agents.blocks_context(r, blocks)) if blocks else agents.look_context
        text_fn = lambda slug, req, r: agents.text_to_patch(slug, req, r, context_fn=ctx_fn)   # noqa: E731
    got = text_fn(st.slug, request, raw)
    patch = got["patch"]
    plan_fn = plan_fn or ctx.get("plan_fn")
    cost = None
    if plan_fn:
        p = plan_fn(st.slug, patch)                                        # raises if the patch does not resolve
        cost = {"stages": p["stages"], "frames": p["frames"], "seconds": p["seconds"]}
    only_post = cost is not None and "render" not in cost["stages"] and "audio" not in cost["stages"]
    prop = {"id": f"text~{R.patch_hash(patch)}", "title": request[:60], "note": request, "patch": patch,
            "thumbs": [], "by": got["by"], "preview_s": None, "cost": cost,
            "needs_render": not only_post}
    aov_dir = aov_dir_for(ctx["scenes_root"], st.slug)
    frames = pick_frames(ctx["info"], aov_dir, int((ctx["info"].get("output") or {}).get("frames", 0))) if aov_dir else []
    baseline = {"id": "current", "title": "Actual", "patch": {}}
    if only_post and frames:
        cand = {"patch": patch}
        render_thumbs(st, st.slug, aov_dir, frames, [baseline, cand], task_fn=task_fn, pool_factory=pool_factory)
        prop["thumbs"] = [Path(t).relative_to(st.root).as_posix() for t in cand["thumbs"]]
        prop["preview_s"] = cand.get("preview_s")
    rnd = {"id": R.next_round_id(st), "stage": "look", "action": "text", "seed": None, "frames": frames,
           "aov": aov_dir.name if aov_dir else None, "parent": None, "created": now(), "head": st.head(),
           "baseline": [Path(t).relative_to(st.root).as_posix() for t in baseline.get("thumbs", [])],
           "request": request, "proposals": [prop]}
    R.save_round(st, rnd)
    emit(1.0, f"round {rnd['id']}")
    return rnd
