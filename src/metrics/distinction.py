"""Distinction metric (C10): how much does a scene look like one already made?

* :func:`descriptor` - a compact, JSON-friendly description of a scene from a few frames and, optionally, its config.
* :func:`distance` - a symmetric distance in [0, 1] (0 = identical) between two descriptors.
* :func:`catalog_index` / :func:`nearest` / :func:`findings` - the same against every scene under ``scenes/``.

Descriptor parts (``frames`` and ``config`` are each absent when there was no input for them):

``frames``
    colour       joint Oklab histogram (6 L x 4 a x 4 b bins, unit sum, flattened) + marginal histograms (16 bins) +
                 mean / std of L and of chroma.
    saliency     spectral-residual saliency: centre of mass (x, y in 0..1), spread (std x, y), 3x3 grid energy (unit sum).
    planes       4 horizontal row bands - sky (0-25 % of the height), far (25-50), mid (50-75), near (75-100) - each with
                 mean luminance and edge density; plus the share of the edge energy per band (unit sum).
``config``
    layers, landmarks, looks, atmospheres, events (types), event_times (type@3 s bucket), recipes (declared plane
    recipes), atmosphere numbers as quantised tokens - sets of strings; ``density``: declared counts per plane
    (detail groups, people, events) and ``plane_recipes``.
``vector``
    fixed length (:data:`VECTOR_LEN` = 125, see :func:`_vector`): frame statistics only, for quick
    comparisons and for a future model; :func:`distance` does not use it.

Distance (weights in :data:`WEIGHTS`, renormalised over the parts both descriptors have):

    colour 0.35   0.5 * (1 - histogram intersection of the joint histogram) + 0.5 * mean of the 1-D earth mover's
                  distances of L, a, b (scaled by :data:`EMD_SCALE`, clipped to 1)
    saliency 0.15 0.5 * half the L1 of the 3x3 grids + 0.5 * distance of (centre, spread) scaled to 1
    composition 0.20  half the L1 of the edge shares + luminance profile + densities (log-compressed) + recipe Jaccard
    config 0.30   mean of the Jaccard distances of the categorical groups where at least one side is non empty

Deterministic (no randomness, no clock) and symmetric.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .core import _luminance, _srgb_to_oklab, load_frames, spectral_residual_saliency  # noqa: F401 (load_frames re-exported)

VERSION = 1
WORK_WIDTH = 160                       # frames are reduced to this width before measuring
MAX_FRAMES = 12                        # key frames + evenly spaced ones, at most
EVEN_FRAMES = 6                        # evenly spaced frames added to the key frames
L_BINS, A_BINS, B_BINS, MARG_BINS = 6, 4, 4, 16
BANDS = ("sky", "far", "mid", "near")
GROUPS = ("layers", "landmarks", "looks", "atmospheres", "events", "event_times", "recipes", "atmosphere_q")
KNOWN_BLOCKS = ("fires", "smoke", "drones", "crowds", "armour", "dieselpunk", "rave", "weather", "hero_pass", "horizon",
                "ground", "press", "dust_motes")
WEIGHTS = {"colour": 0.35, "saliency": 0.15, "composition": 0.20, "config": 0.30}
EMD_SCALE = {"L": 0.25, "a": 0.08, "b": 0.08}      # an EMD of this size on a channel counts as "completely different"
DEFAULT_THRESHOLD = 0.12                           # see src/agent/README.md (calibration)
CACHE_DIR = Path.home() / ".cache" / "pac" / "distinction"
PLANE_IDS = ("xfg", "fg", "mid", "bg", "far")
ROOT = Path(__file__).resolve().parents[2]


# ----------------------------------------------------------------------------- frames
def _to_float(frame: Any) -> np.ndarray:
    if isinstance(frame, (str, Path)):
        return np.asarray(Image.open(frame).convert("RGB"), dtype=np.float32) / 255.0
    a = np.asarray(frame)
    if a.ndim == 2:
        a = np.repeat(a[..., None], 3, axis=-1)
    a = a[..., :3].astype(np.float32)
    if np.issubdtype(np.asarray(frame).dtype, np.integer) or float(a.max(initial=0.0)) > 1.0:
        a = a / 255.0
    return np.clip(a, 0.0, 1.0)


def _small(frame: Any) -> np.ndarray:
    a = _to_float(frame)
    h, w = a.shape[:2]
    if w > WORK_WIDTH:
        im = Image.fromarray((a * 255 + 0.5).astype(np.uint8)).resize((WORK_WIDTH, max(1, round(h * WORK_WIDTH / w))), Image.BILINEAR)
        a = np.asarray(im, dtype=np.float32) / 255.0
    return a


def pick_frames(n: int, key_frames: Sequence[int] | None = None) -> list[int]:
    """Indices to measure: the key frames, plus up to EVEN_FRAMES evenly spaced, at most MAX_FRAMES, sorted."""
    if n <= 0:
        return []
    keys = sorted({min(max(int(k), 0), n - 1) for k in (key_frames or [])})
    even = sorted({int(round(i * (n - 1) / max(EVEN_FRAMES - 1, 1))) for i in range(EVEN_FRAMES)}) if n > 1 else [0]
    picks = sorted(set(keys) | set(even))
    if len(picks) > MAX_FRAMES:                                   # keep every key first, thin the rest
        extra = [i for i in picks if i not in keys]
        room = max(MAX_FRAMES - len(keys), 0)
        thin = [extra[int(j * len(extra) / room)] for j in range(room)] if room else []
        picks = sorted(set(keys[:MAX_FRAMES]) | set(thin))
    return picks


def _frame_stats(a: np.ndarray) -> dict[str, Any]:
    lab = _srgb_to_oklab(a)
    L, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    chroma = np.hypot(A, B)
    joint, _ = np.histogramdd(np.stack([L.ravel(), A.ravel(), B.ravel()], axis=1), bins=(L_BINS, A_BINS, B_BINS),
                              range=((0, 1), (-0.2, 0.2), (-0.2, 0.2)))
    joint = joint / max(joint.sum(), 1.0)
    marg = {}
    for name, ch, rng in (("L", L, (0, 1)), ("a", A, (-0.2, 0.2)), ("b", B, (-0.2, 0.2))):
        h, _ = np.histogram(np.clip(ch, *rng), bins=MARG_BINS, range=rng)
        marg[name] = h / max(h.sum(), 1)
    sal = spectral_residual_saliency(a).astype(np.float64)
    h, w = sal.shape
    total = float(sal.sum())
    ys, xs = (np.arange(h) + 0.5) / h, (np.arange(w) + 0.5) / w
    if total > 0:
        py, px = sal.sum(1) / total, sal.sum(0) / total
        cy, cx = float((ys * py).sum()), float((xs * px).sum())
        sy, sx = math.sqrt(float(((ys - cy) ** 2 * py).sum())), math.sqrt(float(((xs - cx) ** 2 * px).sum()))
        grid = np.array([[sal[int(r * h / 3):int((r + 1) * h / 3), int(c * w / 3):int((c + 1) * w / 3)].sum() for c in range(3)]
                         for r in range(3)]) / total
    else:
        cx = cy = 0.5
        sx = sy = 0.0
        grid = np.full((3, 3), 1 / 9)
    lum = _luminance(a).astype(np.float64)
    gy, gx = np.abs(np.diff(lum, axis=0))[:, :-1], np.abs(np.diff(lum, axis=1))[:-1, :]
    edge = np.hypot(gy, gx)
    edge_mask = edge > 0.04
    hh = edge.shape[0]
    band_lum, band_edge = [], []
    for i in range(4):
        r0, r1 = int(i * hh / 4), int((i + 1) * hh / 4)
        band_lum.append(float(lum[int(i * lum.shape[0] / 4):int((i + 1) * lum.shape[0] / 4)].mean()))
        band_edge.append(float(edge_mask[r0:r1].mean()) if r1 > r0 else 0.0)
    return {"joint": joint.ravel(), "marg": marg, "L": (float(L.mean()), float(L.std())),
            "C": (float(chroma.mean()), float(chroma.std())), "sal": (cx, cy, sx, sy), "grid": grid.ravel(),
            "band_lum": band_lum, "band_edge": band_edge}


def _frames_part(frames: Sequence[Any], key_frames: Sequence[int] | None) -> dict[str, Any] | None:
    idx = pick_frames(len(frames), key_frames)
    if not idx:
        return None
    stats = [_frame_stats(_small(frames[i])) for i in idx]

    def mean(f):
        return np.mean([f(s) for s in stats], axis=0)

    edge = mean(lambda s: s["band_edge"])
    share = edge / edge.sum() if edge.sum() > 0 else np.full(4, 0.25)
    cx, cy, sx, sy = mean(lambda s: s["sal"])
    r = lambda v, nd=5: np.round(np.asarray(v, dtype=np.float64), nd).tolist()   # noqa: E731
    return {
        "n_frames": len(idx),
        "colour": {"joint": r(mean(lambda s: s["joint"])), "marginal": {k: r(mean(lambda s, k=k: s["marg"][k])) for k in ("L", "a", "b")},
                   "luma_mean": r(mean(lambda s: s["L"][0])), "luma_std": r(mean(lambda s: s["L"][1])),
                   "chroma_mean": r(mean(lambda s: s["C"][0])), "chroma_std": r(mean(lambda s: s["C"][1]))},
        "saliency": {"centre": r([cx, cy]), "spread": r([sx, sy]), "grid": r(mean(lambda s: s["grid"]))},
        "planes": {"bands": list(BANDS), "luma": r(mean(lambda s: s["band_lum"])), "edge_density": r(edge), "edge_share": r(share)},
    }


# ----------------------------------------------------------------------------- config
def _as_list(v: Any) -> list:
    return list(v) if isinstance(v, (list, tuple)) else ([] if v in (None, "") else [v])


def _mid(v: Any) -> float:
    if isinstance(v, Mapping):
        v = v.get("range", v.get("value", 0))
    if isinstance(v, (list, tuple)) and v:
        nums = [x for x in v if isinstance(x, (int, float))]
        return float(sum(nums) / len(nums)) if nums else 0.0
    return float(v) if isinstance(v, (int, float)) else 0.0


def _q(v: float, step: float) -> int:
    return int(round(v / step))


def _config_part(cfg: Mapping[str, Any]) -> dict[str, Any]:
    ext = [str(e) for e in _as_list(cfg.get("extends"))]
    layers = {str(x) for x in _as_list(cfg.get("layers"))}
    layers |= {k for k in KNOWN_BLOCKS if cfg.get(k)}
    looks = {e.split("/", 1)[1] for e in ext if e.startswith("looks/")} | {str(x) for x in _as_list(cfg.get("look"))}
    atms = {e.split("/", 1)[1] for e in ext if e.startswith("atmospheres/")}
    lms: set[str] = set()
    for lm in _as_list(cfg.get("landmarks")):
        if isinstance(lm, Mapping):
            lms.add(str(lm.get("preset") or lm.get("type") or "landmark"))
    if isinstance(cfg.get("landmark"), str):
        lms.add(cfg["landmark"])
    events, times = set(), set()
    for ev in _as_list(cfg.get("timeline")) + _as_list(cfg.get("events")):
        if isinstance(ev, Mapping) and ev.get("type"):
            events.add(str(ev["type"]))
            if isinstance(ev.get("t_s"), (int, float)):
                times.add(f"{ev['type']}@{int(ev['t_s'] // 3)}")
    density: dict[str, float] = {k: 0.0 for k in PLANE_IDS + ("any",)}
    recipes: set[str] = set()
    plane_recipes: dict[str, list[str]] = {}
    planes = cfg.get("planes")
    items = list(planes.items()) if isinstance(planes, Mapping) else [(None, x) for x in _as_list(planes)]
    for key, val in items:
        name = None
        if isinstance(val, str):
            name = val
        elif isinstance(val, Mapping):
            name = val.get("recipe") or val.get("name")
        for nm in ([name] if isinstance(name, str) else [x for x in _as_list(name) if isinstance(x, str)]):
            recipes.add(nm)
            plane_recipes.setdefault(str(key or nm.split("_", 1)[0]), []).append(nm)
    for name in sorted(recipes):                       # declared recipes: their densities, from the recipe files
        try:
            from src.planes_lib import load_recipe
            rec = load_recipe(name)
            pl = str(rec.get("_plane", "any"))
            density[pl] = density.get(pl, 0.0) + sum(_mid(g.get("count")) for g in rec.get("details", []))
            density[pl] += sum(_mid(g.get("count", g.get("patches"))) for g in rec.get("people", []))
            if rec.get("pair_look") and isinstance(rec["pair_look"], str):
                looks.add(rec["pair_look"])
        except Exception:
            pass
    det = cfg.get("details")
    for g in (det.get("groups", []) if isinstance(det, Mapping) else []):
        if isinstance(g, Mapping):
            pl = str(g.get("plane", "any"))
            density[pl] = density.get(pl, 0.0) + _mid(g.get("count"))
    density["events"] = float(len(_as_list(cfg.get("timeline"))))
    at = cfg.get("atmosphere") if isinstance(cfg.get("atmosphere"), Mapping) else {}
    aq: set[str] = set()
    if at.get("haze_density"):
        aq.add(f"haze:{_q(math.log10(max(float(at['haze_density']), 1e-9)), 0.5)}")
    for k, step in (("ash_density", 0.25), ("ember_density", 0.5)):
        if isinstance(at.get(k), (int, float)):
            aq.add(f"{k}:{_q(float(at[k]), step)}")
    if isinstance(at.get("sky_horizon"), (list, tuple)) and len(at["sky_horizon"]) >= 3:
        s = [float(x) for x in at["sky_horizon"][:3]]
        aq.add(f"sky_warm:{_q((s[0] - s[2]) / max(sum(s), 1e-6), 0.2)}")
    out = {"layers": layers, "landmarks": lms, "looks": looks, "atmospheres": atms, "events": events, "event_times": times,
           "recipes": recipes, "atmosphere_q": aq}
    return {**{k: sorted(v) for k, v in out.items()}, "density": {k: round(v, 3) for k, v in density.items()},
            "plane_recipes": {k: sorted(v) for k, v in sorted(plane_recipes.items())}}


# ----------------------------------------------------------------------------- descriptor
def descriptor(frames: Sequence[Any] | None, scene_cfg: Mapping[str, Any] | None = None, *,
               key_frames: Sequence[int] | None = None) -> dict[str, Any]:
    """Descriptor from frames (arrays or PNG paths; key frames are indices into ``frames``) and/or a scene config."""
    d: dict[str, Any] = {"version": VERSION}
    part = _frames_part(list(frames), key_frames) if frames is not None and len(frames) else None
    if part:
        d["frames"] = part
    if scene_cfg is not None:
        d["config"] = _config_part(scene_cfg)
    d["vector"] = _vector(d)
    return d


VECTOR_LEN = L_BINS * A_BINS * B_BINS + 4 + 2 + 2 + 9 + 4 + 4 + 4     # 96 + 4 + 2 + 2 + 9 + 12 = 125


def _vector(d: Mapping[str, Any]) -> list[float]:
    """Frame statistics, fixed length 125: joint histogram (96), luma/chroma mean+std (4), saliency centre (2) and spread
    (2), 3x3 grid (9), band luminance (4), band edge density (4), band edge share (4). Zeros when there are no frames."""
    f = d.get("frames")
    if not f:
        return [0.0] * VECTOR_LEN
    c, s, p = f["colour"], f["saliency"], f["planes"]
    v = (list(c["joint"]) + [c["luma_mean"], c["luma_std"], c["chroma_mean"], c["chroma_std"]] + list(s["centre"]) +
         list(s["spread"]) + list(s["grid"]) + list(p["luma"]) + list(p["edge_density"]) + list(p["edge_share"]))
    return [round(float(x), 5) for x in v]


# ----------------------------------------------------------------------------- distance
def _emd(h1: Sequence[float], h2: Sequence[float]) -> float:
    """1-D earth mover's distance between unit-sum histograms, in units of the full range (0..1)."""
    c = np.cumsum(np.asarray(h1, float) - np.asarray(h2, float))
    return float(np.abs(c).sum() / len(c))


