"""Three surveillance quadcopters on independent smooth paths with hover
noise, attitude changes, navigation lights and (drone B) a searchlight.

Paths are authored in screen-space terms relative to the opening camera
(x, y fractions + distance) so composition is explicit; converted to world."""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, MATERIALS, box, beam
from src.core.common import smoothstep, terrain_height


def _screen_to_world(cam, fwd, right, up, vfov, aspect, sx, sy, dist):
    ty = math.tan(vfov / 2)
    tx = ty * aspect
    d = fwd + right * ((sx * 2 - 1) * tx) + up * ((1 - sy * 2) * ty)
    d = d / np.linalg.norm(d)
    return cam + d * dist


def _hermite(p0, p1, t):
    s = t * t * (3 - 2 * t)
    return p0 + (p1 - p0) * s


class DroneSystem:
    """Drones come from the cfg "drones" block: every entry with "pts" is a drone (in block order),

        "<name>": {"pts": [[t, sx, sy, dist], ...]  (screen fractions in the opening frame + distance from the camera),
                   "size": m, "seed": 0..1, "searchlight": bool, ...}
        "sweep":  {"centre": [x, y, z], "amp": [ax, ay], "rate": [wx, wy], "phase": [px, py],
                   "bridge_cross_s": [s0, s1], "approach_s": s, "cross_m": m, "deck_z_m": m}

    The searchlight drones aim at x = cx + ax sin(t wx + px), y = cy + ay cos(t wy + py); when the crowd layer has a
    bridge and the sweep has bridge_cross_s, the beam crosses the bridge gap between s0 and s1. No sweep block: a
    slow sweep of the ground 400 m ahead of the opening camera."""

    def __init__(self, cfg, cam0, fwd, right, up, aspect, bridge=None):
        self.cfg = cfg
        dc = (cfg or {}).get("drones", {}) or {}
        vfov = cam0["vfov"]
        self.d = {}
        for k, p in dc.items():
            if not isinstance(p, dict) or "pts" not in p:
                continue
            wp = [(t, _screen_to_world(cam0["pos"], fwd, right, up, vfov, aspect, sx, sy, dd)) for (t, sx, sy, dd) in p["pts"]]
            self.d[k] = {**p, "search": bool(p.get("searchlight", False)), "wp": wp, "t0": wp[0][0], "t1": wp[-1][0],
                         "seed": float(p.get("seed", 0.5))}
        if bridge is not None:
            g = bridge.get("gap", bridge["mid"])
            self.bridge_mid = np.array([g[0], g[1], 7.6])
            self.bridge_dir = np.array([bridge["dir"][0], bridge["dir"][1], 0.0])
        else:
            self.bridge_mid = self.bridge_dir = None
        sw = dc.get("sweep")
        if sw is None:
            fh = np.array([fwd[0], fwd[1]], np.float64); fh /= np.linalg.norm(fh) + 1e-9
            c = np.asarray(cam0["pos"][:2], np.float64) + fh * 400.0
            sw = {"centre": [float(c[0]), float(c[1]), 5.0], "amp": [60.0, 40.0], "rate": [0.35, 0.27]}
        self.sweep = sw
        if self.bridge_mid is not None and "deck_z_m" in sw:
            self.bridge_mid[2] = float(sw["deck_z_m"])
        self.cam0 = cam0

    def state(self, k, t):
        d = self.d[k]
        wp = d["wp"]
        # piecewise path with eased segments; before t0 extrapolate the first segment (still airborne)
        tt = max(t, d["t0"] - 0.25 * (d["t1"] - d["t0"]))
        pos = None
        for (ta, pa), (tb, pb) in zip(wp[:-1], wp[1:]):
            if tt <= tb or (tb == wp[-1][0]):
                u = (tt - ta) / (tb - ta)
                if u < 0:
                    pos = pa + (pb - pa) * u            # linear extrapolation before the first waypoint
                else:
                    u = min(u, 1.0)
                    e = u * u * (3 - 2 * u) if len(wp) > 2 else u
                    pos = pa + (pb - pa) * e
                vel = (pb - pa) / (tb - ta)
                break
        s = d["seed"] * 37.0
        hover = np.array([math.sin(t * 0.7 + s) * 0.6 + math.sin(t * 1.9 + s * 2) * 0.25,
                          math.cos(t * 0.6 + s * 1.3) * 0.6,
                          math.sin(t * 1.1 + s * 0.7) * 0.45 + math.sin(t * 3.1 + s) * 0.12])
        pos = pos + hover * (0.5 + 0.5 * d["size"])
        yaw = math.atan2(vel[1], vel[0])
        # pitch into motion + stabilisation corrections
        tilt = 0.10 + 0.03 * math.sin(t * 2.3 + s)
        roll = 0.04 * math.sin(t * 1.4 + s * 3.0)
        return pos, yaw, tilt, roll, vel

    def search_target(self, t):
        """Where the searchlight points: sweeps the streets, then (with a bridge) crosses the bridge gap."""
        sw = self.sweep
        (cx, cy, cz), (ax, ay), (wx, wy), (px, py) = sw["centre"], sw["amp"], sw["rate"], sw.get("phase", (0.0, 0.0))
        a = np.array([cx + ax * math.sin(t * wx + px), cy + ay * math.cos(t * wy + py), cz])
        if self.bridge_mid is None or "bridge_cross_s" not in sw:
            return a
        s0, s1 = sw["bridge_cross_s"]
        ap = float(sw.get("approach_s", 1.2))
        bm = self.bridge_mid
        if t < s0 - ap:
            return a
        # approach the bridge, cross the gap at the centre between s0 and s1, continue past it
        w = float(smoothstep(s0 - ap, s0, t))
        across = (t - s0) / (s1 - s0)
        along = self.bridge_dir
        across = min(across, 1.0)
        b = bm + along * ((0.5 - across) * float(sw.get("cross_m", 44.0)))
        return a * (1 - w) + b * w

    def spotlights(self, t):
        pos, dirs, cols = [], [], []
        for k, d in self.d.items():
            if not d["search"] or t < d["t0"] - 0.5:
                continue
            p, yaw, tilt, roll, vel = self.state(k, t)
            tgt = self.search_target(t)
            dv = tgt - p
            dv /= np.linalg.norm(dv)
            cos_half = math.cos(math.radians(6.0))
            pos.append((*p, 1900.0)); dirs.append((*dv, cos_half)); cols.append((1.0, 0.93, 0.80, 0.0))
            cols[-1] = tuple(np.array(cols[-1]) * np.array([2.5, 2.5, 2.5, 1.0]))
        return (np.array(pos, np.float32).reshape(-1, 4), np.array(dirs, np.float32).reshape(-1, 4),
                np.array(cols, np.float32).reshape(-1, 4))

    def vertices(self, t):
        parts = []
        for k in self.d:
            p, yaw, tilt, roll, vel = self.state(k, t)
            S = self.d[k]["size"] / 2.0
            c, s = math.cos(yaw), math.sin(yaw)
            R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
            # tilt about the lateral axis
            ct, st = math.cos(tilt), math.sin(tilt)
            Rt = np.array([[ct, 0, st], [0, 1, 0], [-st, 0, ct]])
            cr, sr = math.cos(roll), math.sin(roll)
            Rr = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
            M = R @ Rt @ Rr
            def W(v):
                return p + M @ np.array(v)
            # central body
            parts.append(self._oriented_box(p, M, (0.0, 0.0, 0.0), (S * 0.55, S * 0.45, S * 0.22), MATERIALS["drone"]))
            # arms + rotors
            for ax, ay in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                a0 = W((ax * S * 0.2, ay * S * 0.2, 0.0)); a1 = W((ax * S * 0.95, ay * S * 0.95, 0.03 * S))
                parts.append(beam(a0, a1, 0.05 * S, MATERIALS["drone"]))
                parts.append(self._oriented_box(W((ax * S * 0.95, ay * S * 0.95, 0.08 * S)), M, (0, 0, 0), (S * 0.5, S * 0.5, 0.015 * S), MATERIALS["drone"]))
                # navigation lights: red on left arms, green on right arms (relative to heading)
                lamp_seed = 0.15 if ay > 0 else 0.5
                parts.append(self._oriented_box(W((ax * S * 0.95, ay * S * 0.95, -0.06 * S)), M, (0, 0, 0), (0.16 * S, 0.16 * S, 0.10 * S), MATERIALS["drone_lamp"], lamp_seed))
            # white tail strobe
            parts.append(self._oriented_box(W((-S * 0.5, 0.0, -0.12 * S)), M, (0, 0, 0), (0.16 * S, 0.16 * S, 0.10 * S), MATERIALS["drone_lamp"], 0.8))
            # gimbal / searchlight housing below
            parts.append(self._oriented_box(W((S * 0.1, 0.0, -0.22 * S)), M, (0, 0, 0), (S * 0.28, S * 0.28, S * 0.22), MATERIALS["drone"]))
            if self.d[k]["search"] and t >= self.d[k]["t0"] - 0.5:
                parts.append(self._oriented_box(W((S * 0.1, 0.0, -0.36 * S)), M, (0, 0, 0), (S * 0.22, S * 0.22, S * 0.06), MATERIALS["drone_lamp"], 0.95))
        return np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)

    @staticmethod
    def _oriented_box(center, M, offset, size, mat, seed=0.0):
        sx, sy, sz = size
        hx, hy, hz = sx / 2, sy / 2, sz / 2
        corners = np.array([[x, y, z] for x in (-hx, hx) for y in (-hy, hy) for z in (-hz, hz)])
        faces = [  # (indices, normal)
            ((0, 1, 3, 2), (-1, 0, 0)), ((4, 6, 7, 5), (1, 0, 0)), ((0, 4, 5, 1), (0, -1, 0)),
            ((2, 3, 7, 6), (0, 1, 0)), ((0, 2, 6, 4), (0, 0, -1)), ((1, 5, 7, 3), (0, 0, 1)),
        ]
        out = []
        wc = (M @ corners.T).T + center + M @ np.array(offset)
        for idx, n in faces:
            nw = M @ np.array(n, dtype=np.float64)
            q = [wc[idx[0]], wc[idx[1]], wc[idx[2]], wc[idx[0]], wc[idx[2]], wc[idx[3]]]
            for v in q:
                out.append((*v, *nw, 0.0, 0.0, mat, seed, 0.0, 0.0))
        return np.array(out, np.float32)
