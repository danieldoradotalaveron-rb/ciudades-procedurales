"""K1, the fitter: decompose the three keys, assign their blobs, propose a blocking and optimise it (``cli key-fit``).

    decompose (split towers from the mass)  ->  assign (hero landmark / library element / proxy class)
        ->  propose (a blocking proxy per blob the scene does not already draw, placed by unprojecting the blob)
        ->  optimise (deterministic CMA-ES over the camera and the proxies, clay class maps of the three keys)
        ->  merge patch for ``cli apply`` + report

Nothing here renders by itself: a ``World`` (below) does. The real one (``src/keyfit/engine.py``) keeps ONE
``FrameContext`` alive and swaps the camera and the proxies between renders; tests pass a synthetic world that draws
known rectangles. The optimiser only produces PARAMETERS for the procedural engine (camera keys, detail groups, layout
requests); the proxies are blocking stand-ins and are never written to the scene.

The parameter vector ``x`` is  [camera parameters (``camera_fit.camera_specs``)] + [6 per proxy: u, v, wf, hf, log d,
yaw]. A proxy is anchored on the SCREEN of its key (u, v = bottom centre; wf, hf = width and height as frame
fractions; d = distance along that view ray, which only decides who hides whom), so the camera search and the proxy
search do not fight: the camera fits what the scene draws, the proxies fill what it does not. Each key renders with
the proxies of its own blobs only (a bomber proposed for the third key does not appear in the first).

Objective (maximised): ``mean(IoU) + MIN_WEIGHT * min(IoU)`` over the keys, minus penalties: the camera under the
terrain, a broken loop closure, the hero covering the statement more than the key itself does. IoU is the predicted
silhouette (the classes that count for the key, ``assign.counted_classes``) against the key's black region, on the
class map at ``res_scale`` 0.25.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol, Sequence

import numpy as np

from .assign import Assignment, assign_blobs, counted_classes
from .decompose import decompose

IOU_OK = 0.6
COVERED = 0.5                     # a blob whose own pixels are predicted at least this much needs no proxy
MIN_WEIGHT = 0.25
LOCAL_WEIGHT = 0.5                # share of the per-blob (local) IoU in a key's score: a big mass must not hide a missed hero
LOCAL_MARGIN = 0.08               # a blob's region: its bounding box grown by this share of the frame
GROUND_WEIGHT = 0.5
LOOP_WEIGHT = 0.3
TEXT_WEIGHT = 0.2
MAX_PROXIES = 6
PROXY_DIM = 6
SKY_D_M = (800.0, 3000.0)
DEFAULT_GROUND_D_M = 700.0
DESIGN_FRAC = 0.15                # share of the evaluations spent on the initial design around the start
RENDERS_PER_EVAL_CAP = 600        # default cap on renders per run (3 keys -> 200 evaluations)
DISTINCT_MIN = 0.12               # solutions closer than this (RMS, unit box) are the same solution


# ------------------------------------------------------------------------------------------------ geometry
@dataclass
class Pose:
    pos: np.ndarray
    fwd: np.ndarray
    right: np.ndarray
    up: np.ndarray
    tanv: float                     # tan(vfov / 2)
    aspect: float                   # width / height


def ray(pose: Pose, u: float, v: float) -> np.ndarray:
    """Unit view ray through the screen point (u, v) (frame fractions, 0, 0 = top-left)."""
    d = pose.fwd + pose.right * ((2 * u - 1) * pose.tanv * pose.aspect) + pose.up * ((1 - 2 * v) * pose.tanv)
    return d / np.linalg.norm(d)


def project(pose: Pose, P: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(sx, sy, depth) of world points; depth > 0 in front of the camera."""
    P = np.atleast_2d(np.asarray(P, np.float64)) - pose.pos
    z = P @ pose.fwd
    zz = np.where(np.abs(z) < 1e-9, 1e-9, z)
    sx = 0.5 + (P @ pose.right) / zz / (2 * pose.tanv * pose.aspect)
    sy = 0.5 - (P @ pose.up) / zz / (2 * pose.tanv)
    return sx, sy, z


