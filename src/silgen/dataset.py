"""Training pairs for the silhouette -> blocking model (K3), in the layout of src/pipeline/synth_data.py (A17).

    <out>/<domain>/<id:07d>.npz   silhouette uint8 (480, 270) 0/255 (0 = figure, like the keys)
                                  classes     uint8 (480, 270) (src/pipeline/classes.py; 0 = sky = no figure)
                                  instances   uint16 (480, 270), stable ids inside a sequence (0 = background)
                                  layers      uint8 (480, 270), pseudo-depth band 1..8 (0 = background)
    <out>/<domain>/<id:07d>.json  domain, scene, seed, sequence, keyframe, beat, camera (exact), horizon_y_px,
                                  hero_id, objects [{id, name, class, layer, area, bbox}], figure classes
    <out>/manifest.jsonl          one row per pair: id, domain, split, scene_id, family, on_theme, hero, event, keyframe

Domains: `silgen_elevation` (frontal 2D, the user's pack style) and `silgen_perspective` (elevated camera with a
vanishing point). The engine's own pairs (A17) are a third domain, `engine_perspective`, made elsewhere.
Every pair is a pure function of (index, seed0), so the result does not depend on the number of workers. Sequences
come from scene index 36 on: never the 36 scenes of pack_v1. Cameras are jittered around the three beats.
"""
from __future__ import annotations

import argparse
import json
import random
import time
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import persp
from .frame import PHASES, camera_params, render_view
from .labels import Recorder
from .pack import build_scene, extra_scenes, v1_scenes

DOMAINS = ("silgen_elevation", "silgen_perspective")
SPLIT_EDGES = (0.05, 0.10)               # test below the first, validation below the second
H2, W2 = 480, 270


def sequence_of(i: int, seed0: int = 0) -> tuple[int, int]:
    """(scene index, keyframe) of pair i: three consecutive pairs are the three keys of a sequence."""
    return len(v1_scenes()) + seed0 * 1_000_003 + i // 3, i % 3


def domain_of(n: int, mix: tuple[float, float]) -> str:
    u = (zlib.crc32(f"view{n}".encode()) % 10_000) / 10_000
    return DOMAINS[0] if u < mix[0] / sum(mix) else DOMAINS[1]


def split_of(n: int) -> str:
    u = (zlib.crc32(f"split{n}".encode()) % 10_000) / 10_000
    return "test" if u < SPLIT_EDGES[0] else "val" if u < SPLIT_EDGES[1] else "train"


def jitter(phase: dict, view: str, r: random.Random) -> dict:
    p = dict(phase)
    if view == "perspective":
        p["cam_z"] = max(0.0, p["cam_z"] + r.uniform(-150, 150))
        p["cam_h"] = p["cam_h"] * r.uniform(0.85, 1.15)
        p["horizon_y"] = int(min(330, max(260, p["horizon_y"] + r.uniform(-15, 15))))
        p["cam_x"] = p["cam_x"] + r.uniform(-40, 40)
    else:
        p["zoom"] = round(p["zoom"] * r.uniform(0.85, 1.15), 3)
        p["cam_dx"] = p["cam_dx"] + r.randint(-70, 70)
        p["cam_y"] = p["cam_y"] + r.randint(-30, 30)
    return p


