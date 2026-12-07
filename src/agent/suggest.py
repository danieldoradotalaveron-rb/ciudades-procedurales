"""Machine-usable suggestions for the findings of ``cli evaluate``.

Every finding gets two fields: ``suggestion`` (a JSON merge patch for ``scene.json``, or ``None``) and
``suggestion_note`` (one sentence: what the patch does, or why there is none). ``src/agent/runner.py`` already
applies the ``suggestion`` of the first blocking finding as a ``plan-change``.

A patch is only emitted when it is derived from data and scored by a cheap proxy (no render):

========================  ====================================================================================
finding                   suggestion
========================  ====================================================================================
focus_visible (low)       ``camera`` patch from a bounded grid (distance, height, vfov, look_at.z_m / pitch, yaw),
focus_ui_overlap          scored by the share of the hero landmark's vertical line that stays in frame, off the
                          text block and off the interface rectangles over the frames of the finding
key_iou, key_hold_iou     ``camera`` patch from the same grid, scored by how close the projected landmark (centre
                          and top/base) lands to the key silhouette's bounding box at the key time
text / key_text_overlap   ``text.block_top`` moved (bounded by ``safe_top`` / ``safe_bottom``) by the smallest
                          shift that takes the text off the interface (or the key silhouette)
dead stretch, hook,       no patch: a timeline note with the stretch and a time for a new event or camera kick
event_perception, motion
anything else             ``None`` plus the reason (grading, flicker, loop seam: no safe data-derived patch)
========================  ====================================================================================

Camera moves are bounded (``BOUNDS``) and a candidate has to beat the current framing by ``MIN_GAIN``; otherwise the
suggestion is ``None`` and the note says so (an occlusion by layers is not a camera problem: use ``cli layout
--refine``). The landmark's vertical extent comes from ``landmarks[hero].height_m``, ``focus.height_m`` or, failing
those, the camera pivot height; with none of them there is no camera suggestion.

Safe camera suggestions: a nudge picked by the cheap framing scores above is only a candidate. It is attached as
``suggestion`` (with ``validated: true`` and ``suggestion_validation``) when ``camera_fit``'s context-mass proxy (the
hero and the OSM buildings as clay, scored against the keys) improves by ``PROXY_MARGIN``; otherwise the patch moves to
``unvalidated_suggestion``, ``suggestion`` is ``None`` and ``validated`` is ``False``, so ``cli run`` never applies it.
``verify_by_render`` (``--verify-suggestions``) goes further: it renders the key frames before and after the patch
(at most ``MAX_VERIFY_PATCHES`` x 3 frames plus the 3 of the start) and keeps the suggestion only if the mean key IoU
rises by ``VERIFY_MIN_GAIN``. Rejected patches are remembered per post key in ``evaluations/rejected_suggestions.json``
and not offered again for that key.
"""
from __future__ import annotations

import copy
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

BOUNDS = {"vfov_deg": (12.0, 60.0), "distance_scale": (0.7, 1.4), "height_scale": (0.6, 2.0), "height_max_m": 1500.0,
          "pitch_deg": (-35.0, 15.0), "yaw_deg": 6.0, "look_z_scale": (-0.5, 1.2)}
MIN_GAIN = 0.05                  # a camera candidate must raise the framing score by this much
SAMPLES = 7                      # points along the landmark's vertical line
SHIFT_STEP_PX = 12
FRAME_MARGIN = 0.04
PROXY_MARGIN = 0.02              # a camera suggestion must raise camera_fit's proxy score by this much to be attached
VERIFY_MIN_GAIN = 0.02           # --verify-suggestions: mean key IoU (render) must rise by this much
MAX_VERIFY_PATCHES = 2           # distinct camera patches verified per evaluation (3 key frames each)
REJECTED_FILE = "rejected_suggestions.json"


# ----------------------------------------------------------------------------- the hero landmark
def landmark_roi(cfg: Mapping) -> tuple[float, float, float] | None:
    """(x, y, height_m) of the hero landmark the camera aims at, or None when its height is not in the data."""
    from src.core import common
    try:
        x, y = common.camera_target(dict(cfg))
    except (KeyError, ValueError, TypeError):
        return None
    lms = [m for m in cfg.get("landmarks", []) if isinstance(m, Mapping)]
    hero = next((m for m in lms if m.get("role") == "hero"), lms[0] if lms else {})
    h = hero.get("height_m") or (cfg.get("focus") or {}).get("height_m")
    if h is None and hero:
        h = preset_height(hero)
    if h is None:
        pivot = ((cfg.get("camera") or {}).get("drama") or {}).get("pivot")
        h = pivot[2] if isinstance(pivot, (list, tuple)) and len(pivot) >= 3 else None
    return (float(x), float(y), float(h)) if h else None