def proxy_to_world(spec: "ProxySpec", p: Sequence[float], pose: Pose) -> dict:
    """The ``src/pipeline/proxies.py`` dict of proxy ``spec`` with screen parameters ``p`` seen from ``pose``."""
    u, v, wf, hf, logd, yaw = (float(t) for t in p)
    d = math.exp(logd)
    P = pose.pos + ray(pose, u, v) * d
    H_m = 2 * d * pose.tanv
    W_m = H_m * pose.aspect
    w_m, h_m = max(wf * W_m, 0.2), max(hf * H_m, 0.2)
    face = math.degrees(math.atan2(pose.pos[1] - P[1], pose.pos[0] - P[0])) - 90.0
    out: dict[str, Any] = {"class": spec.cls, "shape": spec.shape, "x": float(P[0]), "y": float(P[1]), "z": float(P[2]),
                           "yaw_deg": face + yaw}
    if spec.shape == "box":
        out.update(w_m=w_m, d_m=min(w_m, h_m * 1.5), h_m=h_m)
    else:                                                         # cone / cylinder: radius at the base, top wider for smoke
        top = 0.5 * w_m if spec.shape == "cone" and spec.cls == "smoke" else 0.2 * w_m
        base = 0.25 * w_m if spec.cls == "smoke" else 0.5 * w_m
        out.update(radius_m=base, top_radius_m=top if spec.cls == "smoke" else base * 0.4, height_m=h_m)
    return out


class World(Protocol):
    """What the fitter needs from an engine (the real one is ``src.keyfit.engine.EngineWorld``)."""

    size: tuple[int, int]                         # (W, H) of the class maps

    def pose(self, camera: Mapping, k: int) -> Pose: ...
    def render(self, k: int, camera: Mapping, proxies: Sequence[Mapping]) -> np.ndarray: ...
    def ground_point(self, camera: Mapping, k: int, u: float, v: float) -> np.ndarray | None: ...
    def camera_checks(self, camera: Mapping) -> dict: ...      # {"under_ground": share, "loop_gap_m": metres}
    def text_band(self, k: int) -> tuple[float, float] | None: ...


# ------------------------------------------------------------------------------------------------ the problem
@dataclass
class ProxySpec:
    name: str
    key: int                                  # key index the proxy belongs to
    assignment: Assignment
    cls: str
    shape: str
    anchored: bool                            # True: stands on the ground; False: hangs in the sky
    u: float
    v: float
    wf: float
    hf: float
    d: float

    def bounds(self) -> list[tuple[float, float]]:
        return [(max(self.u - 0.25, 0.0), min(self.u + 0.25, 1.0)), (max(self.v - 0.2, 0.02), min(self.v + 0.2, 1.1)),
                (max(self.wf * 0.5, 0.01), min(self.wf * 2.0, 1.3)), (max(self.hf * 0.5, 0.01), min(self.hf * 2.0, 1.3)),
                (math.log(max(self.d / 2.0, 8.0)), math.log(min(self.d * 2.0, 12000.0))), (-60.0, 60.0)]

    def start(self) -> list[float]:
        return [self.u, self.v, self.wf, self.hf, math.log(self.d), 0.0]