def _jaccard(a: Iterable, b: Iterable) -> float | None:
    a, b = set(a), set(b)
    return None if not a and not b else 1.0 - len(a & b) / len(a | b)


def _colour_d(a: Mapping, b: Mapping) -> float:
    inter = float(np.minimum(np.asarray(a["joint"]), np.asarray(b["joint"])).sum())
    emd = np.mean([min(1.0, _emd(a["marginal"][k], b["marginal"][k]) / EMD_SCALE[k]) for k in ("L", "a", "b")])
    return float(0.5 * (1.0 - inter) + 0.5 * emd)


def _saliency_d(a: Mapping, b: Mapping) -> float:
    grid = 0.5 * float(np.abs(np.asarray(a["grid"]) - np.asarray(b["grid"])).sum())
    pos = min(1.0, float(np.hypot(*(np.asarray(a["centre"]) - np.asarray(b["centre"])))) / 0.35)
    spr = min(1.0, float(np.hypot(*(np.asarray(a["spread"]) - np.asarray(b["spread"])))) / 0.3)
    return float(0.5 * min(1.0, grid * 2) + 0.25 * pos + 0.25 * spr)


def _composition_d(fa: Mapping | None, fb: Mapping | None, ca: Mapping | None, cb: Mapping | None) -> float | None:
    terms: list[float] = []
    if fa and fb:
        pa, pb = fa["planes"], fb["planes"]
        terms.append(min(1.0, 0.5 * float(np.abs(np.asarray(pa["edge_share"]) - np.asarray(pb["edge_share"])).sum()) * 2))
        terms.append(min(1.0, float(np.abs(np.asarray(pa["luma"]) - np.asarray(pb["luma"])).mean()) / 0.25))
    if ca and cb:
        keys = sorted(set(ca["density"]) | set(cb["density"]))
        if any(ca["density"].get(k, 0) or cb["density"].get(k, 0) for k in keys):
            terms.append(float(np.mean([abs(math.log1p(ca["density"].get(k, 0)) - math.log1p(cb["density"].get(k, 0))) /
                                        max(math.log1p(ca["density"].get(k, 0)), math.log1p(cb["density"].get(k, 0)), 1e-9)
                                        if (ca["density"].get(k, 0) or cb["density"].get(k, 0)) else 0.0 for k in keys])))
        j = _jaccard(ca["recipes"], cb["recipes"])
        if j is not None:
            terms.append(j)
    return float(np.mean(terms)) if terms else None


