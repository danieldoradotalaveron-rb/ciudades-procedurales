"""Atmosphere stack (A13): `atmosphere.stack`, layers of air by distance from the camera, in the volumetric pass.

    "atmosphere": {"stack": [
        {"kind": "low_fog", "depth_m": [0, 400], "density": 0.5, "colour": [0.3, 0.32, 0.35], "height_m": 6},
        {"kind": "ash", "depth_m": [20, 600], "density": 0.4, "colour": [0.5, 0.48, 0.45], "fall_mps": 0.6},
        {"kind": "shafts", "depth_m": [50, 1500], "density": 0.7, "colour": [0.55, 0.42, 0.28],
         "azimuth_deg": -30, "elevation_deg": 9},
        {"kind": "haze", "depth_m": [1500, 12000], "density": 0.4, "colour": [0.2, 0.15, 0.11]}]}

depth_m is the slice of every view ray (metres from the camera) the layer occupies. density is 0..1: the opacity the
layer reaches over its whole slice (x 0.85), so 1 is the strongest value that still lets the focus read; it is turned
into an extinction per metre here, so a layer means the same at any depth. colour is the linear RGB it scatters.
Kinds and their own fields:

    haze, smoke_pall        uniform veil (smoke_pall darker by its colour)
    low_fog                 height_m (default 6): thins with height over the ground raster
    dust, ash, snow, rain   drift_mps / fall_mps: moving grain, streaks for rain
    any kind                tint: a multiplier, an RGB triple or a name in TINTS (soot, rust, cold, warm)
    embers                  rise_mps: sparse glowing points (emissive, no extinction)
    shafts                  azimuth_deg (from north, clockwise), elevation_deg: beams around the sun direction

Grain kinds are particles drawn on 4 depth slices of their range, a few pixels wide at any distance (density sets
how many); their motion is loop-periodic (the shader rounds every speed to whole noise periods per loop). Up to MAX_LAYERS layers;
without a stack the pass is unchanged (u_nAtm = 0). The presets in presets/atmospheres carry their stack (applied by
the planes, src/scene/resolve.py) next to the `now` patch of the older global keys.
"""
from __future__ import annotations

import math

import numpy as np

MAX_LAYERS = 8
KINDS = {"haze": 1, "low_fog": 2, "smoke_pall": 3, "dust": 4, "ash": 5, "embers": 6, "snow": 7, "rain": 8, "shafts": 9}
TINTS = {"soot": (0.62, 0.58, 0.54), "rust": (0.85, 0.62, 0.45), "cold": (0.85, 0.92, 1.05), "warm": (1.05, 0.9, 0.75)}


def stack_uniforms(cfg: dict) -> dict:
    stack = (cfg.get("atmosphere") or {}).get("stack") or []
    A, C, D, S = [], [], [], []
    for layer in sorted(stack, key=lambda s: float(s["depth_m"][0]))[:MAX_LAYERS]:
        kind = layer["kind"]
        if kind not in KINDS:
            raise ValueError(f"atmosphere.stack: unknown kind {kind!r}; known: {sorted(KINDS)}")
        d0, d1 = (float(x) for x in layer["depth_m"])
        if d1 <= d0:
            raise ValueError(f"atmosphere.stack {kind}: depth_m must grow, got {layer['depth_m']}")
        dens = min(max(float(layer.get("density", 0.5)), 0.0), 1.0)
        sigma = -math.log(1.0 - 0.85 * dens) / (d1 - d0)
        col = [float(x) for x in layer.get("colour", (0.5, 0.5, 0.5))]
        if "tint" in layer:                                # a multiplier, an RGB triple or a named tint
            t = layer["tint"]
            t = TINTS[t] if isinstance(t, str) else (t, t, t) if isinstance(t, (int, float)) else t
            col = [c * float(k) for c, k in zip(col, t)]
        vz = -float(layer.get("fall_mps", 0.0)) + float(layer.get("rise_mps", 0.0))
        if kind == "rain" and vz == 0.0:
            vz = -9.0
        vh = float(layer.get("drift_mps", 0.0))
        param = float(layer.get("height_m", 6.0))
        A.append((KINDS[kind], d0, d1, sigma))
        C.append((*col, param))
        D.append((0.0, vz, vh, dens))
        az, el = math.radians(float(layer.get("azimuth_deg", 0.0))), math.radians(float(layer.get("elevation_deg", 10.0)))
        S.append((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el), 0.0))
    n = len(A)
    pad = lambda rows: np.asarray(rows + [(0.0,) * 4] * (MAX_LAYERS - n), np.float32)
    return {"u_nAtm": n, "u_atmA": pad(A), "u_atmC": pad(C), "u_atmD": pad(D), "u_atmS": pad(S)}
