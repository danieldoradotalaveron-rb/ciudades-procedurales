"""Synthetic training pairs for the silhouette -> blocking model (K3, PLAN.md "De la silueta al blocking").

For each sample: take a scene that has OSM data, perturb its camera around the authored one (so the built city
still covers the view), drop random blocking proxies (smoke columns, crowd masses, debris, towers) on visible
ground, render the clay class map at 270x480 and derive a key-style silhouette from a random choice of "figure"
classes. Everything a learner needs is saved and the sample is reproducible from its seed:

    <out>/<scene>/<id>.npz   silhouette uint8 (480, 270) 0/255 (black = figure, like the keys)
                             classes uint8 (480, 270) (src/pipeline/classes.py)
    <out>/<scene>/<id>.json  scene, seed, t_norm, camera {look_at_xy, bearing_deg, distance_m, height_m, vfov_deg,
                             yaw_offset_deg}, proxies [...], figure classes

    python -m src.pipeline.synth_data --scenes paris-after-collapse,smoke-barcelona --n 500 --out ~/.cache/pac/keyfit
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import time
from pathlib import Path

import numpy as np

FIGURE_CHOICES = (("landmark",), ("landmark", "smoke"), ("landmark", "people"), ("smoke",), ("landmark", "smoke", "people"),
                  ("building", "landmark"), ("landmark", "detail", "smoke"))


def _base_camera(cfg):
    """The scene camera as look_at xy + bearing / distance (so it can be perturbed uniformly)."""
    from src.core.common import camera_xy
    (cx, cy), (tx, ty) = camera_xy(cfg)
    bearing = math.degrees(math.atan2(cx - tx, cy - ty)) % 360.0
    return {"look_at_xy": [tx, ty], "bearing_deg": bearing, "distance_m": math.hypot(cx - tx, cy - ty),
            "height_m": float(cfg["camera"]["height_m"]), "vfov_deg": float(cfg["camera"]["vfov_deg"]),
            "yaw_offset_deg": float(cfg["camera"].get("yaw_offset_deg", 0.0))}


def _apply_camera(cfg, cam):
    c = cfg["camera"]
    for k in ("lat", "lon", "look_at_lat", "look_at_lon", "look_at", "from"):
        c.pop(k, None)
    c["look_at"] = {"xy": list(cam["look_at_xy"])}
    c["from"] = {"bearing_deg": cam["bearing_deg"], "distance_m": cam["distance_m"]}
    c["height_m"], c["vfov_deg"], c["yaw_offset_deg"] = cam["height_m"], cam["vfov_deg"], cam["yaw_offset_deg"]


def sample_params(base_cam, r):
    cam = dict(base_cam)
    cam["bearing_deg"] = (base_cam["bearing_deg"] + r.uniform(-20, 20)) % 360.0
    cam["distance_m"] = base_cam["distance_m"] * r.uniform(0.75, 1.25)
    cam["height_m"] = base_cam["height_m"] * r.uniform(0.6, 1.4)
    cam["vfov_deg"] = base_cam["vfov_deg"] * r.uniform(0.85, 1.2)
    cam["yaw_offset_deg"] = base_cam["yaw_offset_deg"] + r.uniform(-6, 6)
    ang = r.uniform(0, 2 * math.pi); off = r.uniform(0, 0.15) * base_cam["distance_m"]
    cam["look_at_xy"] = [base_cam["look_at_xy"][0] + off * math.cos(ang), base_cam["look_at_xy"][1] + off * math.sin(ang)]
    return cam


def _proxies(cfg, r, t_norm):
    from src.core.placement import unproject
    out = []
    for _ in range(int(r.integers(1, 6))):
        kind = r.choice(["smoke", "people", "detail", "landmark", "smoke"])
        sx, sy = r.uniform(0.1, 0.9), r.uniform(0.55, 0.95)
        g = unproject(cfg, t_norm, [sx], [sy])[0]
        if np.isnan(g).any():
            continue
        if kind == "smoke":
            out.append({"class": "smoke", "shape": "cone", "x": g[0], "y": g[1], "radius_m": r.uniform(10, 40),
                        "top_radius_m": r.uniform(40, 120), "height_m": r.uniform(80, 320)})
        elif kind == "people":
            out.append({"class": "people", "shape": "box", "x": g[0], "y": g[1], "w_m": r.uniform(20, 120),
                        "d_m": r.uniform(8, 40), "h_m": 2.0, "yaw_deg": r.uniform(0, 180)})
        elif kind == "detail":
            out.append({"class": "detail", "shape": "box", "x": g[0], "y": g[1], "w_m": r.uniform(6, 30),
                        "d_m": r.uniform(6, 30), "h_m": r.uniform(3, 15), "yaw_deg": r.uniform(0, 180)})
        else:
            out.append({"class": "landmark", "shape": "cylinder" if r.random() < 0.5 else "cone", "x": g[0], "y": g[1],
                        "radius_m": r.uniform(8, 30), "top_radius_m": r.uniform(2, 20), "height_m": r.uniform(60, 250)})
    for p in out:
        p["x"], p["y"] = float(p["x"]), float(p["y"])
    return out


def generate(scene: str, n: int, out: Path, seed0: int = 0, res_scale: float = 0.25, log=print):
    os.environ.setdefault("PYOPENGL_PLATFORM", "egl")
    os.environ["SCENE"] = scene
    from src.core.common import load_config
    from src.pipeline.classes import CLASS_ID
    from src.render_frame import FrameContext
    cfg = load_config()
    base = _base_camera(cfg)
    fc = FrameContext(cfg, stage="viewport", res_scale=res_scale)
    d = Path(out).expanduser() / scene
    d.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for i in range(n):
        sid = seed0 + i
        r = np.random.default_rng([sid, 4217])
        for _attempt in range(6):                          # a key needs both figure and ground: 1-70 % black
            cam = sample_params(base, r)
            c = copy.deepcopy(cfg)
            _apply_camera(c, cam)
            fc.cfg = c
            t_norm = float(r.uniform(0, 1))
            prox = _proxies(c, r, t_norm)
            fc.set_proxies(prox)
            frame = int(round(t_norm * int(c["output"]["frames"]))) % int(c["output"]["frames"])
            _, cmap = fc.render_classes(frame)
            fig = FIGURE_CHOICES[int(r.integers(0, len(FIGURE_CHOICES)))]
            sil = np.where(np.isin(cmap, [CLASS_ID[k] for k in fig]), 0, 255).astype(np.uint8)
            if 0.01 <= float((sil == 0).mean()) <= 0.7:
                break
        np.savez_compressed(d / f"{sid:07d}.npz", silhouette=sil, classes=cmap)
        (d / f"{sid:07d}.json").write_text(json.dumps({"scene": scene, "seed": sid, "frame": frame, "camera": cam,
                                                       "proxies": prox, "figure": list(fig)}))
        if (i + 1) % 50 == 0 or i + 1 == n:
            log(f"[synth] {scene}: {i + 1}/{n}  {(time.time() - t0) / (i + 1) * 1000:.0f} ms/sample")
    fc.set_proxies(None)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m src.pipeline.synth_data")
    ap.add_argument("--scenes", required=True, help="comma-separated slugs with OSM data")
    ap.add_argument("--n", type=int, default=100, help="samples per scene")
    ap.add_argument("--out", default="~/.cache/pac/keyfit")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    import subprocess
    import sys
    from src.infer.hooks import render_all
    with render_all("synth_data", 3000):
        for k, s in enumerate(a.scenes.split(",")):
            # one process per scene: each FrameContext owns a GL context and its scene's static geometry
            if len(a.scenes.split(",")) > 1:
                subprocess.run([sys.executable, "-m", "src.pipeline.synth_data", "--scenes", s, "--n", str(a.n),
                                "--out", a.out, "--seed", str(a.seed + k * 1_000_000)], check=True,
                               env={**os.environ, "PAC_SYNTH_CHILD": "1"})
            else:
                generate(s, a.n, Path(a.out), seed0=a.seed)
    return 0


if __name__ == "__main__":
    import sys
    if os.environ.get("PAC_SYNTH_CHILD"):
        ap = argparse.ArgumentParser()
        ap.add_argument("--scenes"); ap.add_argument("--n", type=int); ap.add_argument("--out"); ap.add_argument("--seed", type=int)
        a = ap.parse_args()
        generate(a.scenes, a.n, Path(a.out), seed0=a.seed)
        sys.exit(0)
    sys.exit(main())