def preset_height(lm: Mapping) -> float | None:
    """Height (m) of a landmark from its data: the preset's ``_expected.height_m`` or, failing that, the bounds of the
    procgen mesh the generator builds (``camera_fit.landmark_mesh``). None when neither exists."""
    import json
    from pathlib import Path
    if lm.get("preset") and lm.get("type"):
        path = Path(__file__).resolve().parents[2] / "presets" / "landmarks" / str(lm["type"]) / f"{Path(str(lm['preset'])).stem}.json"
        try:
            h = ((json.loads(path.read_text()).get("_expected") or {}).get("height_m"))
            if h:
                return float(h)
        except (OSError, ValueError):
            pass
    if not (lm.get("preset") or lm.get("params")):
        return None                                                 # a generator's bare defaults are not this landmark
    try:
        from src.agent.camera_fit import landmark_mesh
        mesh, _ = landmark_mesh(lm)
        if mesh is not None:
            z = np.asarray(mesh.positions, np.float64)[:, 2]
            return float(z.max() - z.min()) or None
    except Exception:                                               # noqa: BLE001 - optional dependency
        pass
    return None


def _line_points(roi) -> np.ndarray:
    from src.core import common
    x, y, h = roi
    g = float(common.terrain_height(np.float64(x), np.float64(y)))
    z = g + h * np.linspace(0.04, 1.0, SAMPLES)
    return np.c_[np.full(SAMPLES, x), np.full(SAMPLES, y), z]


def _project(cfg, t_norm, P):
    from src.agent.layout import _project
    sx, sy, w = _project(cfg, float(t_norm), P)
    return np.asarray(sx), np.asarray(sy), np.asarray(w)


def _rects(ui: np.ndarray | None) -> list[tuple[float, float, float, float]]:
    """Bounding boxes (x0, x1, y0, y1; fractions) of the connected rows/columns of a UI mask: coarse but enough."""
    if ui is None or not ui.any():
        return []
    import cv2
    h, w = ui.shape
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ui.astype(np.uint8), connectivity=8)
    return [(x / w, (x + ww) / w, y / h, (y + hh) / h) for x, y, ww, hh, a in stats[1:] if a >= 0.002 * h * w]


def framing_score(cfg: Mapping, roi, times: Sequence[float], text_band=None, rects=()) -> float:
    """Share of landmark sample points (over ``times``) that are in frame, off the text block and off the UI."""
    P = _line_points(roi)
    ok = total = 0
    for t in times:
        sx, sy, w = _project(cfg, t, P)
        good = (w > 0) & (sx >= FRAME_MARGIN) & (sx <= 1 - FRAME_MARGIN) & (sy >= FRAME_MARGIN) & (sy <= 1 - FRAME_MARGIN)
        if text_band:
            good &= ~((sy > text_band[0]) & (sy < text_band[1]))
        for x0, x1, y0, y1 in rects:
            good &= ~((sx >= x0) & (sx <= x1) & (sy >= y0) & (sy <= y1))
        ok += int(good.sum())
        total += len(good)
    return ok / max(total, 1)


def key_cost(cfg: Mapping, roi, t_norm: float, box) -> float:
    """Distance (screen fractions) between the projected landmark line and the key silhouette's box (x0,x1,y0,y1)."""
    sx, sy, w = _project(cfg, t_norm, _line_points(roi))
    if (w <= 0).any():
        return 9.0
    x0, x1, y0, y1 = box
    return float(abs(sx.mean() - (x0 + x1) / 2) + abs(sy.min() - y0) + abs(min(sy.max(), 1.0) - y1))


# ----------------------------------------------------------------------------- camera candidates
def camera_candidates(cfg: Mapping, roi) -> list[tuple[str, dict, float]]:
    """[(label, merge patch, cost)]: single-parameter nudges inside ``BOUNDS``; cost ~ relative size of the move."""
    cam = cfg["camera"]
    out: list[tuple[str, dict, float]] = []
    lo, hi = BOUNDS["vfov_deg"]
    v = float(cam["vfov_deg"])
    for s in (0.9, 0.95, 1.05, 1.1, 1.2):
        nv = round(float(np.clip(v * s, lo, hi)), 1)
        if nv != v:
            out.append((f"vfov_deg {v:g}->{nv:g}", {"camera": {"vfov_deg": nv}}, abs(s - 1)))
    if "from" in cam and "distance_m" in cam["from"]:
        d = float(cam["from"]["distance_m"])
        for s in (0.8, 0.9, 1.1, 1.2):
            if BOUNDS["distance_scale"][0] <= s <= BOUNDS["distance_scale"][1]:
                out.append((f"from.distance_m {d:g}->{round(d * s):g}",
                            {"camera": {"from": {"distance_m": round(d * s)}}}, abs(s - 1)))
    h = float(cam.get("height_m", 0.0))
    if h > 0:
        for s in (1.1, 1.25, 1.5, 0.9):
            nh = round(h * s)
            if BOUNDS["height_scale"][0] <= s <= BOUNDS["height_scale"][1] and nh <= BOUNDS["height_max_m"]:
                out.append((f"height_m {h:g}->{nh:g}", {"camera": {"height_m": nh}}, abs(s - 1)))
    if "pitch_deg" in cam:
        p = float(cam["pitch_deg"])
        for dp in (-2.0, -1.0, 1.0, 2.0):
            np_ = round(p + dp, 1)
            if BOUNDS["pitch_deg"][0] <= np_ <= BOUNDS["pitch_deg"][1]:
                out.append((f"pitch_deg {p:g}->{np_:g}", {"camera": {"pitch_deg": np_}}, abs(dp) / 20))
    else:
        z = float((cam.get("look_at") or {}).get("z_m", 0.0))
        for f in (-0.2, -0.1, 0.1, 0.2, 0.35):
            nz = round(z + f * roi[2], 1)
            if roi[2] * BOUNDS["look_z_scale"][0] <= nz <= roi[2] * BOUNDS["look_z_scale"][1]:
                out.append((f"look_at.z_m {z:g}->{nz:g}", {"camera": {"look_at": {"z_m": nz}}}, abs(f)))
    yaw = float(cam.get("yaw_offset_deg", 0.0))
    for dy in (-2.0, -1.0, 1.0, 2.0):
        ny = round(yaw + dy, 1)
        if abs(ny) <= BOUNDS["yaw_deg"]:
            out.append((f"yaw_offset_deg {yaw:g}->{ny:g}", {"camera": {"yaw_offset_deg": ny}}, abs(dy) / 20))
    return out


