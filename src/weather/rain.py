"""Rain for the film camera: streaks in a camera-attached volume (FX kind 43), splash rings on a lit patch of
ground (kind 44; weather.rain_splash_centre, the Champ de Mars in the Paris scene) and three or four faint distant
rain sheets (kind 45).

    rain = Rain(cfg)                                   # seed from cfg["seed"] (1830), salt 86/1
    V = rain.vertices(t, cam_pos, cam_right, cam_fwd, cam_up)   # (N,12) float32, shared layout

Loop closure.  The camera's yaw / pitch are constant (only its position drifts on the closed circle), so
the volume is expressed in the fixed camera frame (right, up, fwd) and attached to cam_pos: a streak's
frame coordinates are (r0, u(t), f0) with u(t) = wrap(u0 - v_u * t, L_u), L_u = v_u * 15 / 2 -- every
streak falls through its own wrap length exactly twice per loop, so u(15) == u(0).  Lateral / depth
positions are static (the wind's lateral component would need quantising to a multiple of L / 15; the
visible slant comes from the streak's drawn direction, which uses the true wind vector).  Splash cycles
are 15 / 36 s (36 per loop); sheet scrolls are integer periods of a tileable noise.

Light.  Rain at night is only visible where light reaches it.  Two cheap terms per streak, both CPU:
(a) physical: LightProbe (large fires, flare, blast) -- near this elevated camera it is ~0, and
(b) screen cheat: brightness near the projected bright anchors (fire columns, flare, blast), so the
streaks read where they cross the lit parts of the frame and vanish over the black sky.  A global
`rain_light` (config "weather": {"rain_light": 0.22}) is the floor (city glow).  The searchlight cones
are left to the shader-side uniform suggested in INTEGRATION.md.
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng
from .common import (LOOP_S, KIND_RAIN, KIND_SPLASH, KIND_SHEET, SEED_BASE_SALT, STRIDE,
                     LightProbe, wind_vec, oriented_quads, facing_quads)

SPLASH_CYCLES = 36                       # per loop -> period 0.4167 s


class Rain:
    def __init__(self, cfg, seed=None, n_streaks=None):
        self.cfg = cfg
        w = cfg.get("weather", {})
        seed = cfg["seed"] if seed is None else seed
        r = rng(seed, SEED_BASE_SALT, 1)
        self.n = int(n_streaks or w.get("rain_streaks", 2400))
        self.rain_light = float(w.get("rain_light", 0.05))
        self.strength = float(w.get("rain_strength", 1.0))
        self.vfov = math.radians(cfg["camera"]["vfov_deg"])
        self.aspect = cfg["output"]["width"] / cfg["output"]["height"]
        self.ty = math.tan(self.vfov / 2); self.tx = self.ty * self.aspect
        wdir, ws = wind_vec(cfg)
        self.wind = wdir * ws * float(w.get("rain_wind_mult", 2.5))     # stronger wind aloft, m/s
        self.probe = LightProbe(cfg)
        # ---- streaks: depth pdf ~ d^1.5 (frustum cross-section grows with d^2; near ones are few & big)
        n = self.n
        u = r.random(n)
        d0, d1 = 10.0, 120.0
        d = (u * (d1 ** 2.5 - d0 ** 2.5) + d0 ** 2.5) ** (1 / 2.5)
        self.f0 = d
        self.r0 = (r.random(n) * 2 - 1) * (d * self.tx * 1.2 + 1.5)
        self.speed = r.uniform(8.0, 9.0, n)
        self.L = self.speed * LOOP_S / 2.0                              # wrap length (60 .. 67.5 m)
        self.u0 = (r.random(n) - 0.5) * self.L
        self.seed = r.random(n)
        self.size = r.uniform(0.8, 1.25, n)                             # drop size -> width / brightness
        # ---- splashes on a lit patch of ground: weather.rain_splash_centre [x, y] + rain_splash_spread_m
        #      (Paris: the Champ de Mars, lit by the barricade fire); no centre, no splashes
        from src.rave.placement import ground_height
        centre = w.get("rain_splash_centre")
        ns = int(w.get("rain_splashes", 140)) if centre is not None else 0
        cx, cy = centre if centre is not None else (0.0, 0.0)
        spread = float(w.get("rain_splash_spread_m", 38.0))
        sx = cx + r.normal(0, spread, ns); sy = cy + r.normal(0, spread, ns)
        self.sp = np.stack([sx, sy, np.asarray(ground_height(sx, sy)) + 0.05], 1)
        self.sphase = r.random(ns)
        self.sseed = r.random(ns)
        # ---- distant rain sheets (camera-facing, built per frame)
        self.sheets = [(1800.0, -0.25, 1.0, 2.0), (2600.0, 0.30, 0.8, 3.0), (3400.0, -0.05, 0.7, 2.0), (4600.0, 0.45, 0.6, 3.0)]

    # ------------------------------------------------------------------ helpers
    def _screen_cheat(self, P, cam_pos, right, up, fwd, t):
        """Brightness from proximity (in the frame) to the projected bright anchors."""
        pos, rad, I = self.probe.lights(t)
        def proj(Q):
            q = Q - cam_pos[None]
            z = q @ fwd
            z = np.where(z < 1.0, 1.0, z)
            return np.stack([(q @ right) / z / self.tx, (q @ up) / z / self.ty], 1)
        a = proj(pos); p = proj(P)
        # anchor weight: intensity x apparent size (radius / distance), sigma widens with the fire size
        dist = np.linalg.norm(pos - cam_pos[None], axis=1)
        wgt = I * np.clip(rad / dist * 12.0, 0.2, 1.0) * 0.7
        sig = np.clip(rad / dist * 6.0, 0.10, 0.35)
        dd = ((p[:, None, :] - a[None]) ** 2).sum(-1)
        return (wgt[None] * np.exp(-dd / (2 * sig[None] ** 2))).sum(1)

    # ----------------------------------------------------------------- vertices
    def streak_vertices(self, t, cam_pos, right, fwd, up):
        n = self.n
        uu = np.mod(self.u0 - self.speed * t + self.L * 0.5, self.L) - self.L * 0.5
        P = cam_pos[None] + right[None] * self.r0[:, None] + up[None] * uu[:, None] + fwd[None] * self.f0[:, None]
        # true fall vector (per streak: own speed, shared wind), drawn direction
        vel = np.zeros((n, 3)); vel[:, 2] = -self.speed; vel += self.wind[None]
        vn = np.linalg.norm(vel, axis=1, keepdims=True)
        vhat = vel / vn
        length = vn[:, 0] * (1.0 / 30.0) * 2.2 * self.size            # ~2 frames of motion blur (reads as streaks, not dots)
        view = P - cam_pos[None]
        across = np.cross(vhat, view); across /= np.linalg.norm(across, axis=1, keepdims=True) + 1e-9
        d = self.f0
        width = np.maximum(0.03, d * 0.0010) * self.size
        axis_a = across * width[:, None]
        axis_b = -vhat * length[:, None]                              # uv.y 0 = head (bottom), 1 = tail
        centers = P - vhat * (length * 0.5)[:, None]
        # light factor: physical + screen cheat + floor
        light = self.probe.factor(P, t) + self._screen_cheat(P, cam_pos, right, up, fwd, t) * 0.9 + self.rain_light
        light *= 0.8 + 0.4 * self.size - 0.2
        # distance fade (far streaks are shorter already; they also get fainter) and overall strength
        fade = np.clip(1.15 - d / 150.0, 0.35, 1.0) * 0.45 * self.strength
        return oriented_quads(centers, axis_a, axis_b, KIND_RAIN, self.seed, light.astype(np.float32), fade.astype(np.float32))

    def splash_vertices(self, t):
        ns = len(self.sp)
        ph = t / LOOP_S * SPLASH_CYCLES + self.sphase
        cyc = np.floor(ph); age = ph - cyc
        c = np.mod(cyc, SPLASH_CYCLES)
        off = np.stack([np.sin(c * 12.9 + self.sseed * 31.0), np.cos(c * 7.3 + self.sseed * 17.0), np.zeros(ns)], 1) * 3.0
        P = self.sp + off
        size = np.full(ns, 1.6)
        light = self.probe.factor(P, t)
        A = np.zeros((ns, 3)); A[:, 0] = size
        B = np.zeros((ns, 3)); B[:, 1] = size
        return oriented_quads(P, A, B, KIND_SPLASH, self.sseed, light.astype(np.float32), age.astype(np.float32))

    def sheet_vertices(self, cam_pos, right, fwd, up):
        fh = np.array([fwd[0], fwd[1], 0.0]); fh /= np.linalg.norm(fh)
        C, W, Hh, sd, p0, p1 = [], [], [], [], [], []
        for i, (dist, lat, op, cyc) in enumerate(self.sheets):
            c = cam_pos + fh * dist + right * (lat * dist * self.tx * 2.0)
            c[2] = 330.0
            C.append(c); W.append(dist * self.tx * 2.6); Hh.append(760.0)
            sd.append(0.13 + 0.21 * i); p0.append(op * self.strength); p1.append(cyc)
        up_w = np.array([0.0, 0.0, 1.0])
        return facing_quads(np.array(C), np.array(W), np.array(Hh), right, up_w, KIND_SHEET, np.array(sd), np.array(p0), np.array(p1))

    def vertices(self, t, cam_pos, cam_right, cam_fwd, cam_up, splashes=True, sheets=True):
        cam_pos = np.asarray(cam_pos, np.float64)
        parts = []
        if sheets:
            parts.append(self.sheet_vertices(cam_pos, cam_right, cam_fwd, cam_up))
        if splashes:
            parts.append(self.splash_vertices(t))
        parts.append(self.streak_vertices(t, cam_pos, cam_right, cam_fwd, cam_up))     # last: nearest, drawn on top
        return np.concatenate(parts).astype(np.float32)

    def describe(self):
        print(f"[weather/rain] {self.n} streaks 10-120 m (wrap 60-67.5 m, 2 falls per loop), {len(self.sp)} splashes "
              f"({SPLASH_CYCLES} cycles/loop), {len(self.sheets)} sheets; wind {self.wind.round(2)} m/s, rain_light {self.rain_light}")
