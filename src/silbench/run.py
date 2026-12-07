"""The bench: for each sequence, build a scene, fit the camera to its three keys and measure.

Measured per key: IoU of the fit (the fitter's own proxy, hero + OSM mass), and, from the generator's instance maps,
where the hero lands against where it is drawn (centroid error, and how much it grows from Establish to Reveal).
Per sequence: time, cases the library cannot reach (no landmark, a pending landmark type, a key the fit gives up on).
The fitter is pluggable: `camera-fit` today; `key-fit` (K1) when it exists, so runs stay comparable between versions.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import mapping
from .pack import Sequence, load_pack
from .scene import BuiltScene, available_bases, build_scene, pick_base

IOU_OK = 0.6                  # key_iou_min of src.metrics.silhouette
IOU_NEAR = 0.5                # the +-0.3 s window
CENTROID_TOL = 0.12           # hero centroid error, fraction of the frame diagonal
GROWTH_TOL = 0.35             # |log(growth fit / growth key)| of the hero's height from Establish to Reveal
KEY_FIT_MODULES = ("src.agent.key_fit", "src.keyfit.fit")


@dataclass
class KeyResult:
    id: str
    t_s: float
    iou_before: float | None = None
    iou_after: float | None = None
    meets: bool = False
    unreachable: str | None = None
    hero_dx: float | None = None
    hero_dy: float | None = None
    hero_height_key: float | None = None
    hero_height_fit: float | None = None


@dataclass
class SeqResult:
    scene_id: str
    family: str
    hero: str
    event: str
    split: str
    on_theme: bool
    status: str = "ok"                  # ok | no_landmark | error
    reason: str = ""
    base: str = ""
    region: str = ""
    region_fit: str = ""
    hero_proxy: str = ""
    seconds: float = 0.0
    keys: list[KeyResult] = field(default_factory=list)
    mean_iou: float | None = None
    min_iou: float | None = None
    keys_ok: int = 0
    coherent: bool | None = None
    growth_key: float | None = None
    growth_fit: float | None = None
    gaps: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def reached(self) -> bool:
        return self.status == "ok" and self.keys_ok == len(self.keys) > 0


def get_fitter(name: str):
    """(fit_scene function, id). `auto` = key-fit when present, else camera-fit."""
    import importlib
    if name in ("key-fit", "auto"):
        for mod in KEY_FIT_MODULES:
            try:
                return importlib.import_module(mod).fit_scene, "key-fit"
            except ImportError:
                continue
        if name == "key-fit":
            raise RuntimeError("key-fit (K1) is not in this checkout; use --fitter camera-fit")
    if name in ("camera-fit", "auto"):
        from src.agent.camera_fit import fit_scene
        return fit_scene, "camera-fit"
    raise ValueError(f"unknown fitter {name!r}")


def hero_key_masks(seq: Sequence) -> list[np.ndarray]:
    """bool (960, 540) per key: the hero's instance in the generator's label maps (regenerated from its parameters)."""
    from src.silgen.frame import render_view
    from src.silgen.labels import Recorder
    rec, out = Recorder(), []
    for k in range(3):
        rec.start_frame()
        render_view(seq.city, k, "elevation", rec)
        hero = next(e["id"] for e in rec.table.values() if e["layer"] == "hero")
        out.append(rec.arrays()["instances"] == hero)
    return out


def _shape(m: np.ndarray):
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        return None
    h, w = m.shape
    return xs.mean() / w, ys.mean() / h, (ys.max() - ys.min() + 1) / h


def fit_masks(slug: str) -> list[np.ndarray]:
    """bool (192, 108) per key: the fitted hero as the scene's camera sees it at the key times."""
    from src.agent.camera_fit import build_hero, silhouette
    from src.agent.layout import load_scene
    from src.core.scene import paths, set_scene
    set_scene(slug)
    cfg = load_scene(json.loads(paths(slug).scene_json.read_text(encoding="utf-8")))
    hero, _ = build_hero(cfg)
    o = cfg["output"]
    loop_s = float(o["frames"]) / float(o["fps"])
    size = (108, int(round(108 * o["height"] / o["width"])))
    return [silhouette(cfg, hero, k["t_s"] / loop_s, size) for k in cfg["keys"]] if hero is not None else []