def _apply(cfg: Mapping, patch: dict) -> dict:
    from src.agent.patch import merge_patch
    return merge_patch(dict(cfg), patch)


ALTERNATIVES = 3                 # alternatives listed per finding (camera: the top candidates by gain)


def best_camera_patch(cfg: Mapping, roi, score: Any, higher_is_better: bool = True,
                      collect: list | None = None) -> tuple[dict | None, str, float, float]:
    """Pick the candidate with the best ``score(cfg_candidate)``; returns (patch|None, label, before, after).
    ``collect`` (a list) receives up to ``ALTERNATIVES`` ``(patch, label, before, after)``: the candidates that pass
    the same gain threshold, best first (the first one is the returned patch)."""
    base = score(cfg)
    scored: list[tuple[float, str, dict, float]] = []
    for label, patch, cost in camera_candidates(cfg, roi):
        try:
            s = score(_apply(cfg, patch))
        except Exception:                                           # noqa: BLE001 - a candidate the camera rejects
            continue
        gain = (s - base) if higher_is_better else (base - s)
        scored.append((gain - 0.1 * cost, label, patch, s))
    if not scored:
        return None, "", base, base
    best = scored[0]
    for c in scored[1:]:
        if c[0] > best[0]:
            best = c
    gain = (best[3] - base) if higher_is_better else (base - best[3])
    need = MIN_GAIN if higher_is_better else MIN_GAIN * max(base, 0.1)
    if gain < need:
        return None, best[1], base, best[3]
    if collect is not None:
        for c in sorted(scored, key=lambda c: -c[0]):                # stable: ties keep the generation order
            g = (c[3] - base) if higher_is_better else (base - c[3])
            if g >= need:
                collect.append((copy.deepcopy(c[2]), c[1], base, c[3]))
            if len(collect) >= ALTERNATIVES:
                break
    return copy.deepcopy(best[2]), best[1], base, best[3]


# ----------------------------------------------------------------------------- text
def shift_text(text_mask: np.ndarray, avoid: np.ndarray, limit: float, top_bounds: tuple[int, int]) -> tuple[int | None, float, float]:
    """Smallest vertical shift (px, negative = up) of ``text_mask`` that brings the share of its pixels inside
    ``avoid`` to ``limit`` or below, keeping the text's bounding rows inside ``top_bounds`` (min top, max bottom).
    Returns (shift | None, share before, share after); None when the text is already clean or nothing helps."""
    rows = np.flatnonzero(text_mask.any(axis=1))
    if rows.size == 0 or not text_mask.any():
        return None, 0.0, 0.0
    n = float(text_mask.sum())
    h = text_mask.shape[0]

    def share(dy: int) -> float:
        m = np.zeros_like(text_mask)
        if dy >= 0:
            m[dy:] = text_mask[: h - dy]
        else:
            m[:dy] = text_mask[-dy:]
        return float((m & avoid).sum()) / n

    before = share(0)
    if before <= limit:
        return None, before, before
    lo, hi = top_bounds
    best = None
    for k in range(1, 400):
        for dy in (-k * SHIFT_STEP_PX, k * SHIFT_STEP_PX):
            if rows[0] + dy < lo or rows[-1] + dy > hi:
                continue
            s = share(dy)
            if s <= limit and (best is None or abs(dy) < abs(best[0])):
                best = (dy, s)
        if best is not None or k * SHIFT_STEP_PX > h:
            break
    return (best[0], before, best[1]) if best else (None, before, before)


