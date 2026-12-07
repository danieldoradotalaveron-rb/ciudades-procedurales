"""Localised findings over a rendered sequence (``cli evaluate``).

The core, :func:`evaluate_sequence`, takes plain inputs and needs neither a scene nor a GPU:

    frames_dir      directory of equal-sized PNG frames, f0000.png ... (the ``post`` stage)
    fps, events     the timeline (events with a numeric ``t_s``)
    keys            [{"id", "t_s", "image" | "mask", "polarity"?}] - the three silhouette keys (S1)
    focus, text     per-frame masks (``(N, H, W)``) or one static ``(H, W)``, at any resolution
    ui              one static ``(H, W)`` interface mask (see :func:`ui_mask`)

It runs ``src.metrics.evaluate`` (curves, flicker, focus, contrast, loop seam, UI overlap), the S1 key metric and the
T8 temporal metrics (event perception, hook, dead stretches), merges their findings into the PLAN.md format and
recomputes ``requires`` from the stage graph (:func:`requires_for`), so every finding says what fixing it costs.
Everything is measured on a copy of the frames reduced to ``EVAL_WIDTH`` px wide (the viewer's phone is the target).

:func:`evaluate_scene` wires the core to a scene: post frames and manifest, AOV-based focus mask, text mask, the
``presets/deliver`` interface mask, the previous version for the A/B sheet; it writes
``scenes/<slug>/evaluations/<post_key>.json`` plus the sheets.

Calibration: see ``src/agent/README.md``.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

EVAL_WIDTH = 360
SEVERITY_ORDER = {"alta": 0, "media": 1, "baja": 2}
PRESETS_DELIVER = Path(__file__).resolve().parents[2] / "presets" / "deliver"
DEFAULT_UI_MASK = "instagram_reels_mask"

# Thresholds of this layer. They override src.metrics.core.DEFAULT_THRESHOLDS; see src/agent/README.md for the
# calibration. ``event_change_min`` / ``opening_motion_min`` are disabled in the core because the temporal metrics
# (event_perception, hook) judge the same things with before/after windows.
THRESHOLDS: dict[str, float | int | None] = {
    "event_change_min": None,
    "opening_motion_min": None,
    "motion_min": 0.0002,         # mean optical-flow px / diagonal; dark, slow scenes sit at 0.0003-0.003
    "min_run_frames": 6,          # a run shorter than 0.2 s at 30 fps is not a finding
}

# component -> scene block that owns it. Components not listed are render-side (camera, smoke, layers...).
COMPONENT_BLOCK = {"grading": "grading", "post": "pixel_art", "text": "text"}
STAGE_ORDER = ("render", "post", "loops", "encode")


# ----------------------------------------------------------------------------- requires from the stage graph
def first_stage(component: str) -> str:
    """The earliest stage a change to ``component`` invalidates (src/pipeline/graph.py rules)."""
    from src.pipeline import graph
    block = COMPONENT_BLOCK.get(component, component)
    if block in graph.TEXT_BLOCKS:
        return "loops"
    if block in graph.LOOK_BLOCKS:
        return "post"
    return "render"


def requires_for(component: str, start: int, end: int, audio: bool = False) -> list[str]:
    """['render:240-315', 'post', 'loops', 'encode'] for a finding on frames start..end."""
    first = first_stage(component)
    out = []
    for stage in STAGE_ORDER[STAGE_ORDER.index(first):]:
        out.append(f"render:{start}-{end}" if stage == "render" and start != end else
                   f"render:{start}" if stage == "render" else stage)
    if audio and first == "render":
        out.append("audio")
    return out


# ----------------------------------------------------------------------------- inputs
def ui_mask(name: str | Path, shape: tuple[int, int]) -> np.ndarray:
    """bool (H, W): where the delivery interface may cover the picture, from presets/deliver/<name>.json
    (normalised top-left rectangles) or, if it has none, its sibling PNG (white = covered)."""
    path = Path(name)
    if not path.suffix:
        path = PRESETS_DELIVER / f"{name}.json"
    data = json.loads(path.read_text())
    h, w = shape
    mask = np.zeros(shape, bool)
    for r in data.get("rectangles", []):
        x0, x1 = int(round(r["x"] * w)), int(round((r["x"] + r["width"]) * w))
        y0, y1 = int(round(r["y"] * h)), int(round((r["y"] + r["height"]) * h))
        mask[y0:y1, x0:x1] = True
    if not data.get("rectangles"):
        from PIL import Image
        png = path.with_suffix(".png")
        if png.exists():
            im = Image.open(png).convert("L").resize((w, h))
            mask = np.asarray(im) > 127
    return mask


def contiguous_frames(frames_dir: Path) -> list[Path]:
    """f0000..f(k-1) as present on disk: the longest prefix without gaps, so index == frame number."""
    found = {}
    for p in Path(frames_dir).iterdir():
        m = re.fullmatch(r"f(\d+)\.png", p.name)
        if m:
            found[int(m.group(1))] = p
    out = []
    while len(out) in found:
        out.append(found[len(out)])
    return out


def present_frames(frames_dir: Path) -> dict[int, Path]:
    """{frame number: file} for every ``fNNNN.png`` on disk, gaps allowed."""
    out = {}
    for p in Path(frames_dir).iterdir():
        m = re.fullmatch(r"f(\d+)\.png", p.name)
        if m:
            out[int(m.group(1))] = p
    return out


def _resize(a: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    import cv2
    return cv2.resize(np.asarray(a, np.float32), (size[1], size[0]), interpolation=cv2.INTER_AREA)


def _shrink_frames(files: Sequence[Path], out_dir: Path, width: int) -> tuple[int, int]:
    import cv2
    shape = (0, 0)
    for p in files:
        im = cv2.imread(str(p), cv2.IMREAD_COLOR)
        h = max(1, int(round(im.shape[0] * width / im.shape[1])))
        small = cv2.resize(im, (width, h), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out_dir / p.name), small)
        shape = (h, width)
    return shape


def _masks_at(value: Any, n: int, shape: tuple[int, int]) -> np.ndarray | None:
    """(n, H, W) float32 at ``shape`` from a static (h, w) array, a (n, h, w) array or a sequence of those."""
    if value is None:
        return None
    if callable(value):
        value = [value(i) for i in range(n)]
    if isinstance(value, np.ndarray) and value.ndim == 2:
        return np.repeat(_resize(value, shape)[None], n, axis=0)
    arr = list(value)
    if len(arr) < n:
        raise ValueError(f"mask has {len(arr)} frames, the sequence {n}")
    return np.stack([_resize(arr[i], shape) for i in range(n)])


# ----------------------------------------------------------------------------- the core
def _round(obj: Any, nd: int = 4) -> Any:
    if isinstance(obj, float):
        return round(obj, nd)
    if isinstance(obj, np.generic):
        return _round(obj.item(), nd)
    if isinstance(obj, Mapping):
        return {k: _round(v, nd) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round(v, nd) for v in obj]
    return obj


def evaluate_sequence(
    frames_dir: str | Path,
    *,
    fps: float = 30.0,
    events: Sequence[Mapping[str, Any]] = (),
    keys: Sequence[Mapping[str, Any]] = (),
    focus: Any = None,
    text: Any = None,
    ui: np.ndarray | None = None,
    thresholds: Mapping[str, float | int | None] | None = None,
    complete: bool = True,
    work_dir: str | Path | None = None,
    eval_width: int = EVAL_WIDTH,
    audio_events: bool = True,
) -> dict[str, Any]:
    """Curves and localised findings for the frames in ``frames_dir`` (see the module docstring).

    ``complete`` says the frames are the whole loop; when False the loop seam is not judged. ``work_dir`` keeps the
    reduced copy of the frames (used by the sheets); it is a temporary directory otherwise. The result carries
    ``frames_dir_small`` only when ``work_dir`` is given.
    """
    from src.metrics import evaluate as metrics_evaluate
    from src.metrics.core import load_frames
    from src.metrics.silhouette import evaluate_keys
    from src.metrics.temporal import temporal_report

    files = contiguous_frames(Path(frames_dir))
    if len(files) < 2:
        raise ValueError(f"{frames_dir}: need at least 2 contiguous frames f0000.png, f0001.png, ...")
    n = len(files)
    tmp = None
    if work_dir is None:
        tmp = tempfile.TemporaryDirectory(prefix="pac-eval-")
        small_dir = Path(tmp.name)
    else:
        small_dir = Path(work_dir)
        small_dir.mkdir(parents=True, exist_ok=True)
    try:
        shape = _shrink_frames(files, small_dir, eval_width)
        focus_m, text_m = _masks_at(focus, n, shape), _masks_at(text, n, shape)
        masks: dict[str, Any] = {}
        if focus_m is not None:
            masks["focus"] = focus_m
        if text_m is not None:
            masks["text"] = text_m
        if ui is not None:
            masks["ui"] = _resize(ui, shape) >= 0.5
        timed = [dict(e) for e in events if isinstance(e.get("t_s"), (int, float)) and not isinstance(e.get("t_s"), bool)]

        limits = {**THRESHOLDS, **(thresholds or {})}
        if not complete:
            limits["loop_seam_max"] = None
        # the reduced copy holds exactly the frames we measure
        core = metrics_evaluate(small_dir, masks=masks or None, timeline={"fps": fps, "events": timed}, thresholds=limits)
        findings = list(core["findings"])
        _, frames = load_frames(small_dir)
        motion = np.array(core["curves"]["motion_energy"], dtype=np.float64)
        motion[0] = motion[1]                 # as temporal's own curve: no predecessor for frame 0
        temporal = temporal_report(frames, fps, timed, motion=motion, luma=np.array(core["curves"]["luminance"]))
        del frames
        # the absolute "no motion" finding already covers a dead stretch it overlaps
        still = [f["evidence"]["frames"] for f in findings if f["evidence"]["metric"] == "motion"]
        findings += [f for f in temporal["findings"]
                     if not (f["evidence"]["metric"] == "dead_stretch"
                             and any(a <= f["evidence"]["frames"][1] and f["evidence"]["frames"][0] <= b for a, b in still))]

        key_rows: list[dict[str, Any]] = []
        for spec in keys:
            if float(spec["t_s"]) * fps > n - 1 + 0.5:
                continue                      # the key lies beyond the frames we have
            f = int(np.clip(round(float(spec["t_s"]) * fps), 0, n - 1))
            rep = evaluate_keys(small_dir, [spec], fps, text_mask=text_m[f] if text_m is not None else None)
            key_rows += rep["keys"]
            findings += rep["findings"]

        out_findings = [_normalise(f, audio_events) for f in findings]
        out_findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 3), f["evidence"]["frames"][0], f["component"]))
        curves = dict(core["curves"])
        curves["oklab_histogram"] = _round(curves["oklab_histogram"], 3)
        result = {
            "fps": fps, "frames": n, "complete": bool(complete), "eval_width": eval_width,
            "curves": _round(curves),
            "findings": out_findings,
            "keys": _round(key_rows),
            "events": _round(temporal["events"]),
            "hook": _round(temporal["hook"]),
            "dead_stretches": _round(temporal["dead_stretches"]),
            "summary": summarise(out_findings),
            "thresholds": {k: v for k, v in {**_core_defaults(), **limits}.items()},
        }
        if work_dir is not None:
            result["frames_dir_small"] = str(small_dir)
        return result
    finally:
        if tmp is not None:
            tmp.cleanup()


def evaluate_keys_only(frames_dir: str | Path, *, keys: Sequence[Mapping[str, Any]], fps: float, n_total: int,
                       text_at: Any = None, thresholds: Mapping[str, float | int | None] | None = None,
                       audio_events: bool = True, polarity: str | None = None) -> dict[str, Any]:
    """Key IoU and its findings over the frames around each key time (+-0.3 s), for a sequence with gaps.

    The frames needed are those of :func:`src.agent.key_window.frames_for_keys`; the ones present are used. Checks that
    need the whole sequence (curves, loop seam, dead stretches, hook, event perception) are not run, and the result
    is marked ``partial``.
    """
    import cv2
    from src.agent.key_window import score_keys
    from src.metrics.silhouette import KEY_THRESHOLDS

    present = present_frames(Path(frames_dir))
    cache: dict[int, np.ndarray | None] = {}

    def get(i: int) -> np.ndarray | None:
        if i not in cache:
            im = cv2.imread(str(present[i]), cv2.IMREAD_COLOR) if i in present else None
            cache[i] = None if im is None else cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
        return cache[i]

    limits = {**KEY_THRESHOLDS, **{k: v for k, v in (thresholds or {}).items() if k in KEY_THRESHOLDS and v is not None}}
    rep = score_keys(get, keys, fps, n_total, limits, text_at=text_at, polarity=polarity)
    out_findings = [_normalise(f, audio_events) for f in rep["findings"]]
    notes = [f"partial: key windows only ({len(present)} frames present of {n_total}); curves, loop seam, dead stretches, "
             f"hook and event perception not judged"]
    if rep["missing"]:
        notes.append("no frame at the key time for: " + ", ".join(rep["missing"]))
    short = [r["id"] for r in rep["keys"] if r["window_measured"] < r["window_size"]]
    if short:
        notes.append("window only partly measured (hold IoU on the frames present) for: " + ", ".join(short))
    return {"mode": "keys_only", "fps": fps, "frames": len(present), "frames_total": n_total, "complete": False,
            "partial": True, "keys": _round(rep["keys"]), "findings": out_findings,
            "missing_keys": rep["missing"], "summary": summarise(out_findings), "notes": notes,
            "thresholds": dict(limits)}


def _core_defaults() -> dict:
    from src.metrics.core import DEFAULT_THRESHOLDS
    return dict(DEFAULT_THRESHOLDS)


def _normalise(f: Mapping[str, Any], audio_events: bool) -> dict[str, Any]:
    """PLAN.md format with ``requires`` from the stage graph, whatever the metric wrote."""
    f = dict(f)
    ev = dict(f.get("evidence", {}))
    frames = [int(x) for x in ev["frames"]]
    ev["frames"] = frames
    f["evidence"] = ev
    start, end = frames
    comp = f["component"]
    if ev.get("metric") == "loop_seam":
        f["requires"] = [f"render:{start},0", "post", "loops", "encode"]
    else:
        f["requires"] = requires_for(comp, start, end, audio=audio_events and comp == "timeline")
    return _round(f)


def summarise(findings: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    counts = {"alta": 0, "media": 0, "baja": 0}
    for f in findings:
        counts[f["severity"]] = counts.get(f["severity"], 0) + 1
    return {"findings": len(findings), "by_severity": counts}


# ----------------------------------------------------------------------------- sheets
def sheet_frames(result: Mapping[str, Any], limit: int = 8) -> list[int]:
    """Frames for the A/B sheet: the key frames, then the start of the most severe findings."""
    picks = [int(r["frame"]) for r in result.get("keys", [])]
    for f in result["findings"]:
        picks.append(int(f["evidence"]["frames"][0]))
    out: list[int] = []
    for p in picks:
        if p not in out and p < result["frames"]:
            out.append(p)
        if len(out) >= limit:
            break
    return sorted(out)


# ----------------------------------------------------------------------------- scene wiring
def _focus_masks(cfg: dict, aov_dir: Path, n: int) -> list[np.ndarray] | None:
    """Per-frame focus mask from the cached AOVs; None unless every frame has one."""
    from src.pipeline.masks import focus_mask
    from src.rendering import aov
    files = [aov_dir / f"f{i:04d}.npz" for i in range(n)]
    if not all(f.exists() for f in files):
        return None
    return [focus_mask(aov.load(f), cfg)[0] for f in files]


def _text_masks(cfg: dict, n: int, fps: float, stride: int = 5, level: int = 8) -> list[np.ndarray]:
    """Per-frame mask of the statement's glyphs (and their halo): the text layer rendered on black, kept where a
    channel exceeds ``level``. ``src.pipeline.masks.text_mask`` keeps every pixel above 0, which on the real
    layer includes the whole soft scrim (about 10x the glyph area) and made the interface overlap meaningless, so
    the threshold is applied here (request to block A: ``text_mask(..., level=)``). The mask is rendered every
    ``stride`` frames and held between them (text changes slowly)."""
    from src.typography.multilingual import MultilingualTextLayer
    layer = MultilingualTextLayer(cfg)
    o = cfg["output"]
    blank = np.zeros((o["height"], o["width"], 3), np.uint8)
    out: list[np.ndarray] = []
    for i in range(n):
        if i % stride == 0:
            t = i / fps
            cur = layer.render(blank, t, loop_index=0).max(axis=-1) > level if layer.is_visible(t) \
                else np.zeros(blank.shape[:2], bool)
        out.append(cur)
    return out


def previous_post_dir(p, manifest: Mapping[str, Any], post_key: str) -> tuple[str, Path] | None:
    """(version name, post dir) of the latest version whose post differs from the current one and is on disk."""
    from src.pipeline.graph import stage_dirs
    for v in reversed(manifest.get("versions", [])):
        keys = v.get("keys", {})
        if keys.get("post") and keys["post"] != post_key:
            d = stage_dirs(keys, p)["post"]
            if d.is_dir() and contiguous_frames(d):
                return v["version"], d
    return None


def _text_mask_at(cfg: dict, frame: int, fps: float, level: int = 8) -> np.ndarray | None:
    """Glyph mask of the statement at one frame (see :func:`_text_masks`); None if it is not visible."""
    from src.typography.multilingual import MultilingualTextLayer
    layer = MultilingualTextLayer(cfg)
    o = cfg["output"]
    t = frame / fps
    if not layer.is_visible(t):
        return None
    return layer.render(np.zeros((o["height"], o["width"], 3), np.uint8), t, loop_index=0).max(axis=-1) > level


def evaluate_scene_keys(slug: str | None = None, thresholds: Mapping | None = None, verify_suggestions: bool = False) -> dict[str, Any]:
    """``--keys-only``: key IoU on the post frames around each key time; writes evaluations/<post_key>_keys.json."""
    from src.agent import suggest
    from src.core.common import load_config
    from src.core.scene import paths, set_scene
    from src.metrics.silhouette import KEY_THRESHOLDS, load_key_mask
    from src.pipeline.graph import stage_dirs, stage_keys

    if slug:
        set_scene(slug)
    p, cfg = paths(), load_config()
    keys = stage_keys(cfg, p)
    post_dir = stage_dirs(keys, p)["post"]
    if not post_dir.is_dir() or not present_frames(post_dir):
        raise SystemExit(f"evaluate: no post frames for key {keys['post']} in {post_dir}; render and post the key windows "
                         f"first (`cli evaluate --keys-only --list-frames` says which)")
    n_total, fps = int(cfg["output"]["frames"]), float(cfg["output"]["fps"])
    key_specs = [{"id": k["id"], "t_s": k["t_s"], "image": p.root / k["image"], **({"polarity": k["polarity"]} if "polarity" in k else {})}
                 for k in cfg.get("keys") or []]
    if not key_specs:
        raise SystemExit("evaluate: the scene declares no keys; nothing to measure in --keys-only mode")
    thr = {**(cfg.get("evaluate", {}).get("thresholds", {})), **(thresholds or {})}
    texts: dict[int, np.ndarray | None] = {}

    def text_at(i: int):
        if i not in texts:
            texts[i] = _text_mask_at(cfg, i, fps)
        return texts[i]

    res = evaluate_keys_only(post_dir, keys=key_specs, fps=fps, n_total=n_total, text_at=text_at, thresholds=thr or None)
    mk = [{"id": k["id"], "t_s": k["t_s"], "mask": load_key_mask(k["image"])} for k in key_specs if Path(k["image"]).exists()]
    try:
        sctx = {"cfg": cfg, "frames_total": n_total, "fps": fps, "ui": None, "text": text_at, "keys": mk,
                "text_for": lambda c, i: _text_mask_at(c, i, fps), "root": p.root, "post_key": keys["post"],
                "rejected": suggest.load_rejected(p.root, keys["post"]),
                "limits": {**KEY_THRESHOLDS, **res["thresholds"]}}
        res["findings"] = suggest.annotate(res["findings"], sctx)
        if verify_suggestions:
            res["findings"] = _verify(res["findings"], sctx, p)
    except Exception as e:                                           # noqa: BLE001
        res["findings"] = [{**f, "suggestion": None, "alternatives": [], "suggestion_note": f"no suggestion: {type(e).__name__}: {e}"} for f in res["findings"]]
    res.update({"scene": p.slug, "post_key": keys["post"], "render_key": keys["render"], "stage_keys": keys})
    out_dir = p.root / "evaluations"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{keys['post']}_keys.json"
    out.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    res["path"] = out.relative_to(p.root).as_posix()
    return res


def keys_only_frames(slug: str | None = None, stride: int = 3) -> tuple[list[int], str]:
    """Frames a key-window evaluation needs for the scene, and their ``--frames`` spec."""
    from src.agent.key_window import frames_for_keys, spec_of
    from src.core.common import load_config
    from src.core.scene import set_scene
    if slug:
        set_scene(slug)
    cfg = load_config()
    frames = frames_for_keys(cfg.get("keys") or [], float(cfg["output"]["fps"]), int(cfg["output"]["frames"]), stride)
    return frames, spec_of(frames)


def post_is_gappy(post_dir: Path) -> bool:
    """True when frames exist but are not the gap-free prefix f0000..: a key-window render."""
    present = present_frames(post_dir) if post_dir.is_dir() else {}
    return bool(present) and (len(present) != len(contiguous_frames(post_dir)) or len(present) < 2)


def evaluate_scene(slug: str | None = None, ui_preset: str | None = DEFAULT_UI_MASK, thresholds: Mapping | None = None,
                   sheets: bool = True, keys_only: bool | None = None, verify_suggestions: bool = False,
                   distinction: bool | None = None, distinction_index: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Evaluate the current ``post`` frames of a scene and write scenes/<slug>/evaluations/<post_key>.json.

    ``keys_only`` None decides by itself: key-window mode when the post frames are not a contiguous prefix.
    ``distinction`` (C10): None = on only when the catalog holds another scene (then the report gains a ``distinction``
    section and at most one ``media`` finding); True = always; False = never. ``distinction_index`` injects the catalog."""
    from src.core.common import load_config
    from src.core.scene import paths, set_scene
    from src.metrics.ab_sheet import ab_sheet
    from src.metrics.silhouette_sheet import silhouette_sheet
    from src.pipeline.graph import stage_dirs, stage_keys
    from src.pipeline.run import read_manifest

    if slug:
        set_scene(slug)
    p, cfg = paths(), load_config()
    keys = stage_keys(cfg, p)
    dirs = stage_dirs(keys, p)
    post_dir = dirs["post"]
    if keys_only or (keys_only is None and post_is_gappy(post_dir)):
        return evaluate_scene_keys(thresholds=thresholds, verify_suggestions=verify_suggestions)
    files = contiguous_frames(post_dir) if post_dir.is_dir() else []
    if len(files) < 2:
        raise SystemExit(f"evaluate: no post frames for key {keys['post']} in {post_dir}; run `cli post` first")
    n_total, n = int(cfg["output"]["frames"]), len(files)
    fps = float(cfg["output"]["fps"])
    manifest = read_manifest(p)

    notes: list[str] = []
    focus = _focus_masks(cfg, dirs["render"], n)
    if focus is None:
        notes.append("focus: AOVs missing for some frames; focus findings skipped")
    text = _text_masks(cfg, n, fps)
    out_h, out_w = int(cfg["output"]["height"]), int(cfg["output"]["width"])
    ui = ui_mask(ui_preset, (out_h, out_w)) if ui_preset else None
    key_specs = [{"id": k["id"], "t_s": k["t_s"], "image": p.root / k["image"], **({"polarity": k["polarity"]} if "polarity" in k else {})}
                 for k in cfg.get("keys") or []]
    if not key_specs:
        notes.append("keys: the scene declares none; silhouette metric skipped")
    events = (cfg.get("timeline") or [])
    thr = {**(cfg.get("evaluate", {}).get("thresholds", {})), **(thresholds or {})}

    out_dir = p.root / "evaluations"
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="pac-eval-", dir=out_dir))
    try:
        res = evaluate_sequence(post_dir, fps=fps, events=events, keys=key_specs, focus=focus, text=text, ui=ui,
                                thresholds=thr or None, complete=(n == n_total), work_dir=work)
        small = Path(res.pop("frames_dir_small"))
        res["findings"] = _with_suggestions(res, cfg, n_total, fps, ui, text, key_specs, keys["post"], verify_suggestions)
        res.update({"scene": p.slug, "post_key": keys["post"], "render_key": keys["render"],
                    "stage_keys": keys, "frames_total": n_total, "ui_mask": ui_preset, "notes": notes,
                    "inputs": {"focus": focus is not None, "text": True, "ui": bool(ui_preset), "keys": len(key_specs)}})
        if n != n_total:
            res["notes"].append(f"partial: {n} of {n_total} frames; loop seam not judged")
        out = out_dir / f"{keys['post']}.json"
        res["sheets"] = {}
        if sheets and key_specs and res["keys"]:
            sil = out_dir / f"{keys['post']}_silhouettes.png"
            silhouette_sheet(small, [k for k in key_specs if float(k["t_s"]) * fps <= n - 1 + 0.5], fps, sil,
                             title=f"{p.slug} {keys['post']}", report={"keys": res["keys"], "findings": []})
            res["sheets"]["silhouettes"] = sil.relative_to(p.root).as_posix()
        res.update(_compare_with_previous(p, res, keys, sheets))
        _add_distinction(res, p, cfg, files, fps, distinction, distinction_index)
        out.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
        res["path"] = out.relative_to(p.root).as_posix()
        return res
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _add_distinction(res: dict, p, cfg: dict, files: Sequence[Path], fps: float, enabled: bool | None,
                     index: Sequence[Mapping[str, Any]] | None = None, threshold: float | None = None) -> None:
    """C10: compare this scene with the others under scenes/. Adds ``res["distinction"]`` and, when too close to one,
    a ``media``/``baja`` finding (never ``alta``, never blocks). Adds nothing when disabled or when no other scene exists
    (unless ``enabled`` is True: then a section saying why). Never raises."""
    if enabled is False:
        return
    try:
        from src.metrics import distinction as dn
        if index is None:
            index = dn.catalog_index(p.root.parent)
        others = [e for e in index if e["name"] != p.slug]
        if not others:
            if enabled:
                res["distinction"] = {"enabled": True, "skipped": "no other scene in the catalog", "compared": 0}
            return
        keyidx = [int(round(float(k["t_s"]) * fps)) for k in cfg.get("keys") or [] if "t_s" in k]
        picks = dn.pick_frames(len(files), keyidx)
        d = dn.descriptor([files[i] for i in picks], cfg)
        thr = dn.DEFAULT_THRESHOLD if threshold is None else threshold
        found = dn.findings(d, others, thr)
        res["distinction"] = {"enabled": True, "threshold": thr, "compared": len(others),
                              "nearest": dn.nearest(d, others, 3), "findings": len(found)}
        if found:
            from src.agent import suggest
            for f in found:
                f["alternatives"] = suggest.distinction_alternatives(f, cfg)
            res["findings"] = list(res["findings"]) + found
            res["summary"] = summarise(res["findings"])
    except Exception as e:                                   # the evaluation never fails because of this step
        res.setdefault("notes", []).append(f"distinction: skipped ({type(e).__name__}: {e})")


