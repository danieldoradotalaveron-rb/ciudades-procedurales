"""Automatic camera fit from the three silhouette keys (``cli camera-fit``).

PLAN.md ("Entrada obligatoria: tres siluetas clave"): the camera pose at the three key times is a hard constraint.
This module searches the camera of a scene for the parameters that make the hero landmark's projected silhouette
cover each key's black region *at the key's t_s*, with the rig moving with time: the pose at t_s comes from the same
function the engine renders with (``common.camera_state``, through ``src.agent.layout._project``).

Proxy, no render: the landmark mesh (procgen preset, as ``src/catalog/thumbs.py`` builds it; a plain tower box of
``height_m`` when the type has no mesh) is projected through the film camera and filled at low resolution, then compared
by IoU with each key. ``--render`` re-checks the best candidates with real clay frames (3 per candidate, <= 30 frames).

Search space (data, not hard-coded per scene):

========================  ==================================================================================
camera.from.bearing_deg   +-90 deg of the current value; distance_m 0.5x..2x; height_m 0.4x..2.5x (<= 1500 m)
camera.look_at.z_m        or ``camera.pitch_deg`` when the scene aims by pitch; vfov_deg and yaw_offset_deg
rig parameters            the numeric scalars of the rig's ``Params`` schema (``modules.catalogue()``) that the
                          scene already sets; they live where the rig reads them (``camera.drama`` for
                          ``orbit_pivot``, ``camera`` for ``circle``, ``camera.rig`` otherwise)
========================  ==================================================================================

Context mass: when the scene has OSM building features they are projected too, as clay boxes (footprint oriented box x
the height the engine gives them: OSM height or levels, the scene's imputed heights, else the city style). Each key is
scored as the mean of the IoU of the landmark alone and of landmark + mass, so the proxy is closer to what the
evaluator sees; without features it is landmark-only (said in the report). Guards against overfitting the proxy: with
no ``--render`` a patch is produced only if it gains ``MIN_GAIN`` (mean IoU and score), ``cli camera-fit --write``
refuses (exit 3) a patch that lowers the current proxy score, and the report states that the proxy is NOT validated
against a render unless ``--render`` ran.

Objective: ``0.6 * mean(IoU) + 0.4 * min(IoU)`` plus a small shape-proximity term (a smooth slope towards the key
while the IoU is still zero), minus penalties: the landmark leaving the frame at any time of the loop, the camera
under the terrain, and (lightly) the landmark mask over the text block at the key times. The loop-close modifier is
never touched. Optimiser: seeded coarse grid, then a compass (pattern) search with shrinking steps from the best
starts; deterministic given ``cfg["seed"]``.
"""
from __future__ import annotations

import copy
import itertools
import json
import math
import zlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

RASTER_W = 108                   # silhouette raster (9:16 -> 108 x 192): enough for IoU, cheap to fill
MAX_FACES = 60000
FRAME_MARGIN = 0.02
GROUND_CLEARANCE_M = 3.0
IOU_OK = 0.6                     # key_iou_min of src.metrics.silhouette
UNREACHABLE_IOU = 0.3
RENDER_CANDIDATES = 8            # --render: candidates x 3 key frames + the 3 of the start <= 30 frames
MAX_RENDER_FRAMES = 30
BOUNDS = {"vfov_deg": (12.0, 60.0), "distance": (0.5, 2.0), "height": (0.4, 2.5), "height_max_m": 1500.0,
          "bearing_deg": 90.0, "yaw_offset_deg": 6.0, "pitch_deg": (-35.0, 15.0), "look_z": (-0.5, 1.2)}
RIG_SKIP = ("enabled", "roll", "shake")
MIN_GAIN = 0.05                  # without --render a patch is written only if it gains this much (mean IoU and score)
CONTEXT_MAX_BUILDINGS = 4000     # OSM buildings kept as clay mass (the closest to the hero)
CONTEXT_MIN_AREA_M2 = 30.0


# ----------------------------------------------------------------------------- the hero landmark
def _merge(a: Mapping, b: Mapping) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = _merge(out[k], v) if isinstance(v, Mapping) and isinstance(out.get(k), Mapping) else v
    return out


def hero_landmark(cfg: Mapping) -> dict | None:
    lms = [m for m in cfg.get("landmarks", []) if isinstance(m, Mapping)]
    la = (cfg.get("camera") or {}).get("look_at") or {}
    if "landmark" in la:
        hit = next((m for m in lms if m.get("id") == la["landmark"]), None)
        if hit:
            return dict(hit)
    hero = next((m for m in lms if m.get("role") == "hero"), lms[0] if lms else None)
    return dict(hero) if hero else None