def _config_d(a: Mapping, b: Mapping) -> float | None:
    js = [j for g in GROUPS if (j := _jaccard(a.get(g, []), b.get(g, []))) is not None]
    return float(np.mean(js)) if js else None


def components(d1: Mapping[str, Any], d2: Mapping[str, Any]) -> dict[str, float]:
    """The per-part distances that both descriptors support (subset of colour, saliency, composition, config)."""
    f1, f2, c1, c2 = d1.get("frames"), d2.get("frames"), d1.get("config"), d2.get("config")
    out: dict[str, float] = {}
    if f1 and f2:
        out["colour"] = _colour_d(f1["colour"], f2["colour"])
        out["saliency"] = _saliency_d(f1["saliency"], f2["saliency"])
    comp = _composition_d(f1, f2, c1, c2)
    if comp is not None:
        out["composition"] = comp
    if c1 and c2:
        cd = _config_d(c1, c2)
        if cd is not None:
            out["config"] = cd
    return {k: round(float(min(1.0, max(0.0, v))), 5) for k, v in out.items()}


def distance(d1: Mapping[str, Any], d2: Mapping[str, Any]) -> float:
    """Weighted distance in [0, 1]; symmetric; 0 for identical descriptors. Parts missing on a side are left out and the
    weights renormalised; with nothing to compare it is 1.0 (unknown = not shown to be similar)."""
    comp = components(d1, d2)
    if not comp:
        return 1.0
    w = sum(WEIGHTS[k] for k in comp)
    return round(float(sum(WEIGHTS[k] * v for k, v in comp.items()) / w), 5)