# ----------------------------------------------------------------------------- the entry point
def annotate(findings: Sequence[Mapping], ctx: Mapping[str, Any]) -> list[dict]:
    """Copy of ``findings`` with ``suggestion`` and ``suggestion_note``.

    ``ctx``: ``cfg`` (resolved scene), ``frames_total``, ``fps``, ``ui`` (bool mask at output size or None), ``text``
    (sequence/callable of text masks at output size, or None), ``keys`` ([{id, t_s, mask}]), ``limits`` (key text
    overlap limit). Missing pieces degrade to ``None`` suggestions with a reason; this never raises.
    """
    out = []
    ctx = dict(ctx)
    ctx["_cache"] = {}
    for f in findings:
        f = dict(f)
        ctx["_alt_camera"], ctx["_alt_text"] = [], None
        try:
            patch, note = _suggest(f, ctx)
            if patch and "camera" in patch:
                patch, note, extra = _guard_camera(patch, note, ctx)
                f.update(extra)
        except Exception as e:                                       # noqa: BLE001 - evaluate must not fail on this
            patch, note = None, f"no suggestion: {type(e).__name__}: {e}"
        f["suggestion"], f["suggestion_note"] = patch, note
        try:
            f["alternatives"] = _alternatives(f, ctx)
        except Exception:                                            # noqa: BLE001 - the list is optional
            f["alternatives"] = [{"patch": patch, "note": note, "validated": bool(f.get("validated"))}] if patch else []
        out.append(f)
    return out


def _alternatives(f: Mapping, ctx: Mapping) -> list[dict]:
    """``[{patch, note, validated}]``, best first. ``suggestion`` (when present) is ``alternatives[0]``. ``validated`` is
    True only for a camera patch that passed ``proxy_check`` (and a render when asked); text patches are measured on the
    text masks, not proxy-checked, so they stay ``validated: False``."""
    out: list[dict] = []
    sug, note = f.get("suggestion"), f.get("suggestion_note", "")
    cams = ctx.get("_alt_camera") or []
    if cams:
        for patch, label, before, after in cams:
            if sug is not None and _same_patch(sug, patch):
                out.append({"patch": sug, "note": note, "validated": bool(f.get("validated"))})
                continue
            if any(_same_patch(r.get("patch", {}), patch) for r in ctx.get("rejected") or []):
                continue
            helps, pb, pa = proxy_check(patch, ctx)
            out.append({"patch": patch, "note": f"camera {label}: framing score {before:.2f} -> {after:.2f}"
                        + (f". Proxy check {pb:.3f} -> {pa:.3f} (not a render)" if helps is not None else ". Not proxy-checked"),
                        "validated": bool(helps)})
        if sug is not None and not any(_same_patch(sug, a["patch"]) for a in out):
            out.insert(0, {"patch": sug, "note": note, "validated": bool(f.get("validated"))})
    elif sug is not None:
        out.append({"patch": sug, "note": note, "validated": bool(f.get("validated"))})
    alt_text = ctx.get("_alt_text")
    if alt_text:
        for patch, scale, share in _font_options(ctx, *alt_text):
            if not any(_same_patch(patch, a["patch"]) for a in out):
                out.append({"patch": patch, "note": f"lines at {int(scale * 100)} % size: overlap -> {100 * share:.0f} % "
                            f"(measured on the text mask)", "validated": False})
    return out[:ALTERNATIVES + 1]


# ----------------------------------------------------------------------------- safe camera suggestions
def _same_patch(a: Mapping, b: Mapping) -> bool:
    import json
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def rejected_path(root) -> Any:
    from pathlib import Path
    return Path(root) / "evaluations" / REJECTED_FILE


def load_rejected(root, post_key: str) -> list[dict]:
    """Patches rejected for this post key: ``[{patch, reason, ...}]`` ([] when the file is absent or unreadable)."""
    import json
    try:
        data = json.loads(rejected_path(root).read_text())
        return list(data.get(str(post_key), []))
    except (OSError, ValueError, AttributeError):
        return []


def remember_rejected(root, post_key: str, patch: Mapping, reason: str, **info) -> None:
    import json
    path = rejected_path(root)
    try:
        data = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        data = {}
    items = data.setdefault(str(post_key), [])
    if not any(_same_patch(i.get("patch", {}), patch) for i in items):
        items.append({"patch": copy.deepcopy(dict(patch)), "reason": reason, **info})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def proxy_problem(ctx: Mapping):
    """The camera-fit ``Problem`` (hero + OSM mass vs the keys) for ``ctx``, cached in it; None when the scene has no
    hero mesh or no key to score against."""
    cache = ctx.get("_cache")
    if cache is not None and "problem" in cache:
        return cache["problem"]
    pb = None
    try:
        from src.agent import camera_fit as CF
        cfg = dict(ctx["cfg"])
        ids = [k["id"] for k in cfg.get("keys") or []]
        keys = [k for k in (key_spec(ctx, i) for i in ids) if k is not None]
        hero, _ = CF.build_hero(cfg)
        if hero is not None and keys:
            feats = ctx.get("features")
            if feats is None:
                try:
                    import json
                    from src.core.scene import paths
                    fp = paths().features
                    feats = json.loads(fp.read_text()) if fp.exists() else None
                except Exception:                                   # noqa: BLE001 - landmark-only proxy then
                    feats = None
            context, _ = CF.build_context(cfg, feats, hero) if feats else (None, "")
            pb = CF.Problem(cfg, keys, hero, context)
    except Exception:                                               # noqa: BLE001 - no proxy: not validated
        pb = None
    if cache is not None:
        cache["problem"] = pb
    return pb


