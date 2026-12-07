"""Camera and rhythm findings on the clay playblast, before paying for light and volumes (``cli playblast-eval``).

The playblast (``scenes/<slug>/previews/playblast.mp4``) is the whole loop in clay, 270 x 480, with an overlay drawn
by ``src.pipeline.preview``: the key outline in red around each key, the interface zones, a frame/time label and a
timeline bar. :func:`clean_frame` paints those away (inpainting) so the metrics see the clay only.

The core, :func:`evaluate_playblast`, takes plain inputs (a list of RGB frames or a decoder, fps, keys) and needs
neither a scene nor a GPU. It measures

    motion energy    mean optical flow / diagonal per frame (the camera's rhythm), with its dead stretches
    loop seam        last -> first frame luminance step against the typical step between frames
    hook             motion and contrast of the first second
    key IoU          the key silhouette against the clay (polarity auto: clay skies are darker than the buildings),
                     at the key frame and over its +-0.3 s window

and reports findings in the PLAN.md format (``requires`` start with ``playblast``, ``suggestion`` from
src/agent/suggest.py). Calibration and thresholds: src/agent/README.md.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from src.agent.evaluate import SEVERITY_ORDER, _round, requires_for, summarise
from src.agent.key_window import score_keys
from src.metrics.core import _finding, _runs, loop_seam, motion_energy

PB_UI_FILL = (90, 90, 120)          # colour of the interface zones in the overlay

# Thresholds of this evaluation (the clay differs from the final frames: no grade, no light, no layers).
THRESHOLDS: dict[str, float | int] = {
    "motion_min": 0.0003,           # mean flow / diagonal below which a frame counts as still
    "dead_min_s": 1.5,              # a still run at least this long is a dead stretch
    "hook_motion_min": 0.0003,
    "hook_contrast_min": 0.05,
    "loop_seam_max": 0.08,          # absolute luminance step at the join (as src.metrics)
    "loop_seam_ratio_max": 6.0,     # join step / median step between frames
    "key_iou_min": 0.45,            # clay has no light or atmosphere to carve the shape; see README
    "key_hold_iou_min": 0.35,
}
Decoder = Callable[[Path], tuple[Sequence[np.ndarray], float]]


# ----------------------------------------------------------------------------- decoding
def decode_video(path: str | Path) -> tuple[list[np.ndarray], float]:
    """(RGB frames, fps) of a video: OpenCV if it can open it, ``ffmpeg`` through a pipe otherwise."""
    path = Path(path)
    try:
        import cv2
        cap = cv2.VideoCapture(str(path))
        frames: list[np.ndarray] = []
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        while cap.isOpened():
            ok, im = cap.read()
            if not ok:
                break
            frames.append(cv2.cvtColor(im, cv2.COLOR_BGR2RGB))
        cap.release()
        if frames and fps > 0:
            return frames, fps
    except ImportError:
        pass
    return _decode_ffmpeg(path)


def _decode_ffmpeg(path: Path) -> tuple[list[np.ndarray], float]:
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,r_frame_rate", "-of", "json", str(path)], capture_output=True, text=True, check=True)
    st = json.loads(probe.stdout)["streams"][0]
    w, h = int(st["width"]), int(st["height"])
    num, _, den = st["r_frame_rate"].partition("/")
    fps = float(num) / float(den or 1)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    arr = np.frombuffer(raw, np.uint8)
    return list(arr[: len(arr) // (w * h * 3) * w * h * 3].reshape(-1, h, w, 3)), fps


def decode_frames_dir(path: str | Path, fps: float = 30.0) -> tuple[list[np.ndarray], float]:
    """(RGB frames, fps) of a directory of f0000.png ... (gap-free prefix)."""
    import cv2
    from src.agent.evaluate import contiguous_frames
    files = contiguous_frames(Path(path))
    return [cv2.cvtColor(cv2.imread(str(f), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB) for f in files], fps


# ----------------------------------------------------------------------------- the overlay
def ui_rects(preset: str | Path | None = "instagram_reels_mask") -> list[tuple[float, float, float, float]]:
    """Normalised (x0, y0, x1, y1) rectangles of a presets/deliver mask (the overlay outlines them)."""
    if not preset:
        return []
    from src.agent.evaluate import PRESETS_DELIVER
    path = Path(preset) if Path(preset).suffix else PRESETS_DELIVER / f"{preset}.json"
    if not path.exists():
        return []
    return [(r["x"], r["y"], r["x"] + r["width"], r["y"] + r["height"]) for r in json.loads(path.read_text()).get("rectangles", [])]


def overlay_mask(shape: tuple[int, int], rects: Sequence[tuple[float, float, float, float]] = ()) -> np.ndarray:
    """Static part of the overlay: frame label (top-left), timeline bar (bottom) and the outlines of the interface zones."""
    import cv2
    h, w = shape
    m = np.zeros(shape, np.uint8)
    m[: max(2, int(round(0.055 * h))), : int(round(0.4 * w))] = 1
    m[h - max(2, int(round(0.045 * h))):, :] = 1
    for x0, y0, x1, y1 in rects:
        cv2.rectangle(m, (int(x0 * w), int(y0 * h)), (min(w - 1, int(x1 * w) - 1), min(h - 1, int(y1 * h) - 1)), 1, 3)
    return m


def clean_frame(frame: np.ndarray, static: np.ndarray | None = None) -> np.ndarray:
    """RGB frame with the playblast overlay inpainted: red key outline and label text, plus the ``static`` mask."""
    import cv2
    f = np.asarray(frame, np.uint8)
    r, g, b = (f[..., i].astype(np.int16) for i in range(3))
    red = ((r > 150) & (r - g > 80) & (r - b > 80)).astype(np.uint8)
    if red.any():
        red = cv2.dilate(red, np.ones((3, 3), np.uint8))
    mask = red if static is None else (red | static)
    if not mask.any():
        return f
    return cv2.inpaint(f, mask, 3, cv2.INPAINT_TELEA)


# ----------------------------------------------------------------------------- metrics
def motion_curve(frames: Sequence[np.ndarray]) -> np.ndarray:
    """Mean optical-flow displacement / diagonal per frame; entry 0 repeats entry 1."""
    if len(frames) < 2:
        return np.zeros(len(frames))
    c = np.zeros(len(frames))
    for i in range(1, len(frames)):
        c[i] = motion_energy(frames[i - 1], frames[i])
    c[0] = c[1]
    return c


def _luma(f: np.ndarray) -> np.ndarray:
    a = np.asarray(f, np.float32) / 255.0
    return a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722


def seam_report(frames: Sequence[np.ndarray]) -> dict[str, float]:
    """Join step and the typical step between consecutive frames (mean abs luminance difference)."""
    seam = loop_seam(frames[-1], frames[0])
    steps = [float(np.mean(np.abs(_luma(frames[i]) - _luma(frames[i - 1])))) for i in range(1, len(frames))]
    med = float(np.median(steps)) if steps else 0.0
    return {"seam": seam, "median_step": med, "ratio": seam / max(med, 1e-4)}


def evaluate_playblast(
    frames: Sequence[np.ndarray] | None = None,
    *,
    video: str | Path | None = None,
    decoder: Decoder | None = None,
    fps: float | None = None,
    keys: Sequence[Mapping[str, Any]] = (),
    annotated: bool = True,
    rects: Sequence[tuple[float, float, float, float]] = (),
    thresholds: Mapping[str, float | int | None] | None = None,
    cfg: Mapping[str, Any] | None = None,
    polarity: str | None = "auto",
) -> dict[str, Any]:
    """Curves and findings of a clay playblast. Give ``frames`` (+ ``fps``) or ``video`` (+ optional ``decoder``).

    ``keys``: [{"id", "t_s", "image" | "mask"}]. ``annotated`` says the frames carry the playblast overlay (it is
    inpainted away). ``cfg`` (the resolved scene) feeds the camera suggestions; without it they are ``None``.
    """
    if frames is None:
        if video is None:
            raise ValueError("evaluate_playblast needs frames or a video")
        frames, dec_fps = (decoder or decode_video)(Path(video))
        fps = fps or dec_fps
    fps = float(fps or 30.0)
    frames = list(frames)
    if len(frames) < 2:
        raise ValueError("a playblast needs at least 2 frames")
    n = len(frames)
    lim = {**THRESHOLDS, **{k: v for k, v in (thresholds or {}).items() if v is not None}}
    if annotated:
        static = overlay_mask(frames[0].shape[:2], rects)
        clean = [clean_frame(f, static) for f in frames]
    else:
        clean = frames

    motion = motion_curve(clean)
    findings: list[dict[str, Any]] = []

    # dead stretches: runs of frames at or below motion_min, at least dead_min_s long
    low = [int(i) for i in np.flatnonzero(motion <= lim["motion_min"])]
    need = max(1, int(np.ceil(lim["dead_min_s"] * fps - 1e-9)))
    dead = [(a, b) for a, b in _runs(low, need)]
    for a, b in dead:
        findings.append(_finding(a, b, fps, "timeline",
                                 f"Tramo muerto en arcilla: la camara casi no se mueve ({(b - a + 1) / fps:.1f} s).",
                                 "alta" if (b - a + 1) / fps >= 2 * lim["dead_min_s"] else "media", "dead_stretch", [],
                                 {"motion_mean": float(np.mean(motion[a:b + 1])), "limit": lim["motion_min"]}))

    # hook
    count = min(n, max(1, int(round(fps))))
    h_motion = float(np.mean(motion[:count]))
    h_contrast = float(np.mean([np.std(_luma(clean[i])) for i in range(count)]))
    if h_motion < lim["hook_motion_min"] and h_contrast < lim["hook_contrast_min"]:
        findings.append(_finding(0, count - 1, fps, "timeline", "El arranque es estatico y de bajo contraste: no engancha.",
                                 "alta", "hook", [], {"motion": h_motion, "contrast": h_contrast}))

    # loop seam
    seam = seam_report(clean)
    if seam["seam"] > lim["loop_seam_max"] or seam["ratio"] > lim["loop_seam_ratio_max"]:
        sev = "alta" if seam["seam"] > 2 * lim["loop_seam_max"] else "media"
        findings.append(_finding(n - 1, n - 1, fps, "camera",
                                 f"Costura del bucle en arcilla: salto {seam['seam']:.3f} ({seam['ratio']:.1f}x el paso normal).",
                                 sev, "loop_seam", [], {k: float(v) for k, v in seam.items()}))

    # keys on clay
    key_rep = {"keys": [], "findings": [], "missing": []}
    if keys:
        key_limits = {k: lim[k] for k in ("key_iou_min", "key_hold_iou_min")}
        key_rep = score_keys(lambda i: clean[i] if 0 <= i < n else None, keys, fps, n, key_limits, polarity=polarity)
        findings += key_rep["findings"]

    findings = [_normalise(f) for f in findings]
    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 3), f["evidence"]["frames"][0], f["component"]))
    result = {
        "mode": "playblast", "fps": fps, "frames": n, "annotated": bool(annotated),
        "curves": {"motion_energy": _round([float(x) for x in motion])},
        "motion": _round({"mean": float(motion.mean()), "p5": float(np.percentile(motion, 5)),
                          "median": float(np.median(motion)), "p95": float(np.percentile(motion, 95)), "max": float(motion.max())}),
        "dead_stretches": [[round(a / fps, 3), round((b + 1) / fps, 3)] for a, b in dead],
        "loop_seam": _round(seam), "hook": _round({"motion": h_motion, "contrast": h_contrast}),
        "keys": _round(key_rep["keys"]), "missing_keys": key_rep["missing"],
        "findings": findings, "summary": summarise(findings), "thresholds": dict(lim),
        "notes": ["clay playblast: events, light, text and layers are not judged"],
    }
    if key_rep["missing"]:
        result["notes"].append("no frame at the key time for: " + ", ".join(key_rep["missing"]))
    if cfg is not None:
        result["findings"] = _with_suggestions(result, cfg, n, fps, keys)
    return result


def _normalise(f: Mapping[str, Any]) -> dict[str, Any]:
    """PLAN.md format; a fix to a clay finding is a camera change, so it starts by redoing the playblast."""
    f = dict(f)
    a, b = (int(x) for x in f["evidence"]["frames"])
    f["evidence"] = {**f["evidence"], "frames": [a, b]}
    if f["evidence"].get("metric") == "loop_seam":
        f["requires"] = ["playblast", f"render:{a},0", "post", "loops", "encode"]
    else:
        f["requires"] = ["playblast", *requires_for("camera", a, b)]
    return _round(f)


def _with_suggestions(res: Mapping[str, Any], cfg: Mapping, n: int, fps: float, keys: Sequence[Mapping]) -> list[dict]:
    from src.agent import suggest
    from src.metrics.silhouette import KEY_THRESHOLDS, load_key_mask
    try:
        ks = [{"id": k["id"], "t_s": k["t_s"], "mask": k["mask"] if k.get("mask") is not None else load_key_mask(k["image"])}
              for k in keys if k.get("mask") is not None or Path(k["image"]).exists()]
        ctx = {"cfg": cfg, "frames_total": n, "fps": fps, "ui": None, "text": None, "keys": ks,
               "limits": {**KEY_THRESHOLDS, **res["thresholds"]}}
        return suggest.annotate(res["findings"], ctx)
    except Exception as e:                                           # noqa: BLE001
        return [{**f, "suggestion": None, "suggestion_note": f"no suggestion: {type(e).__name__}: {e}"} for f in res["findings"]]


# ----------------------------------------------------------------------------- scene wiring
def playblast_hash(video: Path, key_specs: Sequence[Mapping[str, Any]]) -> str:
    """Hash of what the evaluation depends on: the video bytes and the keys (time, polarity, image bytes)."""
    h = hashlib.sha1(Path(video).read_bytes())
    for k in key_specs:
        h.update(f"{k['id']}@{k['t_s']}:{k.get('polarity', '')}".encode())
        if Path(k["image"]).exists():
            h.update(Path(k["image"]).read_bytes())
    return h.hexdigest()[:10]


def evaluate_scene_playblast(slug: str | None = None, thresholds: Mapping | None = None, decoder: Decoder | None = None,
                             force: bool = False) -> dict[str, Any]:
    """Evaluate scenes/<slug>/previews/playblast.mp4 and write evaluations/playblast_<hash>.json (cached by hash)."""
    from src.core.common import load_config
    from src.core.scene import paths, set_scene
    if slug:
        set_scene(slug)
    p, cfg = paths(), load_config()
    video = p.resolve("previews/playblast.mp4")
    if not video.exists():
        raise SystemExit(f"playblast-eval: {video} does not exist; run `cli playblast {p.slug}` first")
    key_specs = [{"id": k["id"], "t_s": k["t_s"], "image": p.root / k["image"],
                  **({"polarity": k["polarity"]} if k.get("polarity") in ("figure", "void") else {})} for k in cfg.get("keys") or []]
    key = playblast_hash(video, key_specs)
    out_dir = p.root / "evaluations"
    out = out_dir / f"playblast_{key}.json"
    if out.exists() and not force and not thresholds:
        res = json.loads(out.read_text())
        res.update(path=out.relative_to(p.root).as_posix(), cached=True)
        return res
    thr = {**(cfg.get("evaluate", {}).get("playblast_thresholds", {})), **(thresholds or {})}
    res = evaluate_playblast(video=video, decoder=decoder, keys=key_specs, rects=ui_rects(), thresholds=thr or None, cfg=cfg)
    res.update({"scene": p.slug, "playblast_key": key, "frames_total": int(cfg["output"]["frames"]), "video": video.name})
    if res["frames"] != res["frames_total"]:
        res["notes"].append(f"the playblast has {res['frames']} frames, the scene {res['frames_total']}: redo `cli playblast`")
    out_dir.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    res.update(path=out.relative_to(p.root).as_posix(), cached=False)
    return res


def format_summary(res: Mapping[str, Any], top: int = 8) -> str:
    s = res["summary"]["by_severity"]
    lines = [f"[playblast-eval] {res.get('scene', '?')} {res.get('playblast_key', '')}: {res['frames']} frames, "
             f"{res['summary']['findings']} findings (alta {s['alta']}, media {s['media']}, baja {s['baja']})",
             f"  motion median {res['motion']['median']:.5f} p5 {res['motion']['p5']:.5f}; loop seam {res['loop_seam']['seam']:.3f} "
             f"({res['loop_seam']['ratio']:.1f}x step); hook motion {res['hook']['motion']:.5f}"]
    for k in res["keys"]:
        lines.append(f"  key {k['id']} t={k['t_s']:.1f}s IoU {k['iou']:.2f} ({k['polarity_used']}, min +-0.3s {k['min_iou_window']:.2f})")
    for f in res["findings"][:top]:
        a, b = f["time_range_s"]
        lines.append(f"  [{f['severity']}] {a:.1f}-{b:.1f}s {f['component']}: {f['finding']}  -> {' '.join(f['requires'])}")
        if f.get("suggestion_note"):
            lines.append(f"      suggestion: {f['suggestion_note']}")
    if len(res["findings"]) > top:
        lines.append(f"  ... {len(res['findings']) - top} more in {res.get('path')}")
    for note in res.get("notes", []):
        lines.append(f"  note: {note}")
    lines.append(f"  -> {res.get('path')}")
    return "\n".join(lines)