# ----------------------------------------------------------------------------- catalog
def _sample_files(files: Sequence[Path], key_idx: Sequence[int] | None = None) -> list[int]:
    return pick_frames(len(files), key_idx)


def scene_frames(scene_dir: Path) -> list[Path]:
    """The frames that represent a scene on disk: the newest post directory with PNGs, else previews/frames/*.png."""
    post = scene_dir / "renders" / "post"
    dirs = [d for d in post.iterdir() if d.is_dir() and any(d.glob("*.png"))] if post.is_dir() else []
    if dirs:
        best = max(dirs, key=lambda d: (d.stat().st_mtime, d.name))
        return sorted(best.glob("*.png"), key=lambda p: (len(p.stem), p.stem))
    prev = scene_dir / "previews" / "frames"
    return sorted(prev.glob("*.png")) if prev.is_dir() else []


def _key_indices(cfg: Mapping[str, Any] | None, n: int) -> list[int]:
    try:
        fps = float((cfg or {}).get("output", {}).get("fps") or 0)
        return [int(round(float(k["t_s"]) * fps)) for k in (cfg or {}).get("keys") or [] if "t_s" in k] if fps and n > 1 else []
    except Exception:
        return []


def scene_key(files: Sequence[Path], cfg: Mapping[str, Any] | None, picks: Sequence[int]) -> str:
    """Cache key: the descriptor version, the config JSON and the bytes of the sampled frames."""
    h = hashlib.sha256(f"v{VERSION}".encode())
    h.update(json.dumps(cfg, sort_keys=True, default=str).encode() if cfg is not None else b"-")
    for i in picks:
        h.update(Path(files[i]).read_bytes())
    return h.hexdigest()[:24]


