"""paper_drift: sheets of paper, leaflets and light debris carried by the wind, tumbling as they go.

    "paper_drift": {"count": 160, "wind_deg": 20, "wind_mps": 3.0, "size_m": [0.2, 0.4],
                    "bands": [{"depth_m": [6, 40], "share": 2}, {"depth_m": [40, 140], "share": 1}],
                    "height_m": [0.5, 12], "gust": {"amp_m": 3.0, "cycles": 2, "lift_m": 1.0},
                    "flutter": 0.8, "intensity": 0.45, "colour": [0.78, 0.74, 0.66]}

Instanced FX billboards (FX kind 101, fx.glsl): each sheet follows a wind track whose length is speed x period, with
integer cycles per 15 s loop (1-3) and an alpha fade at both ends of the track, so the loop closes by construction;
gusts, sway and the tumble (the quad narrows as it turns edge-on) are integer harmonics of the loop. Depth bands set
how many sheets sit near, middle and far; `centre` + `radius_m` instead gather them around a world point.
Deterministic from the scene seed. Other uses: ash flakes in a burnt street, petals or blossom in a park,
snow-like soot over a quay (colour and size only).

Parameters (all optional, all in the block): count, wind_deg (0 = to screen right, 90 = away), wind_mps, bands,
near_m / far_m (when no bands), height_m, size_m, flutter 0-1, gust {amp_m, cycles, lift_m}, intensity, colour,
legible_px, centre [x, y] + radius_m, height_ref ("ground" or "camera": what height_m is measured from;
use "camera" for a camera high above the street), enabled.
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng
from src.layers import LibraryLayer, register
from src.layers.library._util import (LOOP_S, STRIDE, anchor_xy, cam_basis, expect, ground_z, legible_size, wind_vector)

KIND = 101


@register
class PaperDrift(LibraryLayer):
    """paper_drift: sheets of paper, leaflets and light debris carried by the wind, tumbling as they go.

    "paper_drift": {"count": 160, "wind_deg": 20, "wind_mps": 3.0, "size_m": [0.2, 0.4],
                    "bands": [{"depth_m": [6, 40], "share": 2}, {"depth_m": [40, 140], "share": 1}],
                    "height_m": [0.5, 12], "gust": {"amp_m": 3.0, "cycles": 2, "lift_m": 1.0},
                    "flutter": 0.8, "intensity": 0.45, "colour": [0.78, 0.74, 0.66]}

Instanced FX billboards (FX kind 101, fx.glsl): each sheet follows a wind track whose length is speed x period, with
integer cycles per 15 s loop (1-3) and an alpha fade at both ends of the track, so the loop closes by construction;
gusts, sway and the tumble (the quad narrows as it turns edge-on) are integer harmonics of the loop. Depth bands set
how many sheets sit near, middle and far; `centre` + `radius_m` instead gather them around a world point.
Deterministic from the scene seed. Other uses: ash flakes in a burnt street, petals or blossom in a park,
snow-like soot over a quay (colour and size only).

