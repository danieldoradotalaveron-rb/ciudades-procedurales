"""Distant nuclear detonations on the horizon.

    hz = Horizon(cfg)
    hz.vertices(t, cam_pos, right, up)  -> (N,12) float32 FX quads (kinds 49 mushroom / 50 dome / 51 deck ring)
    hz.lights(t)                        -> (pos[N,4] xyz+radius, col[N,4] rgb+kind): ONE kind-2 light, 57 of 450 frames
    hz.sky_flash(t)                     -> (strength 0..1, warmth 0..1) of the fresh flash
    hz.uniforms(t)                      -> {"u_nuke_flash": vec4, "u_nNukeGlow": int, "u_nuke_glow": (3,4) f32}
    hz.describe()                       -> positions (world + screen), timings

Placement is scene data (cfg horizon.old / horizon.fresh). In the Paris scene: two OLD detonations (minutes ago)
stand as small cold mushroom clouds just above the horizon, one at the far left behind the left fire column's
smoke (W, 38 km), one far right behind the city (NNW, 55 km).  They boil
slowly (noise domain on a closed circle, exactly one cycle per loop) and are identical at t = 0 and t = 15.
One FRESH detonation per loop at t0 = 10.2 s, 40 km WNW (screen x 0.17): a 2-frame white pinpoint, a dome
white -> yellow -> deep orange over 1.2 s (kind 50), a young stem + cap forming 1.0-4.5 s (kind 49, maturity
0 -> 0.55) that dims to dull red and fades into the haze; nothing of it is left at 14.7 s, so frames 0 and 450
are identical.  Its light: a kind-2 flash light at the TRUE position (40 km, z 1.5 km, radius 6 km), a sharp
0.2 s white peak then a 1.5 s orange decay (see INTEGRATION.md for the far-facade guard [HL1]).

Billboards are drawn at RENDER_D = 11.5 km (inside the 14 km far plane, behind the 9.5 km far-city band) and
scaled to the apparent size the clouds would have at their true distance (the sizes are art-directed: 12-30 art px).
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng, camera_state
from .common import (STRIDE, KIND_MUSHROOM, KIND_DOME, KIND_RING, SEED_SALT, DECK_Z, LOOP_S, PX_PER_RAD,
                     facing_quads, oriented_quads, frame_of)

ASPECT = 9.0 / 16.0


class Horizon:
    RENDER_D = 11500.0                 # billboard distance (m)
    BASE_Z = 85.0                      # base altitude at RENDER_D: ~14 art px above the geometric horizon, so the stem
                                       # clears the 3-9 km skyline (a 40 km detonation column is kilometres tall anyway)
    # old detonations come from cfg horizon.old: [{"name", "screen_x" (at t=0), "dist_km" (true distance),
    # "height_px" (art px), "maturity", "glow" (glow dome strength)}, ...]; none by default.
    # fresh detonation: cfg horizon.fresh {"screen_x", "dist_m", "z_m", "height_px"} + horizon.fresh_t0_s; these
    # generic defaults put it straight ahead.
    FRESH_SX, FRESH_T0, FRESH_DIST, FRESH_Z = 0.5, 10.2, 40000.0, 1500.0
    FRESH_H_PX = 22.0                  # mature young-cloud height (art px)
    LIGHT_I_PEAK, LIGHT_I_ORANGE, LIGHT_R = 14.0, 7.0, 6000.0
    LIGHT_WHITE = np.array([0.95, 0.97, 1.00])
    LIGHT_ORANGE = np.array([1.00, 0.52, 0.20])
    LIGHT_CUT = 0.15                   # the light is dropped once its intensity falls under this

    def __init__(self, cfg, seed=None):
        self.cfg = cfg
        hc = cfg.get("horizon", {})                     # optional block, see INTEGRATION.md (scene.json need not change)
        self.FRESH_T0 = float(hc.get("fresh_t0_s", self.FRESH_T0))
        fr = hc.get("fresh", {}) or {}
        self.FRESH_SX = float(fr.get("screen_x", self.FRESH_SX))
        self.FRESH_DIST = float(fr.get("dist_m", self.FRESH_DIST))
        self.FRESH_Z = float(fr.get("z_m", self.FRESH_Z))
        self.FRESH_H_PX = float(fr.get("height_px", self.FRESH_H_PX))
        old = [(o.get("name", f"old_{i + 1}"), o["screen_x"], o["dist_km"], o["height_px"], o["maturity"], o["glow"]) for i, o in enumerate(hc.get("old", []))]
        self.light_mult = float(hc.get("light_mult", 1.0))
        self.sky_mult = float(hc.get("sky_mult", 1.0))
        # Integration note (Paris): at the shipped camera (217 m, pitch -7.2) the 5-6 km La Defense skyline reaches art
        # row ~244 in the W/WNW columns while z=85 at 11.5 km sits at row ~271, so the whole 26 px cap was depth-occluded
        # by the towers; that scene sets base_z_m 190 so the stems stay hidden and the caps rise above the skyline.
        self.BASE_Z = float(hc.get("base_z_m", self.BASE_Z))
        self.glow_mult = float(hc.get("glow_mult", 1.0))     # old clouds' sky glow domes (u_nuke_glow strength)
        seed = cfg["seed"] if seed is None else seed
        cam0 = camera_state(cfg, 0.0)
        self.cam0 = cam0["pos"].copy()
        self.yaw = cam0["yaw"]
        self.vfov = cam0["vfov"]
        self.tx = math.tan(self.vfov / 2) * ASPECT
        self.old = []
        for i, (name, sx, dist_km, hpx, mat, glow) in enumerate(old):
            r = rng(seed, SEED_SALT, i)
            d = self._dir(sx)
            h_m = hpx / PX_PER_RAD * self.RENDER_D
            self.old.append({"name": name, "sx": sx, "dir": d, "dist_km": dist_km, "h_px": hpx, "h_m": h_m,
                             "w_m": h_m * 1.15, "maturity": mat, "glow": glow,
                             "pos": np.array([*(self.cam0[:2] + d * self.RENDER_D), self.BASE_Z]),
                             "true_xy": self.cam0[:2] + d * dist_km * 1000.0,
                             "seed": float(r.random()), "phase": float(r.random()), "lobe": 400.0})
        d = self._dir(self.FRESH_SX)
        self.fresh = {"dir": d, "pos": np.array([*(self.cam0[:2] + d * self.RENDER_D), self.BASE_Z]),
                      "true_pos": np.array([*(self.cam0[:2] + d * self.FRESH_DIST), self.FRESH_Z]),
                      "h_m": self.FRESH_H_PX / PX_PER_RAD * self.RENDER_D,
                      "seed": float(rng(seed, SEED_SALT, 10).random())}

    # ------------------------------------------------------------------ helpers
    def _dir(self, sx):
        """Unit horizontal direction of screen column sx (0 left .. 1 right) at t = 0."""
        fwd = np.array([math.cos(self.yaw), math.sin(self.yaw)])
        right = np.array([math.sin(self.yaw), -math.cos(self.yaw)])
        d = fwd + right * (sx - 0.5) * 2.0 * self.tx
        return d / np.linalg.norm(d)

    @staticmethod
    def _ss(a, b, x):
        u = min(max((x - a) / (b - a), 0.0), 1.0)
        return u * u * (3 - 2 * u)

    def age(self, t):
        """Seconds since the fresh detonation (negative before it), loop-wrapped."""
        return (t % LOOP_S) - self.FRESH_T0

    # ------------------------------------------------------------------ fresh flash envelopes
    def _light_env(self, a):
        """(intensity, colour) of the flash light at age a."""
        if a < 0.0 or a > 2.5:
            return 0.0, self.LIGHT_WHITE
        rise = self._ss(0.0, 0.02, a)
        white = self.LIGHT_I_PEAK * (1.0 - 0.45 * self._ss(0.0, 0.2, a)) * (1.0 - self._ss(0.14, 0.26, a))
        orange = self.LIGHT_I_ORANGE * self._ss(0.12, 0.24, a) * math.exp(-max(a - 0.2, 0.0) / 0.45)
        I = rise * (white + orange) * self.light_mult
        col = self.LIGHT_WHITE + (self.LIGHT_ORANGE - self.LIGHT_WHITE) * self._ss(0.10, 0.45, a)
        return I, col

    def sky_flash(self, t):
        """(strength 0..1, warmth 0..1) for u_nuke_flash."""
        a = self.age(t)
        I, _ = self._light_env(a)
        strength = I / (self.LIGHT_I_PEAK * self.light_mult) * self.sky_mult
        if strength < 0.004:
            return 0.0, 0.0
        return float(min(strength, 1.0)), float(self._ss(0.08, 0.5, a))

    def lights(self, t):
        a = self.age(t)
        I, col = self._light_env(a)
        if I < self.LIGHT_CUT:
            return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)
        p = self.fresh["true_pos"]
        pos = np.array([[p[0], p[1], p[2], self.LIGHT_R]], np.float32)
        c = np.array([[*(col * I), 2.0]], np.float32)
        return pos, c

    def light_frames(self):
        return [f for f in range(450) if len(self.lights(f / 30.0)[0])]

    def uniforms(self, t):
        s, w = self.sky_flash(t)
        d = self.fresh["dir"]
        glow = np.zeros((3, 4), np.float32)
        for i, o in enumerate(self.old[:3]):
            glow[i] = (o["dir"][0], o["dir"][1], o["glow"] * self.glow_mult, o["lobe"])
        return {"u_nuke_flash": (float(d[0]), float(d[1]), s, w), "u_nNukeGlow": len(self.old[:3]), "u_nuke_glow": glow}

    @staticmethod
    def apply_uniforms(prog, u):
        """Set the dict from uniforms() on a moderngl program (names the compiler dropped are skipped)."""
        for k, v in u.items():
            if k not in prog:
                continue
            if isinstance(v, np.ndarray):
                prog[k].write(np.ascontiguousarray(v, np.float32).tobytes())
            else:
                prog[k].value = v

    # ------------------------------------------------------------------ geometry
    def vertices(self, t, cam_pos, right, up):
        right = np.asarray(right, np.float64); up = np.asarray(up, np.float64)
        ph = (t / LOOP_S) % 1.0                                   # boil phase: exactly one cycle per loop
        out = []
        # old clouds
        if self.old:
            C = np.array([o["pos"] for o in self.old]); W = np.array([o["w_m"] for o in self.old]); H = np.array([o["h_m"] for o in self.old])
            p0 = np.array([(ph + o["phase"]) % 1.0 for o in self.old])
            p1 = np.array([1000.0 + min(o["maturity"], 0.999) for o in self.old])
            out.append(facing_quads(C, W, H, right, up, KIND_MUSHROOM, [o["seed"] for o in self.old], p0, p1, anchor_bottom=True))
        # fresh detonation
        a = self.age(t)
        f = self.fresh
        hm = f["h_m"]
        if 0.0 <= a < 1.2:                                        # fireball dome
            u = a / 1.2
            size = hm * 0.95                                      # quad = 2 x max radius
            rise = hm * (0.10 + 0.32 * self._ss(0.0, 1.0, u))
            c = f["pos"] + np.array([0.0, 0.0, rise])
            out.append(facing_quads(c[None], [size], [size], right, up, KIND_DOME, [f["seed"]], [u], [1.0]))
        if 1.0 <= a < 4.5:                                        # young stem + cap
            u = (a - 1.0) / 3.5
            mat = 0.55 * self._ss(0.0, 1.0, u)
            op = self._ss(1.0, 1.3, a) * (1.0 - self._ss(3.2, 4.5, a))
            h = hm * (0.45 + 0.55 * self._ss(0.0, 0.8, u))
            out.append(facing_quads(f["pos"][None], [h * 1.15], [h], right, up, KIND_MUSHROOM, [f["seed"] + 0.5],
                                    [(ph + 0.37) % 1.0], [math.floor(op * 1000.0) + mat], anchor_bottom=True))
        if 0.1 <= a < 2.3:                                        # ring on the deck underside
            u = (a - 0.1) / 2.2
            R = 2600.0
            c = np.array([f["pos"][0], f["pos"][1], DECK_Z - 35.0])
            out.append(oriented_quads(c[None], np.array([[R, 0.0, 0.0]]), np.array([[0.0, R, 0.0]]), KIND_RING,
                                      [f["seed"]], [u], [0.55]))
        return np.concatenate(out).astype(np.float32) if out else np.zeros((0, STRIDE), np.float32)

    # ------------------------------------------------------------------ report
    def events(self):
        a0 = self.FRESH_T0
        return {"old": [{"name": o["name"], "screen_x": o["sx"], "true_xy_m": o["true_xy"].round(0).tolist(),
                         "billboard_xyz_m": o["pos"].round(0).tolist(), "distance_km": o["dist_km"], "height_art_px": o["h_px"]}
                        for o in self.old],
                "fresh": {"screen_x": self.FRESH_SX, "t0_s": a0, "frame0": frame_of(a0),
                          "true_xyz_m": self.fresh["true_pos"].round(0).tolist(), "billboard_xyz_m": self.fresh["pos"].round(0).tolist(),
                          "pinpoint_s": (a0, a0 + 2 / 30), "dome_s": (a0, a0 + 1.2), "stem_cap_s": (a0 + 1.0, a0 + 4.5),
                          "ring_s": (a0 + 0.1, a0 + 2.3), "light_frames": self.light_frames(),
                          "sound_physical_arrival_s": a0 + self.FRESH_DIST / 343.0}}

    def describe(self):
        ev = self.events()
        print("[horizon] old detonations:")
        for o in ev["old"]:
            print(f"   {o['name']:28s} screen x {o['screen_x']:.3f}  true {o['true_xy_m']} ({o['distance_km']:.0f} km)  "
                  f"billboard {o['billboard_xyz_m']}  {o['height_art_px']:.0f} art px")
        f = ev["fresh"]
        lf = f["light_frames"]
        print(f"[horizon] fresh: t0 {f['t0_s']} s (frame {f['frame0']}), screen x {f['screen_x']}, true {f['true_xyz_m']}, "
              f"billboard {f['billboard_xyz_m']}")
        print(f"   dome {f['dome_s']}  stem+cap {f['stem_cap_s']}  ring {f['ring_s']}  light frames {lf[0]}-{lf[-1]} ({len(lf)})  "
              f"sound would arrive at {f['sound_physical_arrival_s']:.0f} s (silent in the loop)")