def scene_descriptor(scene_dir: str | Path, *, cache_dir: str | Path | None = None, use_cache: bool = True) -> dict[str, Any] | None:
    """Descriptor of one scene directory (frames when it has them, plus scene.json); None if it has neither."""
    sd = Path(scene_dir)
    cfg = None
    if (sd / "scene.json").is_file():
        try:
            cfg = json.loads((sd / "scene.json").read_text())
        except (OSError, ValueError):
            cfg = None
    files = scene_frames(sd)
    picks = pick_frames(len(files), _key_indices(cfg, len(files)))
    if not files and cfg is None:
        return None
    cdir = Path(cache_dir) if cache_dir else CACHE_DIR
    key = scene_key(files, cfg, picks)
    cached = cdir / f"{key}.json"
    if use_cache and cached.is_file():
        try:
            return json.loads(cached.read_text())
        except (OSError, ValueError):
            pass
    d = descriptor([files[i] for i in picks] if files else None, cfg)
    d["key"] = key
    if use_cache:
        try:
            cdir.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_suffix(".tmp")
            tmp.write_text(json.dumps(d))
            tmp.replace(cached)
        except OSError:
            pass
    return d


def catalog_index(root: str | Path, *, cache_dir: str | Path | None = None, use_cache: bool = True) -> list[dict[str, Any]]:
    """[{"name", "descriptor"}] for every scene under ``root`` (the scenes directory, or a repo root holding scenes/)."""
    r = Path(root)
    if (r / "scenes").is_dir():
        r = r / "scenes"
    out = []
    for sd in sorted(p for p in r.iterdir() if p.is_dir()) if r.is_dir() else []:
        d = scene_descriptor(sd, cache_dir=cache_dir, use_cache=use_cache)
        if d is not None:
            out.append({"name": sd.name, "descriptor": d})
    return out


