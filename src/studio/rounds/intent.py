"""Intent rounds: five variations of the scene's intent document along ONE axis (structural, aesthetic or narrative),
each composed into a scene patch by the grammar (src/grammar). The axis is chosen by the user for the round, locked paths
of the intent are never varied, and what cannot be drawn is said, not hidden.

Preview: a proposal that only changes the look is drawn with the post stage over the AOV cache (CPU); one that changes
the scene is drawn in clay by the preview worker (GPU).
"""
from __future__ import annotations

import copy
import json

import numpy as np

from src.studio import rounds as R
from src.studio.state import StudioError

STAGE = "intent"
LOOK_BLOCKS = {"grading", "pixel_art", "tower_glitch"}
WATER = ("none", "shore", "partial", "flooded")
MOVES = ("descend", "orbit", "rise", "push_in", "crane")
PACE = ("slow", "steady", "tense")
ANCHORS = ("k1", "k2", "k3")


def load_intent(ctx):
    """The scene's intent.json, else the rules' reading of its brief."""
    from src.grammar.intent import Intent
    from src.grammar.parse import parse
    root = ctx["st"].root
    f = root / "intent.json"
    if f.exists():
        return Intent.model_validate_json(f.read_text(encoding="utf-8"))
    brief = (root / "brief.md").read_text(encoding="utf-8") if (root / "brief.md").exists() else ""
    text = next((ln.strip() for ln in brief.splitlines() if len(ln.strip()) > 20 and not ln.startswith("#")), "") or "Una ciudad en ruinas al anochecer"
    return parse(text).intent


def _locked(intent, path: str) -> bool:
    return any(path == lk.path or path.startswith(lk.path + ".") or lk.path.startswith(path + ".") for lk in intent.locks)


def vary(intent, axis: str, rng, cat: dict):
    """One variation of ``intent`` on ``axis`` (a copy); (intent, [changed paths])."""
    it = intent.model_copy(deep=True)
    changed: list[str] = []

    def setp(path, fn):
        if _locked(intent, path):
            return
        fn()
        changed.append(path)

    if axis == "aesthetic":
        looks = sorted(cat["look"])
        setp("style.look", lambda: setattr(it.style, "look", str(rng.choice(looks))))
        if rng.random() < 0.6:
            setp("style.atmosphere", lambda: setattr(it.style, "atmosphere", str(rng.choice(sorted(cat["atmosphere"])))))
    elif axis == "structural":
        fams = sorted(cat["landmark"])
        setp("world.landmark.family", lambda: (setattr(it.world.landmark, "family", str(rng.choice(fams))),
                                                setattr(it.world.landmark, "preset", None)))
        if rng.random() < 0.6:
            setp("world.water", lambda: setattr(it.world, "water", str(rng.choice(WATER))))
        if rng.random() < 0.6:
            setp("world.damage", lambda: setattr(it.world, "damage", float(rng.choice([0.2, 0.5, 0.8]))))
    elif axis == "narrative":
        recipes = sorted(cat["event"])
        def add_events():
            from src.grammar.intent import Event
            n = int(rng.integers(1, 3))
            it.events = [Event(recipe=str(r), anchor=str(rng.choice(ANCHORS))) for r in rng.choice(recipes, size=n, replace=False)]
        setp("events", add_events)
        setp("motion.pace", lambda: setattr(it.motion, "pace", str(rng.choice(PACE))))
        if rng.random() < 0.5:
            setp("motion.camera_moves", lambda: setattr(it.motion, "camera_moves", [str(rng.choice(MOVES))]))
    it.seed = int(rng.integers(1, 10_000))
    return it, changed


def prune(raw: dict, patch: dict) -> dict:
    """Only what actually differs from the scene (the grammar writes values the scene may already have)."""
    from src.agent.patch import merge_patch
    return R.diff_patch(raw, merge_patch(raw, patch)) or {}


def candidates(ctx, action, seed, around=None, exclude=frozenset()):
    from src.grammar.catalogue import catalogue
    from src.grammar.compose import compose
    from src.taste import features_of
    raw = json.loads((ctx["st"].root / "scene.json").read_text())
    axis = ctx.get("axis") or "aesthetic"
    base = load_intent(ctx)
    cat = catalogue()
    rng = np.random.default_rng(seed)
    out, tries = [], 0
    while len(out) < 8 and tries < 40:
        tries += 1
        it, changed = vary(base, axis, rng, cat)
        if not changed:
            raise StudioError("every path this axis would vary is locked in the intent")
        comp = compose(it, raw, keep_hero=True)
        if not comp.report.ok:
            continue
        patch = prune(raw, comp.patch)
        if not patch:
            continue
        out.append({"id": f"in-{R.patch_hash(patch)[:6]}", "title": " · ".join(f"{c.split('.')[-1]}: {_show(it, c)}" for c in changed)[:90],
                    "note": f"eje {axis}; " + "; ".join(e["asked"] for e in comp.explanation if e["status"] in ("approximate", "missing"))[:160],
                    "patch": patch, "intent": it.canonical(), "explanation": comp.explanation,
                    "features": features_of(it, comp.patch, comp.terms), "by": {"kind": "code", "how": f"grammar.compose, eje {axis}, seed {seed}"}})
    return out


def _show(it, path):
    cur = it
    for part in path.split("."):
        cur = getattr(cur, part, None)
    if isinstance(cur, list):
        return ", ".join(getattr(x, "recipe", str(x)) for x in cur)
    return str(cur)


def baseline(ctx):
    return {"id": "current", "title": "Actual", "patch": {}, "by": {"kind": "code", "how": "current scene"}}


def previews(ctx, cands, emit):
    """Look-only proposals: post over the AOV cache; the rest: clay in one worker process."""
    import cv2
    from src.studio.rounds import clay, look
    st = ctx["st"]
    post_only = [c for c in cands if c["patch"] and set(c["patch"]) <= LOOK_BLOCKS]
    aov = look.aov_dir_for(ctx["scenes_root"], st.slug)
    if post_only and aov is not None:
        fr = look.pick_frames(ctx["info"], aov, int((ctx["info"].get("output") or {}).get("frames", 0)))
        look.render_thumbs(st, st.slug, aov, fr, post_only + [c for c in cands if not c["patch"]], emit=emit,
                           task_fn=ctx.get("task_fn", look._thumb_task), pool_factory=ctx.get("pool_factory"))
    rest = [c for c in cands if c not in post_only or aov is None]
    clay.clay_previews(ctx, rest, emit, "in")
    for c in cands:
        c["feat"] = R.image_features(np.ascontiguousarray(cv2.imread(c["thumbs"][0])[:, :, ::-1])) if c.get("thumbs") else np.zeros(8 * 14 * 3, np.float32)
