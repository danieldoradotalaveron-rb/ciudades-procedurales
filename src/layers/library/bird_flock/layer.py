"""bird_flock: flocks that wheel in the sky or burst off the ground at an event time, seen as small dark silhouettes.

    "bird_flock": {"mode": "wheel", "count": 40, "flocks": 2, "anchor": {"fwd_m": 320, "lat_m": 20, "h_m": 70},
                   "radius_m": 60, "spread_m": 14, "cycles": 1, "wingspan_m": 0.5, "flap_hz": 4}
    "bird_flock": {"mode": "takeoff", "count": 60, "anchor": {"fwd_m": 200, "lat_m": -30, "h_m": 12},
                   "t_s": 4.2, "dur_s": 7, "heading_deg": 70, "speed_mps": 11, "climb_mps": 5, "spread_m": 8}

Boids-like analytic motion, a pure function of t: every bird is a flock centre plus an offset with integer-harmonic
breathing and a wing-flap of an integer number of beats per 15 s loop. "wheel": the centre circles `anchor` with an
integer number of orbits per loop (closed by construction). "takeoff": birds leave a perch with a staggered delay
at each event time `t_s` (a number or a list: the time of the `birds_takeoff` event) and fly off along
`heading_deg` (0 = to screen right, 90 = away) while climbing and fading; time wraps modulo the loop, so a flight
that crosses the seam is continuous, and with no `t_s` one time is drawn from the scene seed. Silhouettes only
(FX kind 102, fx.glsl); sizes are raised so a bird covers >= `legible_px` art pixels. `count` is the total per
flock group and scales with density in the plane recipes. Other uses: bats at dusk, drifting embers or insects (size),
a swarm of drones as dark specks.
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng
from src.layers import LibraryLayer, register
from src.layers.library._util import (LOOP_S, STRIDE, anchor_xy, as_times, cam_basis, expect, ground_z, legible_size,
                                      loop_dt, wind_vector)

KIND = 102
MODES = ("wheel", "takeoff")


@register
class BirdFlock(LibraryLayer):
    """bird_flock: flocks that wheel in the sky or burst off the ground at an event time, seen as small dark silhouettes.

    "bird_flock": {"mode": "wheel", "count": 40, "flocks": 2, "anchor": {"fwd_m": 320, "lat_m": 20, "h_m": 70},
                   "radius_m": 60, "spread_m": 14, "cycles": 1, "wingspan_m": 0.5, "flap_hz": 4}
    "bird_flock": {"mode": "takeoff", "count": 60, "anchor": {"fwd_m": 200, "lat_m": -30, "h_m": 12},
                   "t_s": 4.2, "dur_s": 7, "heading_deg": 70, "speed_mps": 11, "climb_mps": 5, "spread_m": 8}