def _compare_with_previous(p, res: dict, keys: Mapping[str, str], sheets: bool) -> dict[str, Any]:
    """Compare this result with the previous version (counts, key IoU, motion) and, with ``sheets``, an A/B sheet at
    the key frames plus three evenly spaced ones. Writes evaluations/compare_<prev>_<cur>.json; never raises."""
    from src.agent import versions
    try:
        prev = versions.previous_version(p, keys["post"])
        if not prev:
            return {}
        cmp = versions.compare_versions(p, prev, None, current_eval=res, current_keys=keys, sheets=sheets)
        out: dict[str, Any] = {"compare": {"against": prev, "path": cmp["path"], "summary": versions.summary_of(cmp),
                                           "notes": cmp["notes"]}}
        if cmp.get("sheet"):
            out["sheets"] = {**res.get("sheets", {}), "ab": cmp["sheet"]}
            out["ab_against"] = prev
        return out
    except Exception as e:                                           # noqa: BLE001 - the evaluation itself must survive
        return {"compare": {"against": None, "notes": [f"comparison skipped: {type(e).__name__}: {e}"]}}


def _verify(findings, sctx: Mapping, p, free_fn=None) -> list[dict]:
    """``--verify-suggestions``: render the key frames before/after each camera suggestion (<= 3 frames per option)."""
    from src.agent import camera_fit as CF
    from src.agent import suggest
    raw = json.loads(p.scene_json.read_text())
    keys = CF.load_keys(sctx["cfg"], p.root)
    if not keys:
        return list(findings)
    return suggest.verify_by_render(findings, sctx, lambda patches: CF.render_scores(raw, sctx["cfg"], keys, patches, free_fn))