def landmark_mesh(lm: Mapping) -> tuple[Any | None, str]:
    """(mesh | None, how). The procgen mesh of a landmark preset, built like the catalog thumbnails; None when the type
    has no procgen generator, the preset is missing or an optional dependency is absent."""
    from src.catalog import thumbs
    kind = str(lm.get("type"))
    if kind not in thumbs.BUILDERS:
        return None, f"no procgen mesh for type {kind!r}"
    doc: dict = {}
    if lm.get("preset"):
        p = Path(__file__).resolve().parents[2] / "presets" / "landmarks" / kind / f"{Path(str(lm['preset'])).stem}.json"
        if not p.exists():
            return None, f"preset {kind}/{Path(str(lm['preset'])).stem} not found"
        doc = json.loads(p.read_text())
    doc = _merge(doc, lm.get("params") or {})
    try:
        mesh = thumbs.landmark_mesh(kind, doc)
    except Exception as e:                                           # noqa: BLE001 - a bad preset degrades to the proxy
        return None, f"mesh failed: {type(e).__name__}: {e}"
    return (mesh, f"procgen {kind}/{lm.get('preset', 'inline')}") if mesh is not None else (None, "mesh unavailable")


def box_mesh(height_m: float, width_m: float | None = None):
    """A tower box (local frame, base centred on the origin) with ``positions`` and ``faces``."""
    w = (width_m if width_m else 0.12 * height_m) / 2
    p = np.array([[x, y, z] for z in (0.0, height_m) for y in (-w, w) for x in (-w, w)], np.float64)
    f = np.array([[0, 1, 3], [0, 3, 2], [4, 5, 7], [4, 7, 6], [0, 1, 5], [0, 5, 4], [2, 3, 7], [2, 7, 6],
                  [0, 2, 6], [0, 6, 4], [1, 3, 7], [1, 7, 5]])
    return type("BoxMesh", (), {"positions": p, "faces": f})()


class Hero:
    """World-space triangles and bounding corners of the hero landmark."""

    def __init__(self, mesh, x: float, y: float, z0: float, yaw_deg: float, how: str):
        P = np.asarray(mesh.positions, np.float64)
        F = np.asarray(mesh.faces, np.int64)
        if len(F) > MAX_FACES:
            F = F[np.random.default_rng(0).choice(len(F), MAX_FACES, replace=False)]
        c, s = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
        R = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        self.P = P @ R.T + np.array([x, y, z0])
        self.F = F
        self.how = how
        self.xy = (x, y)
        lo, hi = self.P.min(0), self.P.max(0)
        self.height = float(hi[2] - lo[2])
        self.corners = np.array(list(itertools.product((lo[0], hi[0]), (lo[1], hi[1]), (lo[2], hi[2]))))


def build_hero(cfg: Mapping) -> tuple[Hero | None, list[str]]:
    from src.core import common
    lm = hero_landmark(cfg)
    notes: list[str] = []
    if lm is None or "x" not in lm:
        return None, ["the scene has no resolved landmark to fit the camera on"]
    mesh, how = landmark_mesh(lm)
    if mesh is None:
        h = lm.get("height_m") or (cfg.get("focus") or {}).get("height_m")
        if not h:
            return None, [f"{how}; and no landmarks[].height_m / focus.height_m for a proxy tower: nothing to project"]
        mesh, how = box_mesh(float(h)), f"proxy tower box {float(h):g} m ({how})"
        notes.append(f"silhouette is a proxy: {how}")
    z0 = float(common.terrain_height(np.float64(lm["x"]), np.float64(lm["y"]))) + float(lm.get("z_offset_m", 0.0))
    return Hero(mesh, float(lm["x"]), float(lm["y"]), z0, float(lm.get("yaw_deg", 0.0)), how), notes


# ----------------------------------------------------------------------------- the context mass (OSM buildings)
class ContextMass:
    """OSM buildings as extruded boxes (oriented bounding box of the footprint x its height), projected as one
    clay mass. The evaluator sees the whole frame, not the landmark alone, so the proxy scores the landmark both
    alone and together with this mass."""

    FACES = np.array([[0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]])

    def __init__(self, corners: np.ndarray):
        self.corners = np.asarray(corners, np.float64).reshape(-1, 8, 3)
        self.n = len(self.corners)
        self.flat = self.corners.reshape(-1, 3)
        self.quads = (np.arange(self.n)[:, None, None] * 8 + self.FACES[None]).reshape(-1, 4)

    def mask(self, cfg: Mapping, t_norm: float, size: tuple[int, int]) -> np.ndarray:
        import cv2
        W, H = size
        img = np.zeros((H, W), np.uint8)
        if not self.n:
            return img.astype(bool)
        sx, sy, w = _project(cfg, t_norm, self.flat)
        xy = np.stack([sx * W, sy * H], axis=1)
        ok = (w > 1e-3)[self.quads].all(axis=1)
        q = xy[self.quads]
        inside = ((q[..., 0] > -W) & (q[..., 0] < 2 * W) & (q[..., 1] > -H) & (q[..., 1] < 2 * H)).any(axis=1)
        q = np.clip(np.nan_to_num(q[ok & inside], nan=0.0, posinf=1e5, neginf=-1e5), -1e5, 1e5)
        if len(q):
            cv2.fillPoly(img, list(np.round(q * 8).astype(np.int32)), 1, shift=3)
        return img.astype(bool)