def nearest(d: Mapping[str, Any], index: Sequence[Mapping[str, Any]], k: int = 3, *, exclude: str | None = None) -> list[dict[str, Any]]:
    """The k closest catalog entries: [{"name", "distance", "components"}], ascending (ties by name)."""
    rows = [{"name": e["name"], "distance": distance(d, e["descriptor"]), "components": components(d, e["descriptor"])}
            for e in index if e["name"] != exclude]
    return sorted(rows, key=lambda r: (r["distance"], r["name"]))[:k]


# ----------------------------------------------------------------------------- suggestion + findings
def _recipe_tokens(rec: Mapping[str, Any]) -> set[str]:
    t = {f"gen:{g.get('generator')}" for g in rec.get("details", [])}
    t |= {f"ppl:{g.get('kind')}/{g.get('preset')}" for g in rec.get("people", []) if isinstance(g.get("preset"), str)}
    t |= {f"ev:{e.get('recipe')}" for e in rec.get("events", [])}
    t |= {f"layer:{k}" for k in rec.get("layers", {})}
    for key in ("pair_look", "pair_atmosphere"):
        for o in _as_list(rec.get(key) if not isinstance(rec.get(key), Mapping) else rec[key].get("choice")):
            t.add(f"{key}:{o}")
    return t