def proxy_check(patch: Mapping, ctx: Mapping) -> tuple[bool | None, float, float]:
    """(helps | None when it cannot be scored, proxy before, proxy after) for a camera ``patch``."""
    if ctx.get("proxy_fn") is not None:                              # injected scorer (tests, other proxies)
        before, after = ctx["proxy_fn"](patch)
        return bool(after - before >= float(ctx.get("proxy_margin", PROXY_MARGIN))), float(before), float(after)
    pb = proxy_problem(ctx)
    if pb is None:
        return None, 0.0, 0.0
    from src.agent import camera_fit as CF
    before, after = CF.proxy_scores(pb, patch)
    return bool(after - before >= float(ctx.get("proxy_margin", PROXY_MARGIN))), float(before), float(after)


def _guard_camera(patch: dict, note: str, ctx: Mapping) -> tuple[dict | None, str, dict]:
    """Attach a camera patch only when the proxy says it helps and it was not rejected before; else park it."""
    for r in ctx.get("rejected") or []:
        if _same_patch(r.get("patch", {}), patch):
            return None, (f"{note}. NOT offered: this patch was rejected by a render check for this state "
                          f"({r.get('reason', 'no gain')})"), {"validated": False, "unvalidated_suggestion": patch}
    helps, before, after = proxy_check(patch, ctx)
    if helps:
        return patch, f"{note}. Proxy check {before:.3f} -> {after:.3f} (not a render)", \
            {"validated": True, "suggestion_validation": {"method": "proxy", "before": round(before, 4), "after": round(after, 4)}}
    why = ("the key/landmark proxy cannot be built (no hero mesh or key)" if helps is None else
           f"the key proxy does not improve ({before:.3f} -> {after:.3f}, margin {ctx.get('proxy_margin', PROXY_MARGIN):g})")
    return None, f"{note}. NOT validated, not suggested: {why}", \
        {"validated": False, "unvalidated_suggestion": patch,
         "suggestion_validation": {"method": "proxy", "before": round(before, 4), "after": round(after, 4)}}


def verify_by_render(findings: Sequence[Mapping], ctx: Mapping, score_fn: Any) -> list[dict]:
    """``--verify-suggestions``. ``score_fn(patches) -> [mean key IoU]`` renders the key frames for the start (``{}``)
    followed by each patch (``camera_fit.render_scores``). Keeps a camera suggestion only if its mean IoU rises by
    ``VERIFY_MIN_GAIN``; a rejected one is parked in ``unvalidated_suggestion`` and remembered (ctx ``root`` and
    ``post_key``). A render error or a busy GPU leaves the proxy-validated suggestions as they are, said in the note."""
    out = [dict(f) for f in findings]
    todo: list[dict] = []
    for f in out:
        p = f.get("suggestion")
        if isinstance(p, dict) and "camera" in p and not any(_same_patch(p, q) for q in todo):
            todo.append(p)
    todo = todo[:MAX_VERIFY_PATCHES]
    if not todo:
        return out
    err = "GPU busy"
    try:
        means = score_fn([{}, *todo])
    except Exception as e:                                          # noqa: BLE001 - never fail the evaluation
        means = None
        err = f"{type(e).__name__}: {e}"
    for f in out:
        p = f.get("suggestion")
        if not (isinstance(p, dict) and "camera" in p):
            continue
        idx = next((i for i, q in enumerate(todo) if _same_patch(p, q)), None)
        if idx is None:
            f["suggestion_note"] += ". Not render-verified (verification limit)"
            continue
        if means is None:
            f["suggestion_note"] += f". Not render-verified: {err}"
            continue
        before, after = float(means[0]), float(means[idx + 1])
        val = {"method": "render", "before": round(before, 3), "after": round(after, 3)}
        if after - before >= VERIFY_MIN_GAIN:
            f.update(validated=True, suggestion_validation=val)
            f["suggestion_note"] += f". Render-verified: mean key IoU {before:.3f} -> {after:.3f}"
        else:
            f.update(validated=False, unvalidated_suggestion=p, suggestion_validation=val, suggestion=None)
            for a in f.get("alternatives") or []:
                if a.get("patch") == p:
                    a["validated"] = False
            f["suggestion_note"] += f". REJECTED by render: mean key IoU {before:.3f} -> {after:.3f} (< +{VERIFY_MIN_GAIN})"
            if ctx.get("root") is not None and ctx.get("post_key"):
                remember_rejected(ctx["root"], ctx["post_key"], p, f"mean key IoU {before:.3f} -> {after:.3f}", **val)
    return out


def _times(f: Mapping, ctx: Mapping, count: int = 6) -> list[float]:
    a, b = f["evidence"]["frames"]
    n = float(ctx.get("frames_total") or 1)
    return [float(x) / n for x in np.linspace(a, b, min(count, max(b - a + 1, 1)))]