class KeyFitProblem:
    """Objective of the fit: a parameter vector -> IoU per key (+ penalties). Cached by the rounded vector."""

    def __init__(self, world: World, cfg: Mapping, keys: Sequence[Mapping], assigns: Sequence[Sequence[Assignment]],
                 specs: list[dict], proxies: Sequence[ProxySpec], key_masks: Sequence[np.ndarray]):
        from src.pipeline.classes import CLASS_ID
        self.world, self.cfg = world, cfg
        self.keys = list(keys)
        self.assigns = [list(a) for a in assigns]
        self.specs, self.proxies = specs, list(proxies)
        self.masks = [np.asarray(m, bool) for m in key_masks]
        self.counted = [counted_classes(a) for a in self.assigns]
        self.count_ids = [np.array([CLASS_ID[c] for c in cs], np.uint8) for cs in self.counted]
        self.landmark_id = CLASS_ID["landmark"]
        self.local_ids = [[np.array(sorted({CLASS_ID[c] for c in (a.counts or (a.cls,))} - {CLASS_ID[c] for c in ("sky", "ground", "water")}),
                                    np.uint8) for a in al] for al in self.assigns]
        self.local_masks = []
        for k, al in enumerate(self.assigns):
            self.local_masks.append([_blob_mask(a, self.masks[k], LOCAL_MARGIN) for a in al])
        self.n_cam = len(specs)
        self.bounds = [(s["lo"], s["hi"]) for s in specs] + [b for p in self.proxies for b in p.bounds()]
        self.x0 = np.array([s["v0"] for s in specs] + [v for p in self.proxies for v in p.start()], np.float64)
        self.n_eval = 0
        self.n_renders = 0
        self.cache: dict[tuple, dict] = {}
        self.base_loop_gap = float(world.camera_checks(self.camera(self.x0)).get("loop_gap_m", 0.0))

    # --- decoding
    def camera(self, x: Sequence[float]) -> dict:
        cam = copy.deepcopy(self.cfg["camera"])
        for s, v in zip(self.specs, x[:self.n_cam]):
            node: Any = {"camera": cam}
            for p in s["path"][:-1]:
                node = node.setdefault(p, {})
            node[s["path"][-1]] = float(v)
        return cam

    def proxy_params(self, x: Sequence[float], i: int) -> list[float]:
        a = self.n_cam + PROXY_DIM * i
        return list(x[a:a + PROXY_DIM])

    def proxies_for(self, x: Sequence[float], k: int, cam: Mapping, pose: Pose | None = None) -> list[dict]:
        out = []
        for i, p in enumerate(self.proxies):
            if p.key == k:
                pose = pose or self.world.pose(cam, k)
                out.append(proxy_to_world(p, self.proxy_params(x, i), pose))
        return out

    # --- scoring
    def predicted(self, k: int, cm: np.ndarray) -> np.ndarray:
        return np.isin(cm, self.count_ids[k])

    def evaluate(self, x: Sequence[float], *, with_proxies: bool = True) -> dict:
        x = np.asarray(x, np.float64)
        key = (with_proxies,) + tuple(np.round(x, 4))
        if key in self.cache:
            return self.cache[key]
        self.n_eval += with_proxies
        cam = self.camera(x)
        res: dict[str, Any] = {"x": x.tolist(), "iou": [], "excess": [], "text": 0.0}
        try:
            chk = self.world.camera_checks(cam)
            ious, texts = [], []
            for k, km in enumerate(self.masks):
                cm = self.world.render(k, cam, self.proxies_for(x, k, cam) if with_proxies else [])
                self.n_renders += 1
                pred = self.predicted(k, cm)
                res["iou"].append(_iou(pred, km))
                res.setdefault("local", []).append(self.local_iou(k, cm))
                res["excess"].append(float((pred & ~km).sum() / max(pred.sum(), 1)))
                band = self.world.text_band(k)
                if band is not None:
                    texts.append(_text_overlap(cm == self.landmark_id, km, band))
            res["text"] = max(texts) if texts else 0.0
            res["under_ground"] = float(chk.get("under_ground", 0.0))
            res["loop_excess_m"] = max(0.0, float(chk.get("loop_gap_m", 0.0)) - self.base_loop_gap - 0.5)
            pen = (GROUND_WEIGHT * res["under_ground"] + LOOP_WEIGHT * min(1.0, res["loop_excess_m"] / 10.0)
                   + TEXT_WEIGHT * res["text"])
            res["penalty"] = pen
            blend = [(1 - LOCAL_WEIGHT) * t + LOCAL_WEIGHT * float(np.mean(lc)) if lc else t
                     for t, lc in zip(res["iou"], res["local"])]
            res["blend"] = blend
            res["score"] = float(np.mean(blend) + MIN_WEIGHT * min(blend) - pen)
        except Exception as e:                                              # noqa: BLE001 - a pose the engine rejects
            res.update(iou=[0.0] * len(self.masks), excess=[1.0] * len(self.masks), score=-9.0, penalty=9.0,
                       error=f"{type(e).__name__}: {e}")
        self.cache[key] = res
        return res

    def local_iou(self, k: int, cm: np.ndarray) -> list[float]:
        """Per assignment of key ``k``: IoU between the classes of that assignment, inside its region, and its own blob."""
        out = []
        for ids, (region, blob) in zip(self.local_ids[k], self.local_masks[k]):
            pred = np.isin(cm, ids) & region
            out.append(_iou(pred, blob))
        return out

    def coverage(self, x: Sequence[float]) -> list[list[float]]:
        """Per key, per assignment: share of the assignment's own pixels that the prediction covers (no proxies)."""
        cam = self.camera(x)
        out = []
        for k, km in enumerate(self.masks):
            cm = self.world.render(k, cam, [])
            self.n_renders += 1
            pred = self.predicted_classes(cm, self.assigns[k])
            out.append([float(pred[m].mean()) if m.any() else 1.0 for m in (_assignment_mask(a, km.shape) & km for a in self.assigns[k])])
        return out

    def predicted_classes(self, cm, assigns) -> np.ndarray:
        from src.pipeline.classes import CLASS_ID
        ids = {CLASS_ID[c] for a in assigns for c in (a.counts or (a.cls,))} - {CLASS_ID[c] for c in ("sky", "ground", "water")}
        return np.isin(cm, list(ids))


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    u = np.logical_or(a, b).sum()
    return 1.0 if u == 0 else float(np.logical_and(a, b).sum() / u)