def _with_suggestions(res: Mapping[str, Any], cfg: dict, n_total: int, fps: float, ui, text, key_specs,
                      post_key: str | None = None, verify: bool = False) -> list[dict]:
    """The findings with ``suggestion`` / ``suggestion_note`` (src/agent/suggest.py); never fails the evaluation."""
    from src.agent import suggest
    from src.core.scene import paths
    from src.metrics.silhouette import KEY_THRESHOLDS, load_key_mask
    try:
        p = paths()
        keys = [{"id": k["id"], "t_s": k["t_s"], "mask": load_key_mask(k["image"])} for k in key_specs if Path(k["image"]).exists()]
        ctx = {"cfg": cfg, "frames_total": n_total, "fps": fps, "ui": ui, "text": text, "keys": keys,
               "text_for": lambda c, i: _text_mask_at(c, i, fps), "root": p.root, "post_key": post_key,
               "rejected": suggest.load_rejected(p.root, post_key) if post_key else [],
               "limits": {**KEY_THRESHOLDS, **res.get("thresholds", {})}}
        out = suggest.annotate(res["findings"], ctx)
        return _verify(out, ctx, p) if verify else out
    except Exception as e:                                           # noqa: BLE001
        return [{**f, "suggestion": None, "alternatives": [], "suggestion_note": f"no suggestion: {type(e).__name__}: {e}"} for f in res["findings"]]