def measure_hero(slug: str, key_masks: list[np.ndarray], res: SeqResult) -> None:
    """Where the fitted hero lands against where it is drawn, at the three key times."""
    import cv2
    from src.agent.camera_fit import build_hero, silhouette
    from src.agent.layout import load_scene
    from src.core.scene import paths, set_scene
    set_scene(slug)
    cfg = load_scene(json.loads(paths(slug).scene_json.read_text(encoding="utf-8")))
    hero, _ = build_hero(cfg)
    if hero is None:
        return
    o = cfg["output"]
    loop_s = float(o["frames"]) / float(o["fps"])
    size = (108, int(round(108 * o["height"] / o["width"])))
    diag = (1.0 + (size[1] / size[0]) ** 2) ** 0.5
    for kr, km in zip(res.keys, key_masks):
        key = cv2.resize(km.astype(np.uint8) * 255, size, interpolation=cv2.INTER_AREA) > 127
        a, b = _shape(key), _shape(silhouette(cfg, hero, kr.t_s / loop_s, size))
        kr.hero_height_key = None if a is None else round(a[2], 3)
        kr.hero_height_fit = None if b is None else round(b[2], 3)
        if a is not None and b is not None:
            kr.hero_dx, kr.hero_dy = round(b[0] - a[0], 3), round(b[1] - a[1], 3)
    k0, k2 = res.keys[0], res.keys[-1]
    if all(v for v in (k0.hero_height_key, k2.hero_height_key, k0.hero_height_fit, k2.hero_height_fit)):
        res.growth_key = round(k2.hero_height_key / k0.hero_height_key, 3)
        res.growth_fit = round(k2.hero_height_fit / k0.hero_height_fit, 3)
    errs = [(k.hero_dx ** 2 + (k.hero_dy * 16 / 9) ** 2) ** 0.5 if k.hero_dx is not None else None for k in res.keys]
    ok_pos = all(e is not None and e < CENTROID_TOL * diag for e in errs)
    ok_growth = res.growth_key is not None and abs(np.log(res.growth_fit / res.growth_key)) < GROWTH_TOL
    res.coherent = bool(ok_pos and ok_growth)


def run_sequence(seq: Sequence, base_slug: str, base_dir: Path, fit_fn, budget: int, fitter_id: str,
                 scenes_dir: Path | None = None) -> SeqResult:
    plan = mapping.plan_for(seq)
    res = SeqResult(seq.scene_id, seq.family, seq.hero, seq.event, seq.split, seq.on_theme, base=base_slug,
                    region=plan.region, region_fit=plan.region_fit, gaps=[f"[{g.ask}] {g.kind} {g.name}" for g in plan.gaps])
    t0 = time.perf_counter()
    try:
        if plan.landmark is None:
            res.status, res.reason = "no_landmark", next((g.text for g in plan.gaps if g.kind == "hero"), "no landmark")
            return res
        built: BuiltScene = build_scene(seq, plan, base_slug, base_dir, scenes_dir)
        res.notes += built.notes
        patch, rep = fit_fn(built.slug, budget=budget)
        res.notes += [n for n in rep.get("notes", [])]
        res.hero_proxy = rep.get("hero", "")
        if not rep.get("ok"):
            res.status, res.reason = "no_landmark", "; ".join(rep.get("notes", [])) or "nothing fitted"
            return res
        if patch:
            from src.agent.patch import apply_patch
            applied = apply_patch(built.slug, patch, cmd=fitter_id)
            if not applied["ok"]:
                res.notes.append("patch refused: " + "; ".join(applied["errors"]))
        for k in rep["keys"]:
            res.keys.append(KeyResult(k["id"], k["t_s"], k["iou_before"], k["iou_after"], bool(k["meets"]),
                                      k.get("unreachable")))
        ious = [k.iou_after for k in res.keys]
        res.mean_iou, res.min_iou = round(float(np.mean(ious)), 3), round(float(min(ious)), 3)
        res.keys_ok = sum(k.meets for k in res.keys)
        measure_hero(built.slug, hero_key_masks(seq), res)
    except Exception as e:                                           # noqa: BLE001 - one sequence never stops the run
        res.status, res.reason = "error", f"{type(e).__name__}: {e}"
    finally:
        res.seconds = round(time.perf_counter() - t0, 1)
    return res


def run_bench(split: str | None = "test", fitter: str = "auto", budget: int = 600, limit: int | None = None,
              only: list[str] | None = None, scenes_dir: Path | None = None) -> dict:
    """Runs the bench and returns {meta, results}. Raises when no base scene with OSM data exists."""
    fit_fn, fitter_id = get_fitter(fitter)
    bases = available_bases()
    if not bases:
        raise RuntimeError("no base scene with OSM data found (presets/silbench/bases.json); run `cli fetch` on one")
    seqs = [s for s in load_pack(split) if not only or s.scene_id in only]
    seqs = seqs[:limit] if limit else seqs
    results = [run_sequence(s, (b := pick_base(s.scene_id, bases)), bases[b], fit_fn, budget, fitter_id, scenes_dir)
               for s in seqs]
    return {"meta": {"split": split, "fitter": fitter_id, "budget": budget, "bases": sorted(bases),
                     "n": len(results)}, "results": [asdict(r) for r in results]}