def suggest_alternative(d: Mapping[str, Any], near: Mapping[str, Any], index: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Deterministic: the plane recipe whose content is farthest from the nearest scene's (preferring a plane this scene
    does not declare), and the look + atmosphere pair that differ from the nearest and are the least used in the catalog."""
    from src.planes_lib import list_recipes, load_recipe
    cfg_n = near.get("config") or {}
    cfg_d = d.get("config") or {}
    near_tokens: set[str] = set()
    for r in cfg_n.get("recipes", []):
        try:
            near_tokens |= _recipe_tokens(load_recipe(r))
        except Exception:
            pass
    own_planes = {r.split("_", 1)[0] for r in cfg_d.get("recipes", [])}
    best = None
    for info in list_recipes():
        name = info["name"] if isinstance(info, Mapping) else str(info)
        if name in cfg_n.get("recipes", []) or name in cfg_d.get("recipes", []):
            continue
        try:
            rec = load_recipe(name)
        except Exception:
            continue
        jd = _jaccard(_recipe_tokens(rec), near_tokens)
        score = (1.0 if jd is None else jd) + (0.25 if str(rec.get("_plane", "")) not in own_planes else 0.0)
        if best is None or (-score, name) < (-best[0], best[1]):
            best = (score, name, rec)
    use_look, use_atm = {}, {}
    for e in index:
        c = e["descriptor"].get("config") or {}
        for x in c.get("looks", []):
            use_look[x] = use_look.get(x, 0) + 1
        for x in c.get("atmospheres", []):
            use_atm[x] = use_atm.get(x, 0) + 1
    looks = sorted(p.stem for p in (ROOT / "presets" / "looks").glob("*.json") if not p.stem.startswith("_"))
    atms = sorted(p.stem for p in (ROOT / "presets" / "atmospheres").glob("*.json") if not p.stem.startswith("_"))
    avoid_l = set(cfg_n.get("looks", [])) | set(cfg_d.get("looks", []))
    avoid_a = set(cfg_n.get("atmospheres", [])) | set(cfg_d.get("atmospheres", []))
    look = min((x for x in looks if x not in avoid_l), key=lambda x: (use_look.get(x, 0), x), default=None)
    atm = min((x for x in atms if x not in avoid_a), key=lambda x: (use_atm.get(x, 0), x), default=None)
    return {"recipe": best[1] if best else None, "recipe_plane": best[2].get("_plane") if best else None, "look": look, "atmosphere": atm}


def findings(scene_descriptor: Mapping[str, Any], index: Sequence[Mapping[str, Any]], threshold: float | None = None, *,
             exclude: str | None = None) -> list[dict[str, Any]]:
    """One finding when the nearest other scene is closer than ``threshold`` (default :data:`DEFAULT_THRESHOLD`).
    Severity ``media`` below half the threshold, else ``baja``; never ``alta``."""
    thr = DEFAULT_THRESHOLD if threshold is None else float(threshold)
    near = nearest(scene_descriptor, index, 1, exclude=exclude)
    if not near or near[0]["distance"] >= thr:
        return []
    n = near[0]
    entry = next(e for e in index if e["name"] == n["name"])
    alt = suggest_alternative(scene_descriptor, entry["descriptor"], index)
    bits = []
    if alt["recipe"]:
        bits.append(f"add plane recipe '{alt['recipe']}' (plane {alt['recipe_plane']})")
    if alt["look"] or alt["atmosphere"]:
        bits.append("pair look '%s' with atmosphere '%s'" % (alt["look"] or "-", alt["atmosphere"] or "-"))
    return [{
        "time_range_s": None,
        "component": "distinction",
        "finding": f"too close to scene '{n['name']}' (distance {n['distance']:.3f} < {thr:.3f})",
        "severity": "media" if n["distance"] < thr / 2 else "baja",
        "evidence": {"metric": "distinction", "nearest": n["name"], "distance": n["distance"], "threshold": thr,
                     "components": n["components"], "alternative": alt},
        "requires": ["layout", "render", "post", "loops", "encode"],
        "suggestion": None,
        "suggestion_note": "; ".join(bits) if bits else "change the plane recipes, look or atmosphere",
        "source": "metric",
    }]