Boids-like analytic motion, a pure function of t: every bird is a flock centre plus an offset with integer-harmonic
breathing and a wing-flap of an integer number of beats per 15 s loop. "wheel": the centre circles `anchor` with an
integer number of orbits per loop (closed by construction). "takeoff": birds leave a perch with a staggered delay
at each event time `t_s` (a number or a list: the time of the `birds_takeoff` event) and fly off along
`heading_deg` (0 = to screen right, 90 = away) while climbing and fading; time wraps modulo the loop, so a flight
that crosses the seam is continuous, and with no `t_s` one time is drawn from the scene seed. Silhouettes only
(FX kind 102, fx.glsl); sizes are raised so a bird covers >= `legible_px` art pixels. `count` is the total per
flock group and scales with density in the plane recipes. Other uses: bats at dusk, drifting embers or insects (size),
a swarm of drones as dark specks.
    """
    name = "bird_flock"
    fx_kinds = {KIND}
    FX = {"bird_flock": 74}

    @classmethod
    def validate(cls, c: dict):
        if not isinstance(c, dict):
            raise ValueError("bird_flock: the block must be an object")
        try:
            expect(c, "mode", "str"); expect(c, "count", "int", 0, 3000); expect(c, "flocks", "int", 1, 12)
            if c.get("mode", "wheel") not in MODES:
                raise ValueError(f"'mode' must be one of {MODES}")
            expect(c, "radius_m", "num", 1.0); expect(c, "spread_m", "num", 0.5); expect(c, "cycles", "int", 1, 4)
            expect(c, "wingspan_m", "num", 0.05, 5.0); expect(c, "flap_hz", "num", 0.5, 12.0)
            expect(c, "dur_s", "num", 0.5, 15.0); expect(c, "speed_mps", "num", 0.0, 60.0)
            expect(c, "climb_mps", "num", 0.0, 40.0); expect(c, "heading_deg", "num"); expect(c, "intensity", "num", 0.0, 1.0)
            expect(c, "legible_px", "num", 0.0, 20.0); expect(c, "gap_m", "num", 0.0)
            expect(c, "anchor", "dict")
            ts = c.get("t_s")
            if ts is not None and not (isinstance(ts, (int, float)) or (isinstance(ts, list) and all(isinstance(x, (int, float)) for x in ts))):
                raise ValueError("'t_s' must be a number or a list of numbers")
            if ts is not None and any(not 0 <= x <= 30 for x in as_times(ts)):
                raise ValueError("'t_s' outside [0, 30]")
        except (ValueError, TypeError) as e:
            raise ValueError(f"bird_flock: {e}") from None

    @classmethod
    def describe(cls) -> dict:
        return {"name": cls.name, "summary": "Flocks wheeling or taking off (event time t_s), dark silhouettes.",
                "block": "bird_flock", "fx_kinds": [KIND], "lights": 0, "spots": 0, "modes": list(MODES),
                "params": ["mode", "count", "flocks", "anchor", "radius_m", "spread_m", "cycles", "t_s", "dur_s",
                           "heading_deg", "speed_mps", "climb_mps", "wingspan_m", "flap_hz", "intensity", "legible_px"]}

    def __init__(self, fc):
        super().__init__(fc)
        c = self.cfg[self.name]
        self.validate(c)
        self.mode = c.get("mode", "wheel")
        r = rng(self.cfg["seed"], 1102)
        nf = int(c.get("flocks", 1))
        n_tot = int(c.get("count", 40))
        self.nf = nf
        per = [n_tot // nf + (1 if i < n_tot % nf else 0) for i in range(nf)]
        self.fid = np.concatenate([np.full(p, i) for i, p in enumerate(per)]).astype(int)
        n = len(self.fid)
        a = c.get("anchor", {})
        o, f, rt = cam_basis(fc)
        gap = float(c.get("gap_m", 70.0))
        A = np.zeros((nf, 3))
        for i in range(nf):
            xy = anchor_xy(fc, a) + rt * (r.random() - 0.5) * 2 * gap * (i > 0) + f * (r.random() - 0.5) * gap * (i > 0)
            A[i] = [xy[0], xy[1], float(ground_z(xy[0], xy[1])[0]) + float(a.get("h_m", 60.0))]
        self.A = A
        self.R = float(c.get("radius_m", 60.0))
        self.spread = float(c.get("spread_m", 14.0))
        self.cycles = int(c.get("cycles", 1))
        self.phi = r.random(nf) * 2 * math.pi
        u = r.normal(size=(n, 3)); u /= np.linalg.norm(u, axis=1, keepdims=True) + 1e-9
        self.off = u * (self.spread * r.random(n) ** 0.6)[:, None] * np.array([1.0, 1.0, 0.45])
        self.ph = r.random((n, 4)) * 2 * math.pi
        self.k = r.integers(1, 4, size=(n, 2))
        self.flap_k = max(1, int(round(float(c.get("flap_hz", 4.0)) * LOOP_S)))
        self.flap_ph = r.random(n)
        span = float(c.get("wingspan_m", 0.5)) * (0.85 + 0.3 * r.random(n))
        self.span = span
        self.legible = float(c.get("legible_px", 4.0))
        self.I = float(c.get("intensity", 0.85))
        self.seed = r.random(n)
        # takeoff
        self.dur = float(c.get("dur_s", 7.0))
        ts = as_times(c.get("t_s"))
        self.times = ts if ts else [float(1.0 + 7.0 * r.random())]
        self.delay = r.random(n) * 0.9
        h = math.radians(float(c.get("heading_deg", 70.0))) + (r.random(n) - 0.5) * math.radians(35)
        self.dir = np.stack([np.cos(h), np.sin(h)], 1)
        self.speed = float(c.get("speed_mps", 11.0)) * (0.8 + 0.4 * r.random(n))
        self.climb = float(c.get("climb_mps", 5.0)) * (0.7 + 0.6 * r.random(n))
        self.curl = (r.random(n) - 0.5) * 2
        self.scatter = np.stack([r.normal(size=n), r.normal(size=n)], 1) * self.spread * 0.5
        self._basis = (f, rt)

    def _positions(self, t):
        """(P (m,3), alpha (m,), index of the bird (m,)) of the visible birds at loop time t."""
        f, rt = self._basis
        w = 2 * math.pi * t / LOOP_S
        if self.mode == "wheel":
            th = self.cycles * w + self.phi[self.fid]
            R = self.R
            rt3, f3 = np.append(rt, 0.0), np.append(f, 0.0)
            C = self.A[self.fid] + rt3[None, :] * (R * np.cos(th))[:, None] + f3[None, :] * (0.5 * R * np.sin(th))[:, None]
            C[:, 2] += 0.12 * R * np.sin(2 * th)
            breathe = 1.0 + 0.3 * np.sin(2 * w + self.ph[:, 3])
            wob = 0.25 * self.spread * np.stack([np.sin(self.k[:, 0] * w + self.ph[:, 0]), np.sin(self.k[:, 1] * w + self.ph[:, 1]),
                                                 0.4 * np.sin(2 * w + self.ph[:, 2])], 1)
            P = C + self.off * breathe[:, None] + wob
            return P, np.full(len(P), self.I), np.arange(len(P))
        Ps, As, Is = [], [], []
        for t0 in self.times:
            tau = loop_dt(t, t0) - self.delay
            live = (tau >= 0) & (tau < self.dur)
            if not live.any():
                continue
            i = np.nonzero(live)[0]
            s = tau[i]
            run = self.speed[i] * s * (0.45 + 0.55 * np.minimum(1.0, s / 2.0))
            xy = (self.A[self.fid[i]][:, :2] + self._ground_scatter(i) + self.dir_world(i) * run[:, None]
                  + self.side_world(i) * (self.curl[i] * 6.0 * np.sin(0.5 * s))[:, None])
            z = self.A[self.fid[i]][:, 2] + self.climb[i] * s ** 1.15 + 0.4 * np.sin(3 * s + self.ph[i, 0])
            Ps.append(np.concatenate([xy, z[:, None]], 1))
            fade = np.clip(s / 0.12, 0, 1) * np.clip((self.dur - s) / (0.3 * self.dur), 0, 1)
            As.append(self.I * fade); Is.append(i)
        if not Ps:
            return np.zeros((0, 3)), np.zeros(0), np.zeros(0, int)
        return np.concatenate(Ps), np.concatenate(As), np.concatenate(Is)

    def _ground_scatter(self, i):
        f, rt = self._basis
        return self.scatter[i, 0:1] * rt[None, :] + self.scatter[i, 1:2] * f[None, :]

    def dir_world(self, i):
        f, rt = self._basis
        return self.dir[i, 0:1] * rt[None, :] + self.dir[i, 1:2] * f[None, :]

    def side_world(self, i):
        d = self.dir_world(i)
        return np.stack([-d[:, 1], d[:, 0]], 1)

    def fx(self, t, v):
        from src.fx.billboards import _quads
        P, a, idx = self._positions(t)
        if len(P) == 0:
            return {"bird_flock": np.zeros((0, STRIDE), np.float32)}
        depth = np.linalg.norm(P - np.asarray(v.pos)[None, :], axis=1)
        span = legible_size(self.fc, self.span[idx], depth, self.legible)
        flap = (self.flap_k * t / LOOP_S + self.flap_ph[idx]) % 1.0
        keep = a > 1e-3
        return {"bird_flock": _quads(P[keep], span[keep], span[keep] * 0.55, v.right, [KIND] * int(keep.sum()),
                                     self.seed[idx][keep], a[keep].astype(np.float32), flap[keep], anchor_bottom=False)}
