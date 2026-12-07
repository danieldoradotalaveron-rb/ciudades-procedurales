"""Lightning: two cloud-to-ground strikes far behind the tower plus one intra-cloud flicker.

    lx = Lightning(cfg)
    lx.lights(t)          -> (pos[N,4] xyz+radius, col[N,4] rgb+kind) ; kind 2 = "blast flash" (no range cut-off,
                             lights the cloud deck / smoke from below, specular glints) -- the same channel the 8.6 s
                             explosion uses in src/fire/fires.py.  Empty except on the 7 strike frames.
    lx.bolt_vertices(t)   -> (N,12) float32 mat 86 ribbons (empty except on the 6 bolt frames)
    lx.sky_flash(t)       -> 0..1 scalar for the `u_sky_flash` uniform (lighting.frag skyColor + volumetric haze)
    lx.events             -> the timeline (for the audio agent: thunder = t + distance / 343 m/s)

Timeline: scene data (cfg weather.lightning.strikes). The Paris scene (frame = floor(t*30 + 0.5)):
    strike A  t = 4.467 s  frames 134-136  (bolt + sheet flash, cooling, re-strike)   3.20 km NW-W, screen x ~0.22
    strike B  t = 11.867 s frames 356-358                                            4.70 km NW,   screen x ~0.72
    flicker   t = 13.600 s frame  408       intra-cloud, no bolt                      5.6 km N
The 0.55 s opening flash and the 8.6 s blast are left alone (nearest event 2.6 s away).

Geometry: midpoint displacement (6 levels) of a channel from inside the deck (z 700, dim) through its base
(z ~600, where the crack appears) down to z ~150 where it fades out behind the far city; 2-3 branches leave
the channel between 30 and 60 % of its length.  Rendered as camera-facing ribbons (mat 86, thin class),
2.5 m core at 3-5 km = ~1.3 art px (540x960).  Re-strikes reuse the channel (as real ones do).
"""
from __future__ import annotations

import math

import numpy as np

from src.core.common import rng, camera_state
from .common import (STRIDE, MAT_BOLT, SEED_BASE_SALT, frame_of, oriented_quads)

FLASH_COL = np.array([0.62, 0.72, 1.00])
DECK_Z = 620.0                       # lighting.frag DECK_Z