def build_context(cfg: Mapping, feats: Mapping | None, hero: Hero, limit: int = CONTEXT_MAX_BUILDINGS) -> tuple[ContextMass | None, str]:
    """(mass | None, note). Heights as the engine builds them: OSM height / levels, the scene's imputed heights, else
    the city style's typical heights (deterministic per building from the scene seed). Falls back to None (the
    landmark-only proxy) when the scene has no building features."""
    import cv2
    buildings = list((feats or {}).get("buildings") or [])
    if not buildings:
        return None, "context mass: none (no OSM building features): the proxy sees the landmark alone"
    from src.architecture.city import building_height
    from src.architecture.city_style import city_style
    from src.core import common
    style = city_style(dict(cfg))
    try:
        from src.geography.heights import load as load_heights
        imputed = load_heights(dict(cfg))
    except Exception:                                               # noqa: BLE001 - heights are optional context
        imputed = {}
    lm_ids = {i for lm in cfg.get("landmarks", []) for i in (lm.get("replaces_osm") or {}).get("ids", [])}
    seed = int(cfg.get("seed", 0))
    hx, hy = hero.xy
    rows = []
    for f in buildings:
        tags = f.get("tags") or {}
        if f.get("id") in lm_ids or tags.get("man_made") == "tower":
            continue
        for ring in ([f["coords"]] if f.get("type") == "way" else f.get("outers", [])):
            r = np.asarray(ring, np.float32)
            if len(r) < 3:
                continue
            c = r.mean(axis=0)
            (cx, cy), (w, h), ang = cv2.minAreaRect(r)
            if w * h < CONTEXT_MIN_AREA_M2:
                continue
            rows.append((math.hypot(float(c[0]) - hx, float(c[1]) - hy), f, (cx, cy, w, h, ang)))
    rows.sort(key=lambda t: t[0])
    corners = []
    for d, f, (cx, cy, w, h, ang) in rows[:limit]:
        tags = f.get("tags") or {}
        rng = np.random.default_rng([seed & 0xFFFFFFFF, (f["id"] if isinstance(f.get("id"), int) else zlib.crc32(str(f.get("id")).encode())) & 0xFFFFFFFF])
        ht = building_height(tags, rng, d, style)
        if f.get("id") in imputed and "height" not in tags and "building:levels" not in tags:
            ht = imputed[f["id"]]
        gz = float(common.terrain_height(np.float64(cx), np.float64(cy)))
        a = math.radians(ang)
        ux, uy = math.cos(a) * w / 2, math.sin(a) * w / 2
        vx, vy = -math.sin(a) * h / 2, math.cos(a) * h / 2
        base = [(cx - ux - vx, cy - uy - vy), (cx + ux - vx, cy + uy - vy), (cx + ux + vx, cy + uy + vy), (cx - ux + vx, cy - uy + vy)]
        corners.append([(x, y, gz) for x, y in base] + [(x, y, gz + float(ht)) for x, y in base])
    if not corners:
        return None, "context mass: none (no usable buildings)"
    return ContextMass(np.array(corners)), f"context mass: {len(corners)} OSM buildings as clay boxes (nearest the hero)"


# ----------------------------------------------------------------------------- projection and scoring
def _project(cfg, t_norm, P):
    from src.agent.layout import _project as project
    sx, sy, w = project(cfg, float(t_norm), P)
    return np.asarray(sx), np.asarray(sy), np.asarray(w)


def silhouette(cfg: Mapping, hero: Hero, t_norm: float, size: tuple[int, int]) -> np.ndarray:
    """bool mask (H, W): the hero's triangles filled as the film camera sees them at ``t_norm``."""
    import cv2
    W, H = size
    sx, sy, w = _project(cfg, t_norm, hero.P)
    ok = (w > 1e-3)[hero.F].all(axis=1)
    img = np.zeros((H, W), np.uint8)
    if not ok.any():
        return img.astype(bool)
    xy = np.stack([sx * W, sy * H], axis=1)[hero.F[ok]]
    xy = np.clip(np.nan_to_num(xy, nan=0.0, posinf=1e5, neginf=-1e5), -1e5, 1e5)
    cv2.fillPoly(img, list(np.round(xy * 8).astype(np.int32)), 1, shift=3)
    return img.astype(bool)


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    u = np.logical_or(a, b).sum()
    return 1.0 if u == 0 else float(np.logical_and(a, b).sum() / u)


def _box(m: np.ndarray):
    ys, xs = np.nonzero(m)
    if ys.size == 0:
        return None
    h, w = m.shape
    return xs.mean() / w, ys.min() / h, ys.max() / h


def _proximity(a: np.ndarray, b: np.ndarray) -> float:
    ba, bb = _box(a), _box(b)
    if ba is None or bb is None:
        return 0.0
    return max(0.0, 1.0 - (abs(ba[0] - bb[0]) + abs(ba[1] - bb[1]) + abs(ba[2] - bb[2])))


def load_keys(cfg: Mapping, scene_root: Path) -> list[dict]:
    """[{id, t_s, mask}] from ``cfg['keys']`` (mask True = black = the silhouette)."""
    from src.scene.keys import load_key
    return [{"id": k["id"], "t_s": float(k["t_s"]), "mask": load_key(Path(scene_root) / k["image"])} for k in cfg["keys"]]