Parameters (all optional, all in the block): count, wind_deg (0 = to screen right, 90 = away), wind_mps, bands,
near_m / far_m (when no bands), height_m, size_m, flutter 0-1, gust {amp_m, cycles, lift_m}, intensity, colour,
legible_px, centre [x, y] + radius_m, height_ref ("ground" or "camera": what height_m is measured from;
use "camera" for a camera high above the street), enabled.
    """
    name = "paper_drift"
    fx_kinds = {KIND}
    FX = {"paper_drift": 76}                     # after dust_motes, before the rain

    @classmethod
    def validate(cls, c: dict):
        if not isinstance(c, dict):
            raise ValueError("paper_drift: the block must be an object")
        try:
            expect(c, "count", "int", 0, 5000); expect(c, "wind_deg", "num"); expect(c, "wind_mps", "num", 0.0, 40.0)
            expect(c, "size_m", "pair"); expect(c, "height_m", "pair"); expect(c, "flutter", "num", 0.0, 1.0)
            expect(c, "intensity", "num", 0.0, 4.0); expect(c, "legible_px", "num", 0.0, 20.0)
            expect(c, "near_m", "num", 0.5); expect(c, "far_m", "num", 1.0); expect(c, "radius_m", "num", 0.1)
            expect(c, "bands", "list"); expect(c, "height_ref", "str"); expect(c, "colour", "list"); expect(c, "gust", "dict")
            if c.get("height_ref", "ground") not in ("ground", "camera"):
                raise ValueError("'height_ref' must be 'ground' or 'camera'")
            if "colour" in c and len(c["colour"]) != 3:
                raise ValueError("'colour' must have 3 components")
            for b in c.get("bands", []):
                expect(b, "depth_m", "pair", optional=False); expect(b, "share", "num", 0.0)
            g = c.get("gust", {})
            expect(g, "amp_m", "num", 0.0); expect(g, "cycles", "int", 1, 6); expect(g, "lift_m", "num", 0.0)
        except (ValueError, TypeError) as e:
            raise ValueError(f"paper_drift: {e}") from None

    @classmethod
    def describe(cls) -> dict:
        return {"name": cls.name, "summary": "Paper sheets and light debris drifting on the wind, in depth bands.",
                "block": "paper_drift", "fx_kinds": [KIND], "lights": 0, "spots": 0,
                "params": ["count", "height_ref", "wind_deg", "wind_mps", "bands", "height_m", "size_m", "flutter", "gust",
                           "intensity", "colour", "legible_px", "centre", "radius_m"]}

    def __init__(self, fc):
        super().__init__(fc)
        c = self.cfg[self.name]
        self.validate(c)
        n = int(c.get("count", 160))
        r = rng(self.cfg["seed"], 1101)
        o, f, rt = cam_basis(fc)
        bands = c.get("bands") or [{"depth_m": [c.get("near_m", 8.0), c.get("far_m", 120.0)], "share": 1.0}]
        w = np.array([float(b.get("share", 1.0)) for b in bands]); w = w / w.sum() if w.sum() > 0 else np.ones(len(bands)) / len(bands)
        pick = r.choice(len(bands), size=n, p=w)
        lo = np.array([b["depth_m"][0] for b in bands], np.float64)[pick]
        hi = np.array([b["depth_m"][1] for b in bands], np.float64)[pick]
        d = lo + (hi - lo) * r.random(n)
        lat = (r.random(n) - 0.5) * 2.0 * d * 0.45
        xy = o[None, :] + f[None, :] * d[:, None] + rt[None, :] * lat[:, None]
        if c.get("centre") is not None:
            rad = float(c.get("radius_m", 30.0))
            ang, rr = r.random(n) * 2 * math.pi, rad * np.sqrt(r.random(n))
            xy = np.asarray(c["centre"], np.float64)[None, :2] + np.stack([np.cos(ang), np.sin(ang)], 1) * rr[:, None]
            d = np.linalg.norm(xy - o[None, :], axis=1)
        h_lo, h_hi = c.get("height_m", [0.5, 12.0])
        ref = float(fc.cam0["pos"][2]) if c.get("height_ref", "ground") == "camera" else ground_z(xy[:, 0], xy[:, 1])
        self.base = np.concatenate([xy, (ref + h_lo + (h_hi - h_lo) * r.random(n))[:, None]], 1)
        self.depth = d
        s_lo, s_hi = c.get("size_m", [0.2, 0.4])
        sz = s_lo + (s_hi - s_lo) * r.random(n)
        self.size = legible_size(fc, sz, d, float(c.get("legible_px", 3.0)))
        self.wind = wind_vector(fc, float(c.get("wind_deg", 0.0)))
        self.side = np.array([-self.wind[1], self.wind[0]])
        spd = float(c.get("wind_mps", 3.0)) * (0.7 + 0.6 * r.random(n))
        self.k = r.integers(1, 4, size=n)                         # loop cycles of the track: 1-3
        self.span = spd * LOOP_S / self.k
        self.ph = r.random((n, 4)) * 2 * math.pi
        self.u0 = r.random(n)
        self.flutter_k = r.integers(6, 15, size=n)
        self.sway_k = r.integers(2, 5, size=n)
        g = c.get("gust", {})
        self.gust_amp, self.gust_k, self.gust_lift = float(g.get("amp_m", 2.0)), int(g.get("cycles", 2)), float(g.get("lift_m", 0.8))
        self.flutter = float(c.get("flutter", 0.8))
        self.I = float(c.get("intensity", 0.45))
        self.colour = c.get("colour", [0.78, 0.74, 0.66])
        self.tint = r.random(n)
        self.seed = r.random(n)
        self.aspect = 0.7 + 0.2 * r.random(n)

    def _state(self, t):
        w = 2 * math.pi * t / LOOP_S
        u = (self.u0 + t * self.k / LOOP_S) % 1.0
        env = np.clip(np.minimum(u, 1 - u) / 0.15, 0.0, 1.0)
        env = env * env * (3 - 2 * env)
        along = (u - 0.5) * self.span
        gust = self.gust_amp * np.sin(self.gust_k * w + self.ph[:, 0])
        sway = 0.35 * self.size * 8 * np.sin(self.sway_k * w + self.ph[:, 1])
        xy = (self.base[:, :2] + self.wind[None, :] * (along + gust)[:, None] + self.side[None, :] * sway[:, None])
        z = (self.base[:, 2] + self.gust_lift * np.sin(self.gust_k * w + self.ph[:, 0] + 1.0)
             + 0.25 * np.sin(2 * w + self.ph[:, 2]) * (1 + self.size * 4))
        return np.concatenate([xy, z[:, None]], 1), env, w

    def fx(self, t, v):
        from src.fx.billboards import _quads
        P, env, w = self._state(t)
        if len(P) == 0:
            return {"paper_drift": np.zeros((0, STRIDE), np.float32)}
        cs = np.abs(np.cos(self.flutter_k * w + self.ph[:, 3]))
        wid = self.size * (1.0 - self.flutter * (1.0 - cs) * 0.85)
        hei = self.size / self.aspect * (1.0 - 0.15 * self.flutter * (1.0 - cs))
        p0 = (self.I * env * (0.65 + 0.35 * cs)).astype(np.float32)
        keep = p0 > 1e-3
        if not keep.any():
            return {"paper_drift": np.zeros((0, STRIDE), np.float32)}
        return {"paper_drift": _quads(P[keep], wid[keep], hei[keep], v.right, [KIND] * int(keep.sum()), self.seed[keep],
                                      p0[keep], self.tint[keep], anchor_bottom=False)}