class Lightning:
    # events come from cfg weather.lightning.strikes: [{"name", "t_s", "dist_m" (ahead of the opening camera),
    # "lateral_m" (+ = screen right), "kind": "strike" | "flicker", "main": bool (the loudest, leading strike)}, ...];
    # no strikes configured, no lightning.
    # per frame of the event: (bolt brightness, sky flash, light intensity)
    ENVELOPE = {"strike": [(1.0, 1.0, 1.0), (0.32, 0.42, 0.38), (0.72, 0.68, 0.62)],
                "flicker": [(0.0, 0.26, 0.22)]}
    LIGHT_I = 1.25                     # halved at integration: at 2.5 the wet-ground glints west of the tower blew to white
    LIGHT_R = 800.0

    def __init__(self, cfg, seed=None):
        self.cfg = cfg
        seed = cfg["seed"] if seed is None else seed
        cam0 = camera_state(cfg, 0.0)
        self.cam0 = cam0["pos"]
        yaw = cam0["yaw"]
        fh = np.array([math.cos(yaw), math.sin(yaw), 0.0]); rt = np.array([math.sin(yaw), -math.cos(yaw), 0.0])
        self.events = []
        strikes = ((cfg.get("weather", {}) or {}).get("lightning", {}) or {}).get("strikes", [])
        for i, e in enumerate(strikes):
            name, t, dist, lat, kind, main = e["name"], e["t_s"], e["dist_m"], e["lateral_m"], e["kind"], bool(e.get("main"))
            r = rng(seed, SEED_BASE_SALT, 10 + i)
            ground = self.cam0 + fh * dist + rt * lat
            f0 = frame_of(t)
            nfr = len(self.ENVELOPE[kind])
            ev = {"name": name, "t": t, "t_frame": f0 / 30.0, "frames": list(range(f0, f0 + nfr)), "kind": kind,
                  "main": main, "dist": float(np.hypot(*(ground[:2] - self.cam0[:2]))), "xy": ground[:2].copy(),
                  "thunder_physical_s": t + dist / 343.0, "thunder_cinematic_s": t + (3.0 if main else 2.6)}
            if kind == "strike":
                ev["channel"], ev["branches"] = self._build_channel(r, ground[:2])
            self.events.append(ev)

    # ------------------------------------------------------------------ geometry
    @staticmethod
    def _midpoint(r, a, b, levels, amp):
        pts = [a, b]
        for lv in range(levels):
            out = [pts[0]]
            for p, q in zip(pts[:-1], pts[1:]):
                m = (p + q) * 0.5
                seg = np.linalg.norm(q - p)
                m = m + r.normal(0, 1, 3) * np.array([1.0, 1.0, 0.35]) * seg * amp
                out += [m, q]
            pts = out
        return np.array(pts)

    def _build_channel(self, r, xy):
        top = np.array([xy[0], xy[1], 700.0])
        bot = np.array([xy[0] + r.normal(0, 90), xy[1] + r.normal(0, 90), 150.0])
        main = self._midpoint(r, top, bot, 6, 0.16)
        branches = []
        n = len(main)
        for k in range(int(r.integers(2, 4))):
            i0 = int(r.uniform(0.30, 0.60) * n)
            a = main[i0]
            d = main[min(i0 + 3, n - 1)] - main[max(i0 - 3, 0)]
            d /= np.linalg.norm(d) + 1e-9
            side = np.cross(d, [0, 0, 1.0]); side /= np.linalg.norm(side) + 1e-9
            L = float(r.uniform(0.25, 0.45)) * np.linalg.norm(bot - a)
            b = a + (d * math.cos(0.6) + side * math.sin(0.6) * r.choice([-1, 1])) * L
            br = self._midpoint(r, a, b, 4, 0.18)
            branches.append((br, i0 / n))
        return main, branches

    def _ribbon(self, pts, width, bright, along0, along1, seed, cam_pos):
        P0, P1 = pts[:-1], pts[1:]
        seg = P1 - P0
        L = np.linalg.norm(seg, axis=1, keepdims=True) + 1e-9
        dirn = seg / L
        mid = (P0 + P1) * 0.5
        view = mid - cam_pos[None]
        across = np.cross(dirn, view); across /= np.linalg.norm(across, axis=1, keepdims=True) + 1e-9
        n = len(mid)
        along = along0 + (along1 - along0) * (np.arange(n) + 0.5) / n
        # fade: dim inside the deck (above ~600), bright through the base, fading at the tip
        z = mid[:, 2]
        fade = (0.18 + 0.82 * np.clip((DECK_Z + 10.0 - z) / 60.0, 0, 1)) * np.clip((z - 150.0) / 140.0, 0, 1) ** 0.7
        A = across * width
        B = dirn * (L + 0.6 * width)                              # slight overlap at the joints
        return oriented_quads(mid, A, B, MAT_BOLT, np.full(n, seed, np.float32) + along * 0.37,
                              along.astype(np.float32), (bright * fade).astype(np.float32))

    # ------------------------------------------------------------------ per frame
    def _active(self, t):
        f = frame_of(t)
        for ev in self.events:
            if f in ev["frames"]:
                return ev, ev["frames"].index(f)
        return None, -1

    def sky_flash(self, t):
        ev, k = self._active(t)
        return 0.0 if ev is None else float(self.ENVELOPE[ev["kind"]][k][1])

    def lights(self, t):
        ev, k = self._active(t)
        if ev is None:
            return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)
        I = self.ENVELOPE[ev["kind"]][k][2] * self.LIGHT_I
        pos = np.array([[ev["xy"][0], ev["xy"][1], DECK_Z - 60.0, self.LIGHT_R]], np.float32)
        col = np.array([[*(FLASH_COL * I), 2.0]], np.float32)
        return pos, col

    def bolt_vertices(self, t, cam_pos=None):
        ev, k = self._active(t)
        if ev is None or ev["kind"] != "strike":
            return np.zeros((0, STRIDE), np.float32)
        bright = self.ENVELOPE[ev["kind"]][k][0]
        if bright <= 0.0:
            return np.zeros((0, STRIDE), np.float32)
        cam_pos = self.cam0 if cam_pos is None else np.asarray(cam_pos, np.float64)
        d = ev["dist"]
        w = 2.6 * d / 3200.0                                        # ~1.3 art px core at any distance
        parts = [self._ribbon(ev["channel"], w, bright * 1.0, 0.0, 1.0, 0.11, cam_pos)]
        for j, (br, at) in enumerate(ev["branches"]):
            parts.append(self._ribbon(br, w * 0.65, bright * 0.55, at, 1.0, 0.31 + 0.2 * j, cam_pos))
        return np.concatenate(parts).astype(np.float32)

    def describe(self):
        print("[weather/lightning] events:")
        for ev in self.events:
            print(f"  {ev['name']} {ev['kind']:7s} t={ev['t']:.2f}s frames {ev['frames']}  at ({ev['xy'][0]:.0f},{ev['xy'][1]:.0f}) "
                  f"dist {ev['dist']:.0f} m  thunder physical {ev['thunder_physical_s']:.2f}s "
                  f"(={(ev['thunder_physical_s'] % 15):.2f}s in loop), cinematic {ev['thunder_cinematic_s']:.2f}s")