def camera_specs(cfg: Mapping, hero_height: float) -> list[dict]:
    """Search space of the camera: one spec {name, path, v0, lo, hi, step, kind} per parameter (see the module doc).
    Shared by ``Problem`` and the key-fit optimiser (``src.keyfit.fit``)."""
    from src.agent.layout import _project  # noqa: F401  (fail early if the wrapper vanishes)
    from src import modules
    from src.core.camera_rigs import rig_name
    cam, hh = cfg["camera"], max(float(hero_height), 1.0)
    S: list[dict] = []

    def add(name, path, v, lo, hi, step, kind="lin"):
        S.append({"name": name, "path": path, "v0": float(v), "lo": float(lo), "hi": float(hi),
                  "step": float(step), "kind": kind})

    if "from" in cam:
        f = cam["from"]
        add("from.bearing_deg", ("camera", "from", "bearing_deg"), f["bearing_deg"],
            f["bearing_deg"] - BOUNDS["bearing_deg"], f["bearing_deg"] + BOUNDS["bearing_deg"], 8.0, "bearing")
        d = float(f["distance_m"])
        add("from.distance_m", ("camera", "from", "distance_m"), d, BOUNDS["distance"][0] * d, BOUNDS["distance"][1] * d, 0.1 * d)
    h = float(cam["height_m"])
    add("height_m", ("camera", "height_m"), h, max(BOUNDS["height"][0] * h, 5.0),
        min(BOUNDS["height"][1] * h, BOUNDS["height_max_m"]), 0.15 * h)
    if "pitch_deg" in cam:
        p = float(cam["pitch_deg"])
        add("pitch_deg", ("camera", "pitch_deg"), p, BOUNDS["pitch_deg"][0], BOUNDS["pitch_deg"][1], 1.5)
    else:
        z = float((cam.get("look_at") or {}).get("z_m", 0.0))
        add("look_at.z_m", ("camera", "look_at", "z_m"), z, BOUNDS["look_z"][0] * hh, BOUNDS["look_z"][1] * hh, 0.15 * hh)
    v = float(cam["vfov_deg"])
    add("vfov_deg", ("camera", "vfov_deg"), v, *BOUNDS["vfov_deg"], 2.5)
    y = float(cam.get("yaw_offset_deg", 0.0))
    add("yaw_offset_deg", ("camera", "yaw_offset_deg"), y, -BOUNDS["yaw_offset_deg"], BOUNDS["yaw_offset_deg"], 1.5)
    # rig parameters: read from the module's own schema, where the scene already sets them
    rig = rig_name(cam)
    entry = next((e for e in modules.catalogue() if e["slot"] == "camera.rig" and e["name"] == rig), None)
    home = {"orbit_pivot": ("camera", "drama"), "circle": ("camera",)}.get(rig, ("camera", "rig"))
    block: Any = cfg
    for p_ in home:
        block = (block or {}).get(p_, {})
    for name, prop in ((entry or {}).get("schema", {}).get("properties", {})).items():
        if prop.get("type") not in ("number", "integer") or any(s in name for s in RIG_SKIP) or name not in (block or {}):
            continue
        val = float(block[name])
        span = max(2 * abs(val), 20.0 if name.endswith("_m") else 2.0 if name.endswith("_deg") else 1.0)
        lo, hi = val - span, val + span
        if "minimum" in prop:
            lo = max(lo, float(prop["minimum"]))
        if "maximum" in prop:
            hi = min(hi, float(prop["maximum"]))
        add(f"rig.{rig}.{name}", home + (name,), val, lo, hi, span / 6)
    return S



