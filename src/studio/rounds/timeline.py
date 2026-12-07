"""Stage 6, timeline: five ways to place events from presets/events (src/events_lib) over the film, anchored on the keys
and the gaps of the current timeline. The preview is the time strip: existing events in grey, the new ones with their
intensity envelope, the key frames as marks. CPU only; the playblast of the chosen one is a job.
"""
from __future__ import annotations

import copy
import json

import numpy as np

from src.studio import rounds as R

STAGE = "timeline"
STRIP_W, STRIP_H = 540, 110


def _scene(ctx):
    return json.loads((ctx["st"].root / "scene.json").read_text())


def _loop_s(raw):
    o = raw["output"]
    return float(o["frames"]) / float(o["fps"])


def anchors(raw) -> list[float]:
    """Moments worth an event: the key times, and the middle of every gap between events that is longer than 1.5 s."""
    loop = _loop_s(raw)
    ts = sorted(float(e["t_s"]) for e in raw.get("timeline", []) if isinstance(e.get("t_s"), (int, float)))
    pts = [float(k["t_s"]) for k in raw.get("keys", []) if isinstance(k.get("t_s"), (int, float))]
    edges = [0.0] + ts + [loop]
    for a, b in zip(edges, edges[1:]):
        if b - a > 1.5:
            pts.append(round((a + b) / 2, 2))
    return sorted(set(pts))


def _anchor_xy(raw):
    for e in raw.get("timeline", []):
        xy = (e.get("at") or {}).get("xy")
        if xy:
            return [float(xy[0]), float(xy[1])]
    for lm in raw.get("landmarks", []):
        xy = (lm.get("at") or {}).get("xy")
        if xy:
            return [float(xy[0]), float(xy[1])]
    return [0.0, 0.0]


def _valid(raw, patch, root) -> bool:
    from src.agent.patch import merge_patch, validate_raw
    try:
        return not validate_raw(merge_patch(raw, patch), root)
    except Exception:                                                        # noqa: BLE001
        return False


def candidates(ctx, action, seed, around=None, exclude=frozenset()):
    from src import events_lib
    raw = _scene(ctx)
    st = ctx["st"]
    existing = copy.deepcopy(raw.get("timeline", []))
    pts, xy, loop = anchors(raw), _anchor_xy(raw), _loop_s(raw)
    names = events_lib.names()
    rng = np.random.default_rng(seed)
    out, tried = [], 0
    base_new = []
    if around is not None:                                  # more_like / mix: keep the new events of the proposal
        base_new = [e for e in around["patch"]["timeline"] if e not in existing]
    want = 14
    while len(out) < want and tried < 80:
        tried += 1
        taken = {e["id"] for e in existing}
        new, recipes = [], []
        for _ in range(int(rng.integers(1, 3))):
            name = str(rng.choice(names))
            t = float(rng.choice(pts)) if pts else loop / 2
            t = round(float(np.clip(t + rng.uniform(-0.4, 0.4), 0.2, loop - 1.5)), 2)
            try:
                evs = events_lib.strip_private(events_lib.expand(name, int(rng.integers(0, 10_000)), t,
                                                                 {"xy": xy, "taken_ids": taken | {e["id"] for e in new}, "loop_s": loop}))
            except Exception:                                                # noqa: BLE001
                continue
            new += evs
            recipes.append((name, t))
        if not new:
            continue
        kept = base_new if around is not None and action == "more_like" and rng.random() < 0.5 else []
        tl = sorted(existing + kept + new, key=lambda e: e.get("t_s", 0.0))
        patch = {"timeline": tl}
        if not _valid(raw, patch, st.root):
            continue
        out.append({"id": "tl-" + R.patch_hash(patch)[:6], "title": " + ".join(f"{n} @{t:g}s" for n, t in recipes),
                    "note": f"{len(new)} event(s) from presets/events", "patch": patch,
                    "by": {"kind": "code", "how": f"events_lib seed {seed}"}, "recipes": recipes, "new": new,
                    "features": [f"event:{n}" for n, _ in recipes]})
    return out


def baseline(ctx):
    return {"id": "current", "title": "Actual", "patch": {}, "by": {"kind": "code", "how": "current timeline"}}


def _strip(raw, new_ids: set[str], recipes) -> np.ndarray:
    import cv2
    img = np.full((STRIP_H, STRIP_W, 3), 18, np.uint8)
    loop = _loop_s(raw)
    x = lambda t: int(round(t / loop * (STRIP_W - 1)))                       # noqa: E731
    cv2.line(img, (0, STRIP_H - 18), (STRIP_W - 1, STRIP_H - 18), (70, 70, 80), 1)
    for k in raw.get("keys", []):
        if isinstance(k.get("t_s"), (int, float)):
            cv2.drawMarker(img, (x(k["t_s"]), STRIP_H - 10), (230, 163, 61), cv2.MARKER_TRIANGLE_UP, 8, 1)
    from src import events_lib
    for name, t in recipes:
        try:
            ys = [events_lib.envelope(name, tt) for tt in np.linspace(t, min(loop, t + 6), 40)]
            m = max(max(ys), 1e-6)
            pts = [(x(t + i * 6 / 39), int(STRIP_H - 20 - (y / m) * 50)) for i, y in enumerate(ys)]
            cv2.polylines(img, [np.array(pts, np.int32)], False, (90, 200, 120), 1, cv2.LINE_AA)
        except Exception:                                                    # noqa: BLE001
            pass
    for e in raw.get("timeline", []):
        if not isinstance(e.get("t_s"), (int, float)):
            continue
        new = e["id"] in new_ids
        col = (90, 200, 120) if new else (130, 130, 140)
        cv2.line(img, (x(e["t_s"]), 12 if new else 24), (x(e["t_s"]), STRIP_H - 18), col, 2 if new else 1)
        cv2.putText(img, e["id"][:14], (max(0, x(e["t_s"]) - 20), 10 if new else 21), cv2.FONT_HERSHEY_SIMPLEX, 0.28, col, 1, cv2.LINE_AA)
    return img


def previews(ctx, cands, emit):
    import cv2
    from src.agent.patch import merge_patch
    raw = _scene(ctx)
    st = ctx["st"]
    out = st.dir / "thumbcache"
    out.mkdir(parents=True, exist_ok=True)
    for c in cands:
        after = merge_patch(raw, c["patch"]) if c["patch"] else raw
        old = {e["id"] for e in raw.get("timeline", [])}
        new_ids = {e["id"] for e in after.get("timeline", [])} - old
        img = _strip(after, new_ids, c.get("recipes", []))
        path = out / f"tl_{R.patch_hash(c['patch'])}.jpg"
        cv2.imwrite(str(path), img[:, :, ::-1])
        c["thumbs"] = [str(path)]
        c["feat"] = R.image_features(np.ascontiguousarray(img), grid=(16, 4))
        c["preview_s"] = 0.0