def _text_band(cfg: Mapping) -> tuple[float, float] | None:
    t, h = cfg.get("text") or {}, cfg["output"]["height"]
    return (t["block_top"] / h, t.get("safe_bottom", h) / h) if "block_top" in t else None


def _suggest(f: dict, ctx: Mapping) -> tuple[dict | None, str]:
    ev, comp = f["evidence"], f["component"]
    metric = ev.get("metric")
    cfg = ctx.get("cfg")
    if metric in ("dead_stretch", "motion", "hook", "event_perception"):
        return None, _timeline_note(f, ctx)
    if metric in ("focus_visible", "ui_overlap") and comp == "focus":
        return _focus_camera(f, ctx)
    if metric in ("key_iou", "key_hold_iou"):
        return _key_camera(f, ctx)
    if metric == "ui_overlap" and comp == "text":
        return _text_shift(f, ctx, avoid=ctx.get("ui"), limit=_ui_limit(ctx), what="the interface")
    if metric == "key_text_overlap":
        spec = key_spec(ctx, ev.get("key"))
        return _text_shift(f, ctx, avoid=_key_figure(spec, ev.get("polarity"), cfg), limit=float((ctx.get("limits") or {}).get("key_text_overlap_max", 0.05)),
                           what=f"the silhouette of {ev.get('key')}")
    why = {"focus_saliency": "the focus loses saliency: a look (grading) or camera question, no single safe patch",
           "loop_seam": "the loop seam depends on the drama rig and the layers, not on one value",
           "flicker": "temporal flicker comes from a layer or the post chain; find it with `cli frame`"}.get(
        metric, f"no safe data-derived patch for {comp}/{metric}")
    return None, why


def _ui_limit(ctx: Mapping) -> float:
    return float((ctx.get("limits") or {}).get("ui_overlap_max") or 0.0)


def _timeline_note(f: Mapping, ctx: Mapping) -> str:
    a, b = f["time_range_s"]
    mid = round((a + b) / 2, 2)
    kind = {"dead_stretch": "dead stretch", "motion": "no motion", "hook": "static opening",
            "event_perception": "event not perceived"}[f["evidence"]["metric"]]
    return (f"{kind} at {a:.1f}-{b:.1f} s: no safe patch; put an event or a camera kick inside it (about t_s {mid}) "
            f"in `timeline`, or raise the event's amplitude")


def _focus_camera(f, ctx):
    cfg = ctx.get("cfg")
    roi = landmark_roi(cfg) if cfg else None
    if roi is None:
        return None, "the landmark height is unknown (landmarks[].height_m or focus.height_m): no camera suggestion"
    times = _times(f, ctx)
    band, rects = _text_band(cfg), _rects(ctx.get("ui"))
    patch, label, before, after = best_camera_patch(cfg, roi, lambda c: framing_score(c, roi, times, band, rects),
                                                    collect=ctx.get("_alt_camera"))
    if patch is None:
        return None, (f"no camera nudge raises the landmark framing ({before:.2f}) by {MIN_GAIN}: the focus is likely "
                      f"covered by layers, not framed badly; try `cli layout <slug> --refine`")
    return patch, f"camera {label}: landmark framing {before:.2f} -> {after:.2f} (proxy: in frame, off text and UI)"


def _key_figure(spec, polarity, cfg):
    if not spec or spec.get("mask") is None:
        return None
    m = np.asarray(spec["mask"], bool)
    if polarity == "void":
        m = ~m
    if cfg:
        import cv2
        o = cfg["output"]
        m = cv2.resize(m.astype(np.uint8), (o["width"], o["height"]), interpolation=cv2.INTER_NEAREST) > 0
    return m


def _key_box(mask: np.ndarray):
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        return None
    h, w = mask.shape
    return (float(np.percentile(xs, 2)) / w, float(np.percentile(xs, 98)) / w,
            float(np.percentile(ys, 2)) / h, float(np.percentile(ys, 98)) / h)


def key_spec(ctx: Mapping, key_id: Any) -> dict | None:
    """The key ``{id, t_s, mask}``: from ``ctx['keys']`` or, when absent, loaded from the scene's own ``keys``
    (``src.scene.keys.load_key`` on ``<scene root>/<image>``; the root is ``ctx['root']`` or the active scene's)."""
    spec = next((k for k in ctx.get("keys", []) if str(k.get("id")) == str(key_id) and k.get("mask") is not None), None)
    if spec is not None:
        return dict(spec)
    cfg = ctx.get("cfg") or {}
    entry = next((k for k in cfg.get("keys") or [] if str(k.get("id")) == str(key_id)), None)
    if entry is None:
        return None
    try:
        from pathlib import Path
        from src.scene.keys import load_key
        root = ctx.get("root")
        if root is None:
            from src.core.scene import paths
            root = paths().root
        return {"id": entry["id"], "t_s": entry["t_s"], "mask": load_key(Path(root) / entry["image"])}
    except Exception:                                               # noqa: BLE001 - no scene context: no key
        return None