class Problem:
    """A scene's camera fit: keys, hero, parameter specs, and the objective."""

    def __init__(self, cfg: Mapping, keys: Sequence[Mapping], hero: Hero, context: ContextMass | None = None):
        import cv2
        o = cfg["output"]
        self.cfg, self.hero, self.context = dict(cfg), hero, context
        self.loop_s = float(o["frames"]) / float(o["fps"])
        self.fps = float(o["fps"])
        self.size = (RASTER_W, int(round(RASTER_W * o["height"] / o["width"])))
        self.keys = []
        for k in keys:
            m = np.asarray(k["mask"], np.uint8)
            small = cv2.resize(m * 255, self.size, interpolation=cv2.INTER_AREA) > 127
            self.keys.append({"id": k["id"], "t_s": float(k["t_s"]), "mask": small, "t": float(k["t_s"]) / self.loop_s})
        txt = cfg.get("text") or {}
        self.text_band = (txt["block_top"] / o["height"], txt.get("safe_bottom", o["height"]) / o["height"]) \
            if "block_top" in txt else None
        from src.agent.layout import TIMES
        self.times = [float(t) for t in TIMES[::3]]
        self.n_eval = 0
        self.cache: dict[tuple, dict] = {}
        self.specs = self._specs()

    # --- parameter space
    def _specs(self) -> list[dict]:
        return camera_specs(self.cfg, self.hero.height)

    def config(self, x: Sequence[float]) -> dict:
        cfg = dict(self.cfg)
        cfg["camera"] = copy.deepcopy(self.cfg["camera"])
        for s, v in zip(self.specs, x):
            node = cfg
            for p in s["path"][:-1]:
                node = node.setdefault(p, {})
            node[s["path"][-1]] = float(v)
        return cfg

    def clip(self, x):
        return [min(max(v, s["lo"]), s["hi"]) for v, s in zip(x, self.specs)]

    def x0(self) -> list[float]:
        return [s["v0"] for s in self.specs]

    # --- objective
    def evaluate(self, x: Sequence[float]) -> dict:
        key = tuple(round(float(v), 4) for v in x)
        if key in self.cache:
            return self.cache[key]
        self.n_eval += 1
        cfg = self.config(x)
        res: dict[str, Any] = {"x": list(map(float, x)), "iou": [], "viol": 0.0, "ground": 0.0, "text": 0.0}
        try:
            prox, text = [], []
            res["iou_hero"] = []
            for k in self.keys:
                m = silhouette(cfg, self.hero, k["t"], self.size)
                i_hero = _iou(m, k["mask"])
                res["iou_hero"].append(i_hero)
                if self.context is not None:
                    # the evaluator sees the whole frame: also score hero + clay mass of the OSM buildings, and
                    # average both so a camera that only fits the isolated landmark cannot win
                    both = m | self.context.mask(cfg, k["t"], self.size)
                    res["iou"].append(0.5 * (i_hero + _iou(both, k["mask"])))
                    prox.append(0.5 * (_proximity(m, k["mask"]) + _proximity(both, k["mask"])))
                else:
                    res["iou"].append(i_hero)
                    prox.append(_proximity(m, k["mask"]))
                if self.text_band and m.any():
                    h = m.shape[0]
                    band = m[int(self.text_band[0] * h):int(self.text_band[1] * h)]
                    text.append(float(band.sum()) / m.sum())
            res["text"] = max(text) if text else 0.0
            res["viol"], res["ground"] = self._hard(cfg)
            sk = [i + 0.1 * p * (1 - i) for i, p in zip(res["iou"], prox)]
            base = 0.6 * float(np.mean(sk)) + 0.4 * min(sk)
            res["score"] = base - 1.0 * res["viol"] - 0.5 * res["ground"] - 0.05 * res["text"]
        except Exception as e:                                       # noqa: BLE001 - a pose the camera rejects
            res.update(iou=[0.0] * len(self.keys), score=-9.0, error=f"{type(e).__name__}: {e}")
        self.cache[key] = res
        return res

    def _hard(self, cfg) -> tuple[float, float]:
        """(share of loop samples with the landmark leaving the frame, share with the camera under the ground)."""
        from src.core import common
        out = under = 0
        for t in self.times:
            sx, sy, w = _project(cfg, t, self.hero.corners)
            if not ((w > 0) & (sx >= FRAME_MARGIN) & (sx <= 1 - FRAME_MARGIN) & (sy >= FRAME_MARGIN) & (sy <= 1 - FRAME_MARGIN)).all():
                out += 1
            pos = common.camera_state(cfg, t)["pos"]
            if pos[2] < float(common.terrain_height(np.float64(pos[0]), np.float64(pos[1]))) + GROUND_CLEARANCE_M:
                under += 1
        return out / len(self.times), under / len(self.times)


# ----------------------------------------------------------------------------- optimiser
class _OutOfBudget(Exception):
    pass


def optimise(pb: Problem, budget: int, seed: int) -> tuple[list[float], list[list[float]]]:
    """Coarse grid (<= 40 % of the budget), then a compass search from the best starts. Returns (best x, ranked starts)."""
    rng = np.random.default_rng(seed)
    x0 = pb.x0()
    limit = pb.n_eval + budget

    def ev(x):
        x = pb.clip(x)
        if tuple(round(v, 4) for v in x) not in pb.cache and pb.n_eval >= limit:
            raise _OutOfBudget
        return pb.evaluate(x)["score"], x

    best = (ev(x0)[0], x0)
    ranked: list[tuple[float, list[float]]] = [best]
    names = [s["name"] for s in pb.specs]

    def idx(n):
        return names.index(n) if n in names else None

    # coarse grid over the viewpoint: bearing x distance x vfov (x look-at height / pitch)
    axes = []
    for n, offs in (("from.bearing_deg", (-60, -40, -20, 0, 20, 40, 60)), ("from.distance_m", (0.7, 0.85, 1.0, 1.2, 1.5)),
                    ("vfov_deg", (0.8, 1.0, 1.25))):
        i = idx(n)
        if i is not None:
            axes.append((i, [x0[i] + o for o in offs] if n.startswith("from.bearing") else [x0[i] * o for o in offs]))
    grid = []
    for combo in itertools.product(*[a[1] for a in axes]):
        x = list(x0)
        for (i, _), v in zip(axes, combo):
            x[i] = v
        grid.append(x)
    cap = max(int(0.4 * budget), 1)
    if len(grid) > cap:
        grid = [grid[j] for j in sorted(rng.choice(len(grid), cap, replace=False))]
    try:
        for x in grid:
            s, xc = ev(x)
            ranked.append((s, xc))
        ranked.sort(key=lambda r: -r[0])
        starts: list[tuple[float, list[float]]] = []
        for s, x in ranked:
            if all(max(abs(a - b) / max(sp["step"], 1e-9) for a, b, sp in zip(x, y, pb.specs)) > 1.5 for _, y in starts):
                starts.append((s, x))
            if len(starts) == 3:
                break
        bestv = starts[0]
        for k, (s, x) in enumerate(starts):
            s, x = _compass(pb, ev, x, s, rng)
            if s > bestv[0]:
                bestv = (s, x)
            ranked.append((s, x))
        best = bestv
    except _OutOfBudget:
        ranked.sort(key=lambda r: -r[0])
        best = ranked[0]
    ranked.sort(key=lambda r: -r[0])
    return best[1], [x for _, x in ranked]


