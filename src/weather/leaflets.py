"""Propaganda leaflets (FX kind 46 falling, 47 landed).

    lf = Leaflets(cfg, flights)          # flights = FlightSystem (for the aircraft positions at the drop times)
    V  = lf.vertices(t, cam_right, cam_fwd)

Placement is scene data, cfg weather.leaflets:
    "drops":  [{"name", "path" (a dieselpunk path), "t_s", "faction": "east" | "west", "count"}, ...]
              release point = FlightSystem.state(path, t_s)["pos"]
    "close":  {"centre": [x, y], "top_m", "spread_m", "west_fraction"}   close field (count weather.leaflets_close)
    "landed": {"origin": [x, y], "axis_back_deg", "along_m": [a0, a1], "band_fraction", "band_m": [l0, l1],
               "spread_m", "west_fraction"}   flat sheets in lateral bands along an axis (count weather.leaflets_landed)
Missing parts are not built. The Paris scene: D1-D3 from the EAST bombers over the far columns behind the tower,
D4 from the WEST gull-wings over the Seine / Quai Branly; a close field over the Champ de Mars crowd / statue
(70 % EAST) and the landed sheets on the Champ de Mars allees / roads, 15 % skidding downwind in gusts.

Periodicity.  A sheet falling at 1.5-2.5 m/s needs ~150 s for 330 m, ten loops, so the *cloud* is periodic
instead of the sheets: every sheet owns a band of length L = v * 15 m (22-37 m) inside the column and cycles
through it once per loop: z = band_top - ((phase + t/15) mod 1) * L, with alpha fading over the first and
last 15 % of the band (so the wrap is invisible) and near the ground / the release height.  Its horizontal
position follows the wind for its *age* ((top - z) / v) so each column slants downwind, plus a 2 Hz glide
(30 cycles / loop), a 0.2 Hz spiral (3 / loop), and a tumble phase at 1-3 Hz (15-45 / loop); all integer
cycles per loop, so t = 15 == t = 0.  Columns exist for the whole loop (before the drop time too): the
pass of the aircraft re-seeds a cloud that is always there -- a documented compromise.
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.landmarks import leaflet_hits_landmark as leaflet_hits_tower
from src.core.common import rng
from .common import (LOOP_S, KIND_LEAFLET, KIND_LANDED, SEED_BASE_SALT, STRIDE, LightProbe, wind_vec,
                     facing_quads, oriented_quads)

EAST, WEST = 0, 1
FACTIONS = {"east": EAST, "west": WEST}


class Leaflets:
    def __init__(self, cfg, flights, seed=None):
        self.cfg = cfg
        w = cfg.get("weather", {})
        seed = cfg["seed"] if seed is None else seed
        self.probe = LightProbe(cfg)
        wdir, ws = wind_vec(cfg)
        self.wind = wdir * ws * float(w.get("leaflet_wind_mult", 1.6))
        from src.rave.placement import ground_height
        self.ground_height = ground_height
        # ---------------------------------------------------------------- falling fields
        spec = w.get("leaflets", {}) or {}
        drops = [(d["name"], d["path"], d["t_s"], FACTIONS[d["faction"]], d["count"]) for d in spec.get("drops", [])]
        cols = []
        self.drops = []
        for i, (name, ship, t_d, fac, n) in enumerate(drops):
            st = flights.state(ship, t_d) if (flights is not None and ship in flights.d) else {"visible": False}
            if not st.get("visible"):
                continue
            p = np.asarray(st["pos"], np.float64)
            r = rng(seed, SEED_BASE_SALT, 20 + i)
            gz = float(self.ground_height(p[0], p[1]))
            cols.append(self._column(r, p[:2], p[2], gz, n, fac, scale=float(w.get("leaflet_far_scale", 3.5)), spread=5.0))
            self.drops.append({"name": name, "ship": ship, "t": t_d, "faction": "EAST" if fac == EAST else "WEST",
                               "n": n, "pos": p.round(1)})
        # close field (Paris: over the crowd / statue area)
        cl = spec.get("close")
        if cl:
            r = rng(seed, SEED_BASE_SALT, 30)
            n_close = int(w.get("leaflets_close", 2200))
            cx, cy = cl["centre"]
            fac = (r.random(n_close) < float(cl.get("west_fraction", 0.3))).astype(np.float64)
            cols.append(self._column(r, (cx, cy), float(cl["top_m"]), float(self.ground_height(cx, cy)), n_close, fac,
                                     scale=float(w.get("leaflet_close_scale", 4.0)), spread=float(cl["spread_m"]), age_spread=False))
        self.F = {k: np.concatenate([c[k] for c in cols]) for k in cols[0]} if cols else None
        # ---------------------------------------------------------------- landed
        ld = spec.get("landed")
        self.L = None
        if ld:
            r = rng(seed, SEED_BASE_SALT, 31)
            nl = int(w.get("leaflets_landed", 2000))
            back = float(ld["axis_back_deg"]) - 180.0
            axis = np.array([math.cos(math.radians(back)), math.sin(math.radians(back))])
            along = r.uniform(*ld["along_m"], nl)
            # lateral bands (Paris: the allees / side roads, |lat| in 40..82) and the rest spread across the middle
            lat = np.where(r.random(nl) < float(ld["band_fraction"]), r.choice([-1, 1], nl) * r.uniform(*ld["band_m"], nl),
                           r.uniform(-float(ld["spread_m"]), float(ld["spread_m"]), nl))
            nr = np.array([axis[1], -axis[0]])
            xy = axis[None] * along[:, None] + nr[None] * lat[:, None] + np.asarray(ld.get("origin", (0.0, 0.0)), np.float64)[None]
            z = np.asarray(self.ground_height(xy[:, 0], xy[:, 1])) + 0.08
            self.L = {"p": np.c_[xy, z], "yaw": r.uniform(0, 2 * math.pi, nl), "seed": r.random(nl),
                      "fac": (r.random(nl) < float(ld.get("west_fraction", 0.25))).astype(np.float64),
                      "size": r.uniform(0.8, 1.3, nl), "gust": r.random(nl) < 0.15, "gph": r.random(nl)}

    def _column(self, r, xy, top, gz, n, fac, scale, spread, age_spread=True):
        v = r.uniform(1.5, 2.5, n)
        Lb = v * LOOP_S                                              # band length, one cycle per loop
        H = max(top - gz - 5.0, Lb.max() + 1.0)
        band_top = top - r.random(n) * np.maximum(H - Lb, 0.0)
        fac = np.broadcast_to(np.asarray(fac, np.float64), (n,)).copy()
        return {"xy0": np.tile(np.asarray(xy, np.float64), (n, 1)) + r.normal(0, spread, (n, 2)),
                "top": np.full(n, float(top)), "gz": np.full(n, float(gz)), "band_top": band_top, "Lb": Lb, "v": v,
                "phase": r.random(n), "seed": r.random(n), "fac": fac,
                "glide": r.uniform(0.3, 0.7, n) * scale * 0.5, "gph": r.random(n) * 2 * math.pi,
                "spiral": r.uniform(1.0, 3.0, n) * (scale / 5.0), "sph": r.random(n) * 2 * math.pi,
                "tumble_k": r.integers(15, 46, n).astype(np.float64), "tph": r.random(n),
                "w": np.full(n, 0.3 * scale) * r.uniform(0.85, 1.15, n), "h": np.full(n, 0.2 * scale) * r.uniform(0.85, 1.15, n),
                "age_spread": np.full(n, 1.0 if age_spread else 0.0)}

    # ------------------------------------------------------------------ per frame
    def falling_vertices(self, t, cam_right, cam_fwd, cam_pos=None):
        F = self.F
        if F is None:
            return np.zeros((0, STRIDE), np.float32)
        u = np.mod(F["phase"] + t / LOOP_S, 1.0)
        z = F["band_top"] - u * F["Lb"]
        age = (F["top"] - z) / F["v"]
        # glide 2 Hz (30 / loop), spiral 0.2 Hz (3 / loop); the drift grows with the age (turbulent spread)
        wt = 2 * math.pi * t
        side = np.array([self.wind[1], -self.wind[0], 0.0]); side /= np.linalg.norm(side) + 1e-9
        gl = np.sin(wt * 2.0 + F["gph"]) * F["glide"]
        sp = 2 * math.pi * (3.0 * t / LOOP_S) + F["sph"]
        xy = F["xy0"] + self.wind[None, :2] * age[:, None] + side[None, :2] * gl[:, None] \
            + np.stack([np.cos(sp), np.sin(sp)], 1) * F["spiral"][:, None] \
            + np.stack([np.cos(F["sph"]), np.sin(F["sph"])], 1) * (age * 0.12 * F["age_spread"])[:, None]
        P = np.c_[xy, z]
        # alpha: band ends (hide the wrap), near the ground, at the release height
        band = np.clip(u / 0.15, 0, 1) * np.clip((1 - u) / 0.15, 0, 1)
        env = band * np.clip((z - F["gz"] - 2.0) / 14.0, 0, 1) * np.clip((F["top"] - z) / 10.0, 0.05, 1)
        light = self.probe.factor(P, t) + 0.06
        # the tumble phase (p0) and light + faction (p1); brightness carries the envelope (0 -> invisible)
        p0 = np.mod(F["tumble_k"] * t / LOOP_S + F["tph"], 1.0)
        p1 = np.minimum(light * env, 9.5) + 10.0 * F["fac"]
        # tower axis x,y = 0: the volume itself, and any sightline that passes through it
        keep = env > 0.02
        if cam_pos is not None:
            # corners too: a sheet whose centre clears the iron can still paint the silhouette
            keep = keep & ~leaflet_hits_tower(P, cam_pos, cam_right, np.array([0.0, 0.0, 1.0]),
                                              0.5 * F["w"], 0.5 * F["h"])
        up_w = np.array([0.0, 0.0, 1.0])
        return facing_quads(P[keep], F["w"][keep], F["h"][keep], cam_right, up_w, KIND_LEAFLET,
                            F["seed"][keep], p0[keep], p1[keep])

    def landed_vertices(self, t):
        L = self.L
        if L is None:
            return np.zeros((0, STRIDE), np.float32)
        P = L["p"].copy()
        p1 = self.probe.factor(P, t) + 0.05
        # gusts: 15 % of the sheets appear, skid 8 m downwind and settle again, twice per loop
        g = L["gust"]
        ug = np.mod(2.0 * t / LOOP_S + L["gph"], 1.0)
        P[g, :2] += self.wind[None, :2] / (np.linalg.norm(self.wind[:2]) + 1e-9) * (8.0 * ug[g])[:, None]
        vis = np.ones(len(P)); vis[g] = np.sin(math.pi * ug[g]) ** 0.5
        p1 = np.minimum(p1 * vis, 9.5) + 10.0 * L["fac"]
        yaw = L["yaw"] + np.where(g, ug * 3.0, 0.0)
        A = np.stack([np.cos(yaw), np.sin(yaw), np.zeros(len(P))], 1) * (1.0 * L["size"])[:, None]
        B = np.stack([-np.sin(yaw), np.cos(yaw), np.zeros(len(P))], 1) * (0.7 * L["size"])[:, None]
        return oriented_quads(P, A, B, KIND_LANDED, L["seed"], yaw * 0.0, p1)

    def vertices(self, t, cam_right, cam_fwd, cam_pos=None):
        return np.concatenate([self.landed_vertices(t),
                               self.falling_vertices(t, cam_right, cam_fwd, cam_pos)]).astype(np.float32)

    def describe(self):
        nf = 0 if self.F is None else len(self.F['v']); nl = 0 if self.L is None else len(self.L['p'])
        print(f"[weather/leaflets] {nf} falling ({nl} landed); drops:")
        for d in self.drops:
            print(f"  {d['name']} {d['ship']:10s} t={d['t']:.1f}s {d['faction']} n={d['n']} release {tuple(d['pos'])}")