def _hero_reach(cfg: Mapping, patches: Sequence[dict], spec: Mapping, t_norm: float) -> float | None:
    """Best IoU the landmark's own silhouette (procgen mesh, as camera-fit sees it) reaches with the current camera
    or any of ``patches`` at the key; None when the landmark has no mesh or height to project."""
    from src.agent import camera_fit as CF
    hero, _ = CF.build_hero(dict(cfg))
    if hero is None:
        return None
    import cv2
    size = (CF.RASTER_W, int(round(CF.RASTER_W * cfg["output"]["height"] / cfg["output"]["width"])))
    key = cv2.resize(np.asarray(spec["mask"], np.uint8) * 255, size, interpolation=cv2.INTER_AREA) > 127
    best = 0.0
    for pa in [{}, *patches]:
        try:
            best = max(best, CF._iou(CF.silhouette(_apply(cfg, pa), hero, t_norm, size), key))
        except Exception:                                           # noqa: BLE001
            continue
    return best


UNREACHABLE_NOTE = ("the landmark alone cannot reach this key (best silhouette IoU {iou:.2f} < {lim:g}, as `cli camera-fit` "
                    "reports UNREACHABLE): no camera move fixes it. Options: add layers that make the shape "
                    "(smoke, crowds, drones: `cli layout`), another view (bearing/distance), or the real keys")


def _key_camera(f, ctx):
    cfg, ev = ctx.get("cfg"), f["evidence"]
    spec = key_spec(ctx, ev.get("key"))
    roi = landmark_roi(cfg) if cfg else None
    if spec is None or roi is None:
        why = "the key mask" if spec is None else "the landmark height (landmarks[].height_m, its preset or mesh)"
        return None, f"needs {why} to nudge the camera: none suggested"
    box = _key_box(_key_figure(spec, ev.get("polarity"), None))
    if box is None:
        return None, "the key silhouette is empty"
    t = float(spec["t_s"]) * float(ctx.get("fps", 30.0)) / float(ctx.get("frames_total") or 1)
    patch, label, before, after = best_camera_patch(cfg, roi, lambda c: key_cost(c, roi, t, box), higher_is_better=False,
                                                    collect=ctx.get("_alt_camera"))
    reach = None
    try:
        from src.agent.camera_fit import UNREACHABLE_IOU
        reach = _hero_reach(cfg, [c[1] for c in camera_candidates(cfg, roi)], spec, t)
    except Exception:                                               # noqa: BLE001 - the note is optional
        UNREACHABLE_IOU = 0.3
    unreachable = UNREACHABLE_NOTE.format(iou=reach, lim=UNREACHABLE_IOU) if reach is not None and reach < UNREACHABLE_IOU else ""
    if patch is None:
        base = (f"no camera nudge brings the landmark closer to the key silhouette (offset {before:.2f}); "
                f"the shape may need a different viewpoint (bearing) or a layer-made shape")
        return None, f"{unreachable}. {base}" if unreachable else base
    note = f"camera {label}: landmark-to-silhouette offset {before:.2f} -> {after:.2f} at t={spec['t_s']} s"
    return patch, f"{note}. WARNING: {unreachable}" if unreachable else note


MIN_FONT_PX = 40                  # smallest line size a suggestion may reach (legible at phone width)
FONT_SCALES = (0.9, 0.8, 0.7)


def _font_candidates(txt: Mapping) -> list[tuple[float, dict]]:
    """[(scale, text patch)]: every ``lineN.size`` scaled together and never taken below ``MIN_FONT_PX`` (a line
    already under it is left alone)."""
    sizes = {k: v["size"] for k, v in txt.items() if k.startswith("line") and isinstance(v, Mapping) and isinstance(v.get("size"), (int, float))}
    out = []
    for sc in FONT_SCALES:
        patch = {k: {"size": max(int(round(v * sc)), min(int(v), MIN_FONT_PX))} for k, v in sizes.items()}
        if any(patch[k]["size"] != int(v) for k, v in sizes.items()):
            out.append((sc, patch))
    return out