def _compass(pb: Problem, ev, x, s, rng):
    for scale in (1.0, 0.5, 0.25, 0.12, 0.06):
        improved = True
        while improved:
            improved = False
            for i in rng.permutation(len(x)):
                for sign in (1.0, -1.0):
                    y = list(x)
                    y[i] = x[i] + sign * scale * pb.specs[i]["step"]
                    sy, y = ev(y)
                    if sy > s + 1e-6:
                        x, s, improved = y, sy, True
                        break
    return s, x


# ----------------------------------------------------------------------------- patch and report
def _round(spec: dict, v: float) -> float:
    if spec["kind"] == "bearing":
        return round(v % 360.0, 1)
    n = spec["name"]
    return round(v) if n in ("from.distance_m", "height_m") else round(v, 2)


def make_patch(pb: Problem, x: Sequence[float]) -> dict:
    patch: dict = {}
    for s, v in zip(pb.specs, x):
        nv = _round(s, v)
        old = s["v0"] % 360.0 if s["kind"] == "bearing" else s["v0"]
        if abs(nv - old) < 1e-9:
            continue
        node = patch
        for p in s["path"][:-1]:
            node = node.setdefault(p, {})
        node[s["path"][-1]] = nv
    return patch


def _diagnose(pb: Problem, cfg: Mapping, k: Mapping, iou: float) -> str:
    m = silhouette(cfg, pb.hero, k["t"], pb.size)
    if not k["mask"].any():
        return "the key has no black pixels"
    if not m.any():
        return "the landmark is not in view at this time for any camera tried"
    ratio = float(m.sum()) / float(k["mask"].sum())
    return (f"best IoU {iou:.2f}: the landmark's silhouette covers {ratio:.2f}x the key's black area; "
            f"a viewpoint cannot reproduce this shape (layers, or a different landmark/view, must make it)")


def x_of(pb: Problem, patch: Mapping) -> list[float]:
    """The parameter vector of ``pb`` with ``patch`` applied over the current values."""
    x = []
    for s in pb.specs:
        node: Any = patch
        for p_ in s["path"]:
            node = node.get(p_) if isinstance(node, Mapping) else None
        x.append(s["v0"] if node is None else float(node))
    return x


def proxy_scores(pb: Problem, patch: Mapping) -> tuple[float, float]:
    """(proxy score of the current camera, proxy score with ``patch`` applied): the objective, not a render."""
    return pb.evaluate(pb.x0())["score"], pb.evaluate(x_of(pb, patch))["score"]


