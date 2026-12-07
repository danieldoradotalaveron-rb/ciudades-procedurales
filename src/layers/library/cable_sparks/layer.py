"""cable_sparks: electric sparks and a cold glow bursting at fixed points (fallen cable ends, transformers, shorted rails).

    "cable_sparks": {"points": [{"xy": [x, y], "h_m": 0.8}, {"fwd_m": 90, "lat_m": -12, "h_m": 5.5}],
                     "bursts_per_loop": 3, "burst_s": [0.4, 1.0], "sparks": 28, "spark_speed_mps": [2, 7],
                     "glow_m": 3.0, "intensity": 1.0, "max_lights": 4, "light_radius_m": 10, "light_intensity": 2.5,
                     "t_s": [4.1, 9.8]}

Short random-ish bursts, pure functions of t and the scene seed: each burst is two to three stuttering flashes (a quick
exponential decay each) with ballistic spark particles (FX kind 103) thrown from the point and a blue-white glow disc
(FX kind 104, additive). Bursts are placed in even slots of the 15 s loop with seed jitter, or at the event times
`t_s` (a list; also per point) so an event recipe such as `cable_spark` can key them; time wraps modulo the loop,
so a burst crossing the seam is continuous. Every burst point also lights the street: at most `max_lights`
(default 4) cool point lights are emitted, the strongest first, declared under the group `cable_sparks` with a TRIM rank
(these lights are dropped early when the 192-light budget is full); no spotlights. Positions: "xy" world point, or
"fwd_m" / "lat_m" ahead of / right of the camera at t = 0; `h_m` above the relief. Other uses: a flickering shop sign, a
welding torch, a damaged substation, a signal flare gun (colour in the shader is fixed cool white-blue).
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng
from src.layers import LibraryLayer, register
from src.layers.library._util import (LOOP_S, STRIDE, anchor_xy, as_times, expect, ground_z, legible_size, loop_dt)

KIND_SPARK, KIND_GLOW = 103, 104
LIFE = (0.25, 0.6)


@register
class CableSparks(LibraryLayer):
    """cable_sparks: electric sparks and a cold glow bursting at fixed points (fallen cable ends, transformers, shorted rails).

    "cable_sparks": {"points": [{"xy": [x, y], "h_m": 0.8}, {"fwd_m": 90, "lat_m": -12, "h_m": 5.5}],
                     "bursts_per_loop": 3, "burst_s": [0.4, 1.0], "sparks": 28, "spark_speed_mps": [2, 7],
                     "glow_m": 3.0, "intensity": 1.0, "max_lights": 4, "light_radius_m": 10, "light_intensity": 2.5,
                     "t_s": [4.1, 9.8]}