def format_summary(res: Mapping[str, Any], top: int = 6) -> str:
    s = res["summary"]["by_severity"]
    mode = " [keys-only, partial]" if res.get("mode") == "keys_only" else ""
    lines = [f"[evaluate]{mode} {res['scene']} post {res['post_key']}: {res['frames']}/{res.get('frames_total', res['frames'])} frames, "
             f"{res['summary']['findings']} findings (alta {s['alta']}, media {s['media']}, baja {s['baja']})"]
    for k in res["keys"]:
        lines.append(f"  key {k['id']} t={k['t_s']:.1f}s IoU {k['iou']:.2f} (min +-0.3s {k['min_iou_window']:.2f})")
    for f in res["findings"][:top]:
        a, b = f["time_range_s"] or (None, None)
        span = "whole" if a is None else f"{a:.1f}-{b:.1f}s"
        lines.append(f"  [{f['severity']}] {span} {f['component']}: {f['finding']}  -> {' '.join(f['requires'])}")
        if f.get("suggestion_note"):
            lines.append(f"      suggestion: {f['suggestion_note']}")
    if len(res["findings"]) > top:
        lines.append(f"  ... {len(res['findings']) - top} more in {res.get('path')}")
    for note in res.get("notes", []):
        lines.append(f"  note: {note}")
    cmp = res.get("compare")
    if cmp and cmp.get("summary"):
        lines.append(cmp["summary"])
    elif cmp:
        lines += [f"  note: {n}" for n in cmp.get("notes", [])]
    lines.append(f"  -> {res.get('path')}")
    return "\n".join(lines)