def fit_camera(cfg: Mapping, keys: Sequence[Mapping], *, hero: Hero | None = None, budget: int = 600,
               seed: int | None = None, context: ContextMass | None = None,
               min_gain: float = MIN_GAIN) -> tuple[dict, dict]:
    """(merge patch, report). ``cfg`` is a resolved scene (``layout.load_scene``), ``keys`` ``[{id, t_s, mask}]``.
    Never raises on an unreachable key or a missing landmark: the report says why and the patch is ``{}``."""
    seed = int(cfg.get("seed", 0) if seed is None else seed)
    report: dict[str, Any] = {"ok": False, "evaluations": 0, "budget": budget, "seed": seed, "keys": [], "notes": []}
    if hero is None:
        hero, notes = build_hero(cfg)
        report["notes"] += notes
    if hero is None or len(keys) == 0:
        report["notes"].append("nothing to fit" if hero else "no landmark")
        return {}, report
    pb = Problem(cfg, keys, hero, context)
    report["hero"] = hero.how
    report["_problem"] = pb
    report["proxy"] = {"context": "osm buildings as clay mass" if context is not None else "landmark only",
                       "validated": False, "min_gain": min_gain,
                       "note": "the proxy is NOT validated against a render unless --render ran"}
    report["parameters"] = [s["name"] for s in pb.specs]
    start = pb.evaluate(pb.x0())
    x, ranked = optimise(pb, budget, seed)
    final = pb.evaluate(x)
    gain_iou = float(np.mean(final["iou"]) - np.mean(start["iou"]))
    gain = final["score"] - start["score"]
    if final["score"] <= start["score"] + 1e-6:
        x, final = pb.x0(), start
        report["notes"].append("no candidate beat the current camera: patch is empty")
    elif min(gain, gain_iou) < min_gain:
        x, final = pb.x0(), start
        report["notes"].append(f"best candidate gains only {gain:+.3f} score / {gain_iou:+.3f} mean IoU on the proxy "
                               f"(margin {min_gain:g}): kept the current camera, patch is empty (the proxy overfits small gains)")
    x = [_round(sp, v) for sp, v in zip(pb.specs, x)]
    patch = make_patch(pb, x)
    cfg_after = pb.config(x)
    final = pb.evaluate(x) if patch else start
    for i, k in enumerate(pb.keys):
        b, a = start["iou"][i], final["iou"][i]
        row = {"id": k["id"], "t_s": k["t_s"], "iou_before": round(b, 3), "iou_after": round(a, 3), "meets": a >= IOU_OK}
        if a < UNREACHABLE_IOU:
            row["unreachable"] = _diagnose(pb, cfg_after, k, a)
        report["keys"].append(row)
    report.update(
        ok=True, evaluations=pb.n_eval,
        mean_before=round(float(np.mean(start["iou"])), 3), mean_after=round(float(np.mean(final["iou"])), 3),
        min_before=round(float(min(start["iou"])), 3), min_after=round(float(min(final["iou"])), 3),
        landmark_in_frame=final["viol"] == 0.0, above_terrain=final["ground"] == 0.0,
        text_overlap=round(final["text"], 3), changed=sorted(_flatten(patch)))
    if final["viol"] > 0:
        report["notes"].append(f"the landmark leaves the frame in {100 * final['viol']:.0f} % of the loop samples")
    if final["text"] > 0.05:
        report["notes"].append(f"the landmark covers the text block ({100 * final['text']:.0f} % of its mask at the keys)")
    sb, sa = proxy_scores(pb, patch)
    report["proxy"].update(score_before=round(sb, 4), score_after=round(sa, 4))
    report["_candidates"] = [make_patch(pb, [_round(sp, v) for sp, v in zip(pb.specs, c)]) for c in ranked[:RENDER_CANDIDATES]]
    return patch, report


def _flatten(d: Mapping, prefix: str = "") -> list[str]:
    out = []
    for k, v in d.items():
        out += _flatten(v, f"{prefix}{k}.") if isinstance(v, Mapping) else [f"{prefix}{k}"]
    return out


# ----------------------------------------------------------------------------- scene entry points
def fit_scene(slug: str, budget: int = 600, render: bool = False, free_fn=None):
    """Fit the camera of ``scenes/<slug>`` from its keys. Returns (patch, report)."""
    from src.agent.layout import load_scene
    from src.core.scene import paths, set_scene
    set_scene(slug)
    p = paths(slug)
    raw = json.loads(p.scene_json.read_text())
    cfg = load_scene(raw)
    keys = load_keys(cfg, p.scene_json.parent)
    feats = json.loads(p.features.read_text()) if p.features.exists() else None
    hero, _ = build_hero(cfg)
    context, cnote = build_context(cfg, feats, hero) if hero is not None else (None, "")
    # --render validates candidates with real frames, so the margin applies to the proxy-only path
    patch, report = fit_camera(cfg, keys, hero=hero, budget=budget, context=context, min_gain=0.0 if render else MIN_GAIN)
    pb = report.pop("_problem", None)
    if cnote:
        report["notes"].append(cnote)
    cands = report.pop("_candidates", [])
    if render:
        report["render"] = render_check(raw, cfg, keys, patch, cands, free_fn=free_fn)
        rr = report["render"]
        if rr.get("used") and rr.get("best_patch") is not None:
            patch = rr["best_patch"]
            report["proxy"]["validated"] = True
        rr.pop("best_patch", None)
        if pb is not None and report.get("proxy"):
            sb, sa = proxy_scores(pb, patch)
            report["proxy"].update(score_before=round(sb, 4), score_after=round(sa, 4))
    return patch, report


DISTINCT_STEPS = 1.5             # two solutions are distinct when some parameter differs by > this many optimiser steps