def _text_overlap(focus: np.ndarray, key: np.ndarray, band: tuple[float, float]) -> float:
    """Share of the focus inside the statement band beyond what the key's own black region does there."""
    h = focus.shape[0]
    r0, r1 = int(band[0] * h), int(band[1] * h)
    if not focus.any():
        return 0.0
    fb = float(focus[r0:r1].sum() / focus.sum())
    kb = float(key[r0:r1].sum() / max(key.sum(), 1))
    return max(0.0, fb - kb - 0.1)


def _blob_mask(a: Assignment, key_mask: np.ndarray, margin: float) -> tuple[np.ndarray, np.ndarray]:
    """(region, blob) at the class-map size: the assignment's bounding box grown by ``margin`` of the frame, and the key's
    black pixels inside its bounding box (the blob's own pixels, up to the resampling)."""
    h, w = key_mask.shape
    x0, y0, x1, y1 = a.bbox
    H, W = a.frame
    box = _assignment_mask(a, key_mask.shape)
    mx, my = int(margin * w), int(margin * h)
    cx0, cx1 = int(x0 / W * w), int(math.ceil(x1 / W * w))
    cy0, cy1 = int(y0 / H * h), int(math.ceil(y1 / H * h))
    region = np.zeros(key_mask.shape, bool)
    region[max(cy0 - my, 0):min(cy1 + my, h), max(cx0 - mx, 0):min(cx1 + mx, w)] = True
    return region, box & key_mask


def _assignment_mask(a: Assignment, shape: tuple[int, int]) -> np.ndarray:
    """Bool mask (shape = (H, W) of the class maps) of the assignment's bounding box region, restricted by the caller
    to the key's black pixels when it matters (``fit`` intersects it with the key)."""
    h, w = shape
    x0, y0, x1, y1 = a.bbox
    H, W = a.frame
    m = np.zeros(shape, bool)
    m[int(y0 / H * h):max(int(math.ceil(y1 / H * h)), int(y0 / H * h) + 1), int(x0 / W * w):max(int(math.ceil(x1 / W * w)), int(x0 / W * w) + 1)] = True
    return m


# ------------------------------------------------------------------------------------------------ optimiser
def cma_optimizer(f: Callable[[np.ndarray], float], x0, bounds, evals: int, seed: int, *, jitter: float = 0.0,
                  sigma0: float = 0.2) -> dict:
    """Default optimiser: a small random design around the start (``DESIGN_FRAC`` of the evaluations, plus the start),
    then CMA-ES from the best point. ``f`` is MINIMISED. Returns {"x", "f", "evals", "trace": [(x, f)]}."""
    from .cmaes import minimize
    rng = np.random.default_rng(seed)
    lo = np.array([b[0] for b in bounds])
    hi = np.array([b[1] for b in bounds])
    span = np.where(hi > lo, hi - lo, 1.0)
    x0 = np.clip(np.asarray(x0, np.float64), lo, hi)
    if jitter > 0:
        x0 = np.clip(x0 + rng.normal(0, jitter, len(x0)) * span, lo, hi)
    trace: list[tuple[np.ndarray, float]] = []

    def g(x):
        v = float(f(x))
        trace.append((np.array(x, np.float64), v))
        return v

    n_design = int(DESIGN_FRAC * evals)
    best_x, best_f = x0, g(x0)
    for _ in range(max(n_design - 1, 0)):
        x = np.clip(x0 + rng.normal(0, 0.12, len(x0)) * span, lo, hi)
        v = g(x)
        if v < best_f:
            best_x, best_f = x, v
    left = evals - len(trace)
    if left > 4:
        r = minimize(g, best_x, list(zip(lo, hi)), sigma0=sigma0, max_evals=left, popsize=max(8, min(16, 4 + int(3 * math.log(len(x0))))),
                     seed=seed)
        if r.f < best_f:
            best_x, best_f = r.x, r.f
    return {"x": np.asarray(best_x), "f": float(best_f), "evals": len(trace), "trace": trace}