Short random-ish bursts, pure functions of t and the scene seed: each burst is two to three stuttering flashes (a quick
exponential decay each) with ballistic spark particles (FX kind 103) thrown from the point and a blue-white glow disc
(FX kind 104, additive). Bursts are placed in even slots of the 15 s loop with seed jitter, or at the event times
`t_s` (a list; also per point) so an event recipe such as `cable_spark` can key them; time wraps modulo the loop,
so a burst crossing the seam is continuous. Every burst point also lights the street: at most `max_lights`
(default 4) cool point lights are emitted, the strongest first, declared under the group `cable_sparks` with a TRIM rank
(these lights are dropped early when the 192-light budget is full); no spotlights. Positions: "xy" world point, or
"fwd_m" / "lat_m" ahead of / right of the camera at t = 0; `h_m` above the relief. Other uses: a flickering shop sign, a
welding torch, a damaged substation, a signal flare gun (colour in the shader is fixed cool white-blue).
    """
    name = "cable_sparks"
    fx_kinds = {KIND_SPARK, KIND_GLOW}
    LIGHTS = {"cable_sparks": 85}
    TRIM = {"cable_sparks": 2}                    # dropped with the engine glows when the light budget is full
    FX = {"cable_sparks": 66}

    @classmethod
    def validate(cls, c: dict):
        if not isinstance(c, dict):
            raise ValueError("cable_sparks: the block must be an object")
        try:
            expect(c, "points", "list", optional=False)
            if not c["points"]:
                raise ValueError("'points' must hold at least one point")
            for p in c["points"]:
                if not isinstance(p, dict) or not ("xy" in p or "fwd_m" in p):
                    raise ValueError("each point needs 'xy' or 'fwd_m' (+ 'lat_m')")
                if "xy" in p and not (isinstance(p["xy"], (list, tuple)) and len(p["xy"]) == 2):
                    raise ValueError("'xy' must be [x, y]")
                expect(p, "h_m", "num", 0.0, 200.0)
            expect(c, "bursts_per_loop", "int", 1, 12); expect(c, "burst_s", "pair"); expect(c, "sparks", "int", 0, 120)
            expect(c, "spark_speed_mps", "pair"); expect(c, "glow_m", "num", 0.1, 30.0); expect(c, "intensity", "num", 0.0, 4.0)
            expect(c, "max_lights", "int", 0, 8); expect(c, "light_radius_m", "num", 1.0, 80.0)
            expect(c, "light_intensity", "num", 0.0, 12.0); expect(c, "legible_px", "num", 0.0, 20.0)
            expect(c, "colour", "list")
            ts = c.get("t_s")
            if ts is not None and (not isinstance(ts, (int, float, list)) or any(not 0 <= x <= 30 for x in as_times(ts))):
                raise ValueError("'t_s' must be a number or a list of times in [0, 30]")
        except (ValueError, TypeError) as e:
            raise ValueError(f"cable_sparks: {e}") from None

    @classmethod
    def describe(cls) -> dict:
        return {"name": cls.name, "summary": "Electric spark bursts and cold glow at given points, optionally keyed to event times.",
                "block": "cable_sparks", "fx_kinds": sorted(cls.fx_kinds), "lights": "<= max_lights (default 4), TRIM rank 2",
                "spots": 0, "params": ["points", "bursts_per_loop", "burst_s", "sparks", "spark_speed_mps", "glow_m",
                                       "intensity", "t_s", "max_lights", "light_radius_m", "light_intensity", "colour",
                                       "legible_px"]}

    def __init__(self, fc):
        super().__init__(fc)
        c = self.cfg[self.name]
        self.validate(c)
        r = rng(self.cfg["seed"], 1103)
        pts = c["points"]
        P = len(pts)
        self.P3 = np.zeros((P, 3))
        for i, p in enumerate(pts):
            xy = anchor_xy(fc, p)
            self.P3[i] = [xy[0], xy[1], float(ground_z(xy[0], xy[1])[0]) + float(p.get("h_m", 1.0))]
        gl = as_times(c.get("t_s"))
        per_point = [as_times(p["t_s"]) if p.get("t_s") is not None else gl for p in pts]
        nb = int(c.get("bursts_per_loop", 3))
        lens = [len(x) if x else nb for x in per_point]
        B = max(lens)
        self.t0 = np.full((P, B), np.nan)
        for i, x in enumerate(per_point):
            if x:
                self.t0[i, :len(x)] = np.asarray(x) + r.random(len(x)) * 0.05
            else:
                self.t0[i, :nb] = ((np.arange(nb) + 0.15 + 0.7 * r.random(nb)) * LOOP_S / nb) % LOOP_S
        self.valid = ~np.isnan(self.t0)
        self.t0 = np.nan_to_num(self.t0, nan=0.0)
        d_lo, d_hi = c.get("burst_s", [0.4, 1.0])
        self.D = d_lo + (d_hi - d_lo) * r.random((P, B))
        self.pulse = np.sort(r.random((P, B, 3)), axis=2) * self.D[..., None] * 0.7
        self.pulse[..., 0] = 0.0
        self.pulse_gain = 0.6 + 0.4 * r.random((P, B, 3))
        S = int(c.get("sparks", 28))
        self.S = S
        self.b_s = r.random((P, B, S)) * self.D[..., None] * 0.8
        self.life = LIFE[0] + (LIFE[1] - LIFE[0]) * r.random((P, B, S))
        sp_lo, sp_hi = c.get("spark_speed_mps", [2.0, 7.0])
        speed = sp_lo + (sp_hi - sp_lo) * r.random((P, B, S))
        az, el = r.random((P, B, S)) * 2 * math.pi, (0.15 + 0.85 * r.random((P, B, S))) * math.pi / 2
        self.vel = np.stack([np.cos(az) * np.cos(el), np.sin(az) * np.cos(el), np.sin(el)], -1) * speed[..., None]
        self.seed = r.random((P, B, S))
        self.gseed = r.random((P, B))
        self.glow = float(c.get("glow_m", 3.0)); self.I = float(c.get("intensity", 1.0))
        self.max_lights = int(c.get("max_lights", 4)); self.l_rad = float(c.get("light_radius_m", 10.0))
        self.l_int = float(c.get("light_intensity", 2.5))
        self.colour = np.asarray(c.get("colour", [0.55, 0.72, 1.0]), np.float64)
        self.legible = float(c.get("legible_px", 3.0))

    def _env(self, t):
        """Flash level (P, B) of every burst at t: the strongest of its stuttering pulses, 0 outside the burst."""
        tau = loop_dt(t, self.t0)                                        # (P, B)
        a = tau[..., None] - self.pulse                                  # (P, B, 3)
        lvl = np.where(a >= 0, self.pulse_gain * np.exp(-np.maximum(a, 0) / 0.09), 0.0).max(-1)
        lvl = np.where(tau < self.D + 0.4, lvl, 0.0)
        return lvl * self.valid, tau

    def lights(self, t):
        if self.max_lights <= 0:
            return {"cable_sparks": (np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32))}
        env, _ = self._env(t)
        e = env.max(1)
        order = np.argsort(-e, kind="stable")[:self.max_lights]
        order = order[e[order] > 0.03]
        pos = np.zeros((len(order), 4), np.float32); col = np.zeros((len(order), 4), np.float32)
        for j, i in enumerate(order):
            pos[j] = (*self.P3[i], self.l_rad)
            col[j, :3] = self.colour * e[i] * self.l_int
        return {"cable_sparks": (pos, col)}

    def fx(self, t, v):
        from src.fx.billboards import _quads
        env, tau = self._env(t)
        out = []
        pi, bi = np.nonzero(env > 0.02)
        if len(pi):
            C = self.P3[pi]
            depth = np.linalg.norm(C - np.asarray(v.pos)[None, :], axis=1)
            g = legible_size(self.fc, self.glow * (0.6 + 0.5 * env[pi, bi]), depth, self.legible * 2)
            fl = 0.75 + 0.25 * np.sin(40.0 * t + self.gseed[pi, bi] * 30.0)
            out.append(_quads(C, g, g, v.right, [KIND_GLOW] * len(pi), self.gseed[pi, bi],
                              (self.I * env[pi, bi] * fl * 0.7).astype(np.float32), np.zeros(len(pi)), anchor_bottom=False))
        if self.S:
            age = tau[..., None] - self.b_s
            live = (age >= 0) & (age < self.life) & self.valid[..., None]
            pi, bi, si = np.nonzero(live)
            if len(pi):
                a = age[pi, bi, si]
                Lf = self.life[pi, bi, si]
                pos = self.P3[pi] + self.vel[pi, bi, si] * a[:, None]
                pos[:, 2] += -0.5 * 9.8 * a * a
                gz = self.P3[pi, 2] - 0.0
                pos[:, 2] = np.maximum(pos[:, 2], gz - 1.0)
                depth = np.linalg.norm(pos - np.asarray(v.pos)[None, :], axis=1)
                s = legible_size(self.fc, np.full(len(a), 0.12), depth, self.legible)
                fall = np.clip(np.abs(self.vel[pi, bi, si, 2] - 9.8 * a) * 0.05, 0.0, 1.5)
                out.append(_quads(pos, s, s * (1.0 + fall), v.right, [KIND_SPARK] * len(a), self.seed[pi, bi, si],
                                  (self.I * (1.0 - a / Lf)).astype(np.float32), (a / Lf).astype(np.float32), anchor_bottom=False))
        return {"cable_sparks": np.concatenate(out) if out else np.zeros((0, STRIDE), np.float32)}