def fit_solutions(cfg: Mapping, keys: Sequence[Mapping], n: int = 5, *, hero: Hero | None = None, budget: int = 600,
                  seed: int | None = None, context: ContextMass | None = None) -> tuple[list[dict], dict]:
    """The top-``n`` distinct camera solutions, best first (mean IoU), from independent multi-starts with different
    seeds. ``([{rank, seed, patch, keys: [{id, t_s, iou}], mean_iou, min_iou, distance}], report)``. Two solutions
    are distinct when their parameter vectors differ by more than DISTINCT_STEPS steps in some parameter
    (``distance`` is the largest such difference to the previous kept solutions, in steps; 0 for the first).
    Fewer than ``n`` come back when the problem has fewer distinct optima inside the budget. Deterministic."""
    seed0 = int(cfg.get("seed", 0) if seed is None else seed)
    n = max(int(n), 1)
    cands: list[dict] = []
    rep0: dict = {}
    for i in range(n + 4):
        patch, rep = fit_camera(cfg, keys, hero=hero, budget=budget, seed=seed0 + 7919 * i, context=context, min_gain=0.0)
        pb = rep.pop("_problem", None)
        rep.pop("_candidates", None)
        if not rep0:
            rep0 = rep
        if pb is None or not rep.get("ok"):
            return [], rep
        x = x_of(pb, patch)
        ious = [k["iou_after"] for k in rep["keys"]]
        cands.append({"seed": seed0 + 7919 * i, "patch": patch, "x": x, "steps": [sp["step"] for sp in pb.specs],
                      "keys": [{"id": k["id"], "t_s": k["t_s"], "iou": k["iou_after"]} for k in rep["keys"]],
                      "mean_iou": round(float(np.mean(ious)), 3), "min_iou": round(float(min(ious)), 3)})
        if len(cands) >= n and i >= n - 1 and len({tuple(round(v, 1) for v in c["x"]) for c in cands}) >= n:
            break
    cands.sort(key=lambda c: (-c["mean_iou"], c["seed"]))
    kept: list[dict] = []
    for c in cands:
        d = [max(abs(a - b) / max(st, 1e-9) for a, b, st in zip(c["x"], k["x"], c["steps"])) for k in kept]
        if not kept or min(d) > DISTINCT_STEPS:
            c["distance"] = round(min(d), 2) if d else 0.0
            kept.append(c)
        if len(kept) == n:
            break
    out = [{"rank": j, **{k: v for k, v in c.items() if k not in ("x", "steps")}} for j, c in enumerate(kept, 1)]
    rep0["solutions"] = len(out)
    return out, rep0


def fit_scene_n(slug: str, n: int = 5, budget: int = 600) -> tuple[list[dict], dict]:
    """`fit_solutions` for ``scenes/<slug>`` (same loading as `fit_scene`)."""
    from src.agent.layout import load_scene
    from src.core.scene import paths, set_scene
    set_scene(slug)
    p = paths(slug)
    cfg = load_scene(json.loads(p.scene_json.read_text()))
    keys = load_keys(cfg, p.scene_json.parent)
    feats = json.loads(p.features.read_text()) if p.features.exists() else None
    hero, _ = build_hero(cfg)
    context, cnote = build_context(cfg, feats, hero) if hero is not None else (None, "")
    sols, rep = fit_solutions(cfg, keys, n, hero=hero, budget=budget, context=context)
    if cnote:
        rep.setdefault("notes", []).append(cnote)
    return sols, rep


def render_options(raw: dict, cfg: Mapping, keys: Sequence[Mapping], options: Sequence[dict]) -> list[dict]:
    """Real clay frames at the key times for each merge patch in ``options``: ``[{patch, ious, mean}]``. The candidate
    is the COMPLETE scene (``raw`` + patch, resolved like ``common.load_config``): fires.large and the layers stay."""
    import cv2  # noqa: F401
    from src.agent.patch import merge_patch
    from src.core.common import _lines_from_translations
    from src.core.scene import paths
    from src.metrics.silhouette import key_iou
    from src.render_frame import FrameContext
    from src.scene.resolve import resolve
    o = cfg["output"]
    picks = [int(round(float(k["t_s"]) * float(o["fps"]))) % int(o["frames"]) for k in keys]
    scored = []
    for opt in options:
        c = resolve(merge_patch(raw, opt))     # same as common.load_config: resolve + translations
        _lines_from_translations(c, paths().scene_json.with_name("translations.json"))
        ctx = FrameContext(c, stage="viewport")
        ious = []
        for f, k in zip(picks, keys):
            frame = np.ascontiguousarray(ctx.render_viewport(f))
            ious.append(float(key_iou(frame, np.asarray(k["mask"], bool), None)["iou"]))
        scored.append({"patch": opt, "ious": [round(v, 3) for v in ious], "mean": round(float(np.mean(ious)), 3)})
    return scored


def render_scores(raw: dict, cfg: Mapping, keys: Sequence[Mapping], patches: Sequence[dict], free_fn=None) -> list[float] | None:
    """Mean real key IoU of each patch (``{}`` = the current scene); None when the GPU is busy."""
    from src.agent.layout import gpu_is_free
    if not (free_fn or gpu_is_free)():
        return None
    return [r["mean"] for r in render_options(raw, cfg, keys, list(patches))]


def render_check(raw: dict, cfg: Mapping, keys: Sequence[Mapping], patch: dict, candidates: Sequence[dict], free_fn=None) -> dict:
    """Re-score the start and the best candidates with real clay frames at the key times (<= 30 frames). Skipped when
    the GPU is busy. The patch with the best real mean IoU wins (the start included)."""
    from src.agent.layout import gpu_is_free
    if not (free_fn or gpu_is_free)():
        return {"used": False, "reason": "GPU busy (nvidia-smi above 30 % util or 3000 MiB): kept the proxy result"}
    uniq = list(dict.fromkeys(json.dumps(c, sort_keys=True) for c in [patch, *candidates] if c))
    options = [{}] + [json.loads(c) for c in uniq]
    options = options[: max(MAX_RENDER_FRAMES // max(len(keys), 1), 1)]
    scored = render_options(raw, cfg, keys, options)
    best = max(scored, key=lambda r: r["mean"])
    return {"used": True, "frames": len(options) * len(keys), "start": scored[0], "best": best,
            "best_patch": best["patch"], "candidates": len(options) - 1}