def _text_shift(f, ctx, avoid, limit, what):
    cfg, tm = ctx.get("cfg"), ctx.get("text")
    txt = (cfg or {}).get("text") or {}
    if avoid is None or tm is None or "block_top" not in txt:
        return None, f"needs the text masks, {what} and text.block_top: none suggested"
    a, b = f["evidence"]["frames"]
    mid = (a + b) // 2
    m = tm(mid) if callable(tm) else tm[min(mid, len(tm) - 1)]
    if m is None:
        return None, "the statement is not visible at this frame: nothing to move"
    m = np.asarray(m, bool)
    if m.shape != avoid.shape:
        import cv2
        avoid = cv2.resize(avoid.astype(np.uint8), (m.shape[1], m.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
    lo, hi = int(txt.get("safe_top", 0)), int(txt.get("safe_bottom", m.shape[0]))
    if isinstance(ctx, dict):
        ctx["_alt_text"] = (cfg, txt, avoid, limit, mid, (lo, hi))
    dy, before, after = shift_text(m, avoid, limit, (lo, hi))
    if dy is None:
        if before <= limit:
            return None, f"the text already clears {what} at this frame ({100 * before:.0f} % overlap)"
        shorter = _smaller_text(ctx, cfg, txt, avoid, limit, mid, (lo, hi))
        if shorter is not None:
            patch, scale, share = shorter
            return patch, (f"moving text.block_top cannot clear {what} ({100 * before:.0f} % overlap); lines at "
                           f"{int(scale * 100)} % size{' and a block shift' if 'block_top' in patch['text'] else ''}: "
                           f"overlap {100 * before:.0f} % -> {100 * share:.0f} %")
        return None, (f"no shift of the text block inside safe_top..safe_bottom ({lo}-{hi} px) clears {what} "
                      f"({100 * before:.0f} % overlap) and no safe font reduction (not below {MIN_FONT_PX} px) does: "
                      f"shorten the lines in translations.json or move the shape")
    return ({"text": {"block_top": int(txt["block_top"] + dy)}},
            f"text.block_top {txt['block_top']}->{int(txt['block_top'] + dy)} ({dy:+d} px): overlap with {what} "
            f"{100 * before:.0f} % -> {100 * after:.0f} %")


def _smaller_text(ctx, cfg, txt, avoid, limit, frame, bounds):
    """First of ``FONT_SCALES`` (alone or with a block shift) whose re-rendered text clears ``avoid``; needs
    ``ctx['text_for'](cfg, frame)``. Returns (text patch, scale, share) or None."""
    text_for = ctx.get("text_for")
    if text_for is None:
        return None
    for scale, lines in _font_candidates(txt):
        try:
            m = text_for(_apply(cfg, {"text": lines}), frame)
        except Exception:                                           # noqa: BLE001 - a candidate that does not render
            continue
        if m is None or not np.asarray(m).any():
            continue
        m = np.asarray(m, bool)
        n = float(m.sum())
        if float((m & avoid).sum()) / n <= limit:
            return {"text": lines}, scale, float((m & avoid).sum()) / n
        dy, _, share = shift_text(m, avoid, limit, bounds)
        if dy is not None:
            return {"text": {**lines, "block_top": int(txt["block_top"] + dy)}}, scale, share
    return None


def _font_options(ctx, cfg, txt, avoid, limit, frame, bounds) -> list[tuple[dict, float, float]]:
    """Every candidate scaling of the text lines that clears ``avoid`` (alone or with a block shift), as
    ``(text patch, scale, share)``; needs ``ctx['text_for']`` (else empty)."""
    text_for = ctx.get("text_for")
    out = []
    if text_for is None:
        return out
    for scale, lines in _font_candidates(txt):
        try:
            m = text_for(_apply(cfg, {"text": lines}), frame)
        except Exception:                                           # noqa: BLE001
            continue
        if m is None or not np.asarray(m).any():
            continue
        m = np.asarray(m, bool)
        share = float((m & avoid).sum()) / float(m.sum())
        if share <= limit:
            out.append(({"text": lines}, scale, share))
            continue
        dy, _, sh = shift_text(m, avoid, limit, bounds)
        if dy is not None:
            out.append(({"text": {**lines, "block_top": int(txt["block_top"] + dy)}}, scale, sh))
    return out


def distinction_alternatives(finding: Mapping, cfg: Mapping) -> list[dict]:
    """``[{patch, note, validated: False}]`` for a C10 ``distinction`` finding: the proposed plane recipe, and the look
    and atmosphere (``extends`` entries). Not proxy-checked (the distance is only known after a new render)."""
    alt = (finding.get("evidence") or {}).get("alternative") or {}
    out: list[dict] = []
    if alt.get("recipe") and alt.get("recipe_plane"):
        out.append({"patch": {"planes": {str(alt["recipe_plane"]): {"recipe": alt["recipe"]}}},
                    "note": f"add plane recipe '{alt['recipe']}' (plane {alt['recipe_plane']}), far from the nearest scene",
                    "validated": False})
    ext = cfg.get("extends")
    if isinstance(ext, list) and (alt.get("look") or alt.get("atmosphere")):
        new = list(ext)
        notes = []
        if alt.get("look"):
            i = next((j for j, e in enumerate(new) if str(e).startswith("looks/")), None)
            if i is not None:
                new[i] = f"looks/{alt['look']}"
                notes.append(f"look '{alt['look']}'")
        if alt.get("atmosphere"):
            i = next((j for j, e in enumerate(new) if str(e).startswith("atmospheres/")), None)
            if i is not None:
                new[i] = f"atmospheres/{alt['atmosphere']}"
            else:
                new.insert(len(new) - 1 if new else 0, f"atmospheres/{alt['atmosphere']}")
            notes.append(f"atmosphere '{alt['atmosphere']}'")
        if notes and new != ext:
            out.append({"patch": {"extends": new}, "note": "pair " + " with ".join(notes), "validated": False})
    return out