def make_pair(i: int, seed0: int = 0, mix: tuple[float, float] = (1.0, 1.0), themes: str = "on") -> dict:
    """Arrays and metadata of pair i (no file written)."""
    n, k = sequence_of(i, seed0)
    scene = build_scene(n, extra_scenes(1, n, themes)[0])
    view = "perspective" if domain_of(n, mix) == DOMAINS[1] else "elevation"
    phase = jitter((persp.PHASES if view == "perspective" else PHASES)[k], view, random.Random(zlib.crc32(f"j{n}.{k}".encode()) + seed0))
    rec = Recorder()
    # the table must list the objects of the whole sequence so ids match across keys: draw the other keys first
    for kk in range(3):
        if kk != k:
            rec.start_frame()
            render_view(scene, kk, view, rec)
    rec.start_frame()
    im, ph = render_view(scene, k, view, rec, phase)
    a = rec.arrays()
    sil = np.asarray(im)[::2, ::2]
    arrays = {"silhouette": sil, "classes": a["classes"][::2, ::2], "instances": a["instances"][::2, ::2],
              "layers": a["layers"][::2, ::2]}
    cam = camera_params(scene, k, view, phase)
    ids, counts = np.unique(arrays["instances"], return_counts=True)
    byid = {e["id"]: (name, e) for name, e in rec.table.items()}
    objs = []
    for oid, c in zip(ids.tolist(), counts.tolist()):
        if oid:
            ys, xs = np.nonzero(arrays["instances"] == oid)
            name, e = byid[oid]
            objs.append({"id": oid, "name": name, "class": e["class"], "layer": e["layer"], "area": c,
                         "bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]})
    meta = {"domain": DOMAINS[1] if view == "perspective" else DOMAINS[0], "id": i, "seed": seed0, "scene_id": scene["scene_id"],
            "sequence": n, "family": scene["family"], "hero": scene["hero"], "event": scene["event"], "keyframe": k + 1,
            "beat": ph["label"], "split": split_of(n), "camera": cam, "horizon_y_px": cam["horizon_y_px"],
            "hero_id": next(e["id"] for e in rec.table.values() if e["layer"] == "hero"),
            "figure_classes": sorted({o["class"] for o in objs}), "objects": objs}
    return {"arrays": arrays, "meta": meta}


def _write(args) -> dict:
    i, out, seed0, mix, themes = args
    pair = make_pair(i, seed0, mix, themes)
    m = pair["meta"]
    d = Path(out) / m["domain"]
    d.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(d / f"{i:07d}.npz", **pair["arrays"])
    (d / f"{i:07d}.json").write_text(json.dumps(m, ensure_ascii=False) + "\n", encoding="utf-8")
    from .families import on_theme
    return {k: m[k] for k in ("id", "domain", "split", "scene_id", "family", "hero", "event", "keyframe")} | {
        "on_theme": on_theme(m["family"])}


def generate(out: Path | str, n_pairs: int, seed0: int = 0, workers: int = 1, mix=(1.0, 1.0), themes: str = "on",
             start: int = 0, log=print) -> list[dict]:
    """Writes pairs start .. start+n_pairs-1 and manifest.jsonl (rows sorted by id, whatever the worker count)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(i, str(out), seed0, tuple(mix), themes) for i in range(start, start + n_pairs)]
    t0 = time.perf_counter()
    if workers > 1:
        with ProcessPoolExecutor(workers) as ex:
            rows = list(ex.map(_write, jobs, chunksize=16))
    else:
        rows = [_write(j) for j in jobs]
    rows.sort(key=lambda r: r["id"])
    mf = out / "manifest.jsonl"
    old = [json.loads(l) for l in mf.read_text().splitlines()] if mf.exists() else []
    merged = {r["id"]: r for r in old + rows}
    mf.write_text("".join(json.dumps(merged[k]) + "\n" for k in sorted(merged)), encoding="utf-8")
    log(f"{len(rows)} pairs in {time.perf_counter() - t0:.0f} s ({workers} workers) -> {out}")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.silgen.dataset", description=__doc__.split("\n")[0])
    ap.add_argument("--n", type=int, required=True, help="number of pairs")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--mix", default="1,1", help="elevation,perspective weights of the two domains")
    ap.add_argument("--themes", choices=("on", "all"), default="on")
    ap.add_argument("--start", type=int, default=0, help="first pair index (to resume or shard)")
    a = ap.parse_args(argv)
    generate(a.out, a.n, a.seed, a.workers, tuple(float(x) for x in a.mix.split(",")), a.themes, a.start)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