def pick_distinct(cands: Sequence[tuple[float, np.ndarray]], bounds, n: int, min_dist: float = DISTINCT_MIN) -> list[int]:
    """Indices of the ``n`` best candidates (higher score first) that are pairwise at least ``min_dist`` apart (RMS in
    the unit box)."""
    lo = np.array([b[0] for b in bounds])
    span = np.array([max(b[1] - b[0], 1e-9) for b in bounds])
    order = sorted(range(len(cands)), key=lambda i: (-cands[i][0], i))
    chosen: list[int] = []
    for i in order:
        zi = (np.asarray(cands[i][1]) - lo) / span
        if all(np.sqrt(np.mean((zi - (np.asarray(cands[j][1]) - lo) / span) ** 2)) >= min_dist for j in chosen):
            chosen.append(i)
        if len(chosen) == n:
            break
    return chosen


# ------------------------------------------------------------------------------------------------ the pipeline
def prepare_keys(world: World, keys: Sequence[Mapping]) -> list[np.ndarray]:
    import cv2
    W, H = world.size
    return [cv2.resize(np.asarray(k["mask"], np.uint8) * 255, (W, H), interpolation=cv2.INTER_AREA) > 127 for k in keys]


def hero_of(cfg: Mapping) -> dict | None:
    from src.agent.camera_fit import hero_landmark
    return hero_landmark(cfg)


def hero_height(hero: Mapping | None, cfg: Mapping) -> float:
    from .footprints import footprint_of
    if hero:
        try:
            preset = str(hero.get("preset") or "").replace(".json", "") or None
            return float(footprint_of("landmark", str(hero["type"]), preset).height_m_range[1])
        except (ValueError, KeyError):
            pass
        if hero.get("height_m"):
            return float(hero["height_m"])
    return float((cfg.get("focus") or {}).get("height_m") or 100.0)


def propose(world: World, cfg: Mapping, keys: Sequence[Mapping], assigns: Sequence[Sequence[Assignment]], x_cam: Sequence[float],
            specs: list[dict], covered: Sequence[Sequence[float]] | None, max_proxies: int = MAX_PROXIES) -> list[ProxySpec]:
    """A proxy for every non-hero assignment the scene does not already draw (``covered`` < COVERED, measured on a render
    of the start; None = no render available, every non-hero blob that is not a city mass gets one)."""
    cam = copy.deepcopy(cfg["camera"])
    for s, v in zip(specs, x_cam):
        node: Any = {"camera": cam}
        for p in s["path"][:-1]:
            node = node.setdefault(p, {})
        node[s["path"][-1]] = float(v)
    cand: list[tuple[int, int, Assignment]] = []
    for k, al in enumerate(assigns):
        for j, a in enumerate(al):
            if a.hero:
                a.needs_proxy = False
                continue
            if covered is not None:
                a.needs_proxy = covered[k][j] < COVERED
            else:
                a.needs_proxy = a.element is not None
            if a.needs_proxy:
                cand.append((k, j, a))
    cand.sort(key=lambda t: (-t[2].area / (t[2].frame[0] * t[2].frame[1]), t[0], t[1]))
    out: list[ProxySpec] = []
    for k, j, a in cand[:max_proxies]:
        sc = a.screen
        if a.anchored:
            P = world.ground_point(cam, k, min(max(sc["u"], 0.0), 1.0), min(max(sc["v"], 0.0), 1.0))
            pose = world.pose(cam, k)
            d = float(np.linalg.norm(np.asarray(P) - pose.pos)) if P is not None and np.all(np.isfinite(P)) else DEFAULT_GROUND_D_M
            d = min(max(d, 20.0), 8000.0)
        else:
            d = math.sqrt(SKY_D_M[0] * SKY_D_M[1])
        out.append(ProxySpec(f"{a.key_id}_b{a.blobs[0]}", k, a, a.cls, a.shape, a.anchored, sc["u"], min(max(sc["v"], 0.03), 1.05),
                             min(sc["wf"], 1.2), min(sc["hf"], 1.2), d))
    for k, j, a in cand[max_proxies:]:
        a.needs_proxy = False
        a.reasons.append(f"left out: more than {max_proxies} proxies would be needed")
    return out


def key_fit(world: World, cfg: Mapping, keys: Sequence[Mapping], *, brief: str = "", evals: int = 400,
            max_renders: int = RENDERS_PER_EVAL_CAP, n: int = 1, seed: int | None = None, dry: bool = False,
            optimizer: Callable | None = None, max_proxies: int = MAX_PROXIES) -> dict:
    """Run the pipeline and return the raw result (``src.keyfit.report.build_report`` shapes it for people).

    ``keys``: ``[{id, t_s, mask}]`` (mask True = black). ``cfg``: the resolved scene. ``dry`` skips the optimisation
    (and the start render: the proposal is then not verified against the engine)."""
    from src.agent.camera_fit import camera_specs
    seed = int(cfg.get("seed", 0) if seed is None else seed)
    hero = hero_of(cfg)
    vfov = float((cfg.get("camera") or {}).get("vfov_deg", 0)) or None
    blobs = [decompose(np.asarray(k["mask"], bool), split=True) for k in keys]
    assigns = [assign_blobs(b, key_id=str(k["id"]), hero=hero, brief=brief, vfov_deg=vfov) for b, k in zip(blobs, keys)]
    specs = camera_specs(cfg, hero_height(hero, cfg))
    x_cam = [s["v0"] for s in specs]
    masks = prepare_keys(world, keys)
    res: dict[str, Any] = {"blobs": blobs, "assigns": assigns, "specs": specs, "seed": seed, "hero": hero, "dry": dry,
                           "renders": 0, "evaluations": 0, "solutions": []}
    if dry:
        proxies = propose(world, cfg, keys, assigns, x_cam, specs, None, max_proxies)
        res.update(proxies=proxies, counted=[counted_classes(a) for a in assigns], masks=masks, problem=None)
        return res
    # the coverage test needs the counted classes: build a proxy-less problem first
    p0 = KeyFitProblem(world, cfg, keys, assigns, specs, [], masks)
    start = p0.evaluate(p0.x0, with_proxies=False)
    cover = p0.coverage(p0.x0)
    proxies = propose(world, cfg, keys, assigns, x_cam, specs, cover, max_proxies)
    pb = KeyFitProblem(world, cfg, keys, assigns, specs, proxies, masks)
    pb.n_renders = p0.n_renders
    pb.n_eval = 0
    opt = optimizer or cma_optimizer
    n_keys = max(len(keys), 1)
    cap = max(int((max_renders - pb.n_renders) // n_keys), 8)
    budget = min(int(evals), cap)
    per = max(budget // max(n, 1), 12) if n > 1 else budget
    runs = []
    for i in range(max(n, 1)):
        r = opt(lambda x: -pb.evaluate(x)["score"], pb.x0, pb.bounds, per, seed + 7919 * i, jitter=0.0 if i == 0 else 0.12) \
            if _accepts_jitter(opt) else opt(lambda x: -pb.evaluate(x)["score"], pb.x0, pb.bounds, per, seed + 7919 * i)
        runs.append(r)
    cands: list[tuple[float, np.ndarray]] = []
    for r in runs:
        cands.append((-r["f"], np.asarray(r["x"])))
    for r in runs:
        tr = sorted(r["trace"], key=lambda t: t[1])[:20]
        cands += [(-v, np.asarray(x)) for x, v in tr]
    keep = pick_distinct(cands, pb.bounds, max(n, 1))
    sols = []
    for i in keep:
        score, x = cands[i]
        with_p = pb.evaluate(x)
        real = pb.evaluate(x, with_proxies=False)
        sols.append({"x": x, "score": with_p["score"], "iou": with_p["iou"], "real": real, "eval": with_p})
    res.update(problem=pb, proxies=proxies, solutions=sols, start=start, evaluations=pb.n_eval, renders=pb.n_renders,
               counted=pb.counted, masks=masks, budget=budget, per_start=per, coverage_before=cover)
    return res


def _accepts_jitter(fn: Callable) -> bool:
    import inspect
    try:
        return "jitter" in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
