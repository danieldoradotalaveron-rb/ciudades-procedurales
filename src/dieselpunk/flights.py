"""Flight choreography for the dieselpunk layer, modelled on DroneSystem.

Paths are authored as screen-space waypoints in the OPENING frame
(t, sx, sy, dist) -- fractions of the frame + distance from the camera -- so
composition is explicit, then converted to world metres. Aircraft fly straight
eased legs between waypoints (heading / pitch follow the velocity); formations
are body-frame offsets from the leader. The airship hangs on a closed 15 s
drift so frame 449 flows into frame 0.

    fs = FlightSystem(cfg, cam0, fwd, right, up, aspect)
    fs.vertices(t)   -> (N,12) float32, all aircraft + airship geometry at time t
    fs.spotlights(t) -> (pos[N,4] xyz+range, dir[N,4] xyz+cos_half, col[N,4])  airship searchlights
    fs.lights(t)     -> (pos[N,4] xyz+radius, col[N,4] rgb+0)                   engine glow
    fs.state(name,t) -> dict(pos, yaw, pitch, roll, vel, visible)

The paths are scene data (cfg dieselpunk.paths). Example, the Paris scene (15 s, 450 frames @ 30 fps):
  0.8- 9.4  EAST bomber 1, left->right far behind the tower (~1.54 km, ~330 m)
  2.6-12.0  EAST bomber 2, same track, further and a little higher (~1.74 km)
  3.8- 8.6  EAST fighter vic, left->right at ~1.24 km, ~245 m, passing under the airship
  9.8-14.3  WEST gull-wing vic, right->left mid-distance (~1.0 -> 0.86 km), shallow dive
 11.3-14.7  WEST flying wing, right->left at ~1.1 km, fast
  0 - 15    WEST surveillance airship over the right bank by the Trocadero, ~300 m,
            closed drift, two searchlights sweeping the esplanade and the river
Nothing but the airship (and the drones of DroneSystem) is on screen at the
signature peak (8.0 s) over the smoke profiles themselves; the bombers cross
above the tower top at that moment.
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE
from . import geom as G
from .aircraft import place
from .materials import EAST, WEST


def _screen_to_world(cam, fwd, right, up, vfov, aspect, sx, sy, dist):
    ty = math.tan(vfov / 2)
    tx = ty * aspect
    d = fwd + right * ((sx * 2 - 1) * tx) + up * ((1 - sy * 2) * ty)
    d = d / np.linalg.norm(d)
    return cam + d * dist


FACTIONS = {"east": EAST, "west": WEST}


def _faction(v):
    return FACTIONS[v.lower()] if isinstance(v, str) else int(v)


class FlightSystem:
    """Flights come from cfg["dieselpunk"]["paths"] (an ordered dict, name -> spec); no paths, no flights.

    Open path:   {"kind", "faction" ("east" / "west"), "seed", "rps", "pts": [[t, sx, sy, dist], ...],
                  "formation": [[x back<0, y port, z], ...] (body frame), "attitude": [roll_amp, pitch_off] (rad),
                  "sound": {...} (read by src.audio.machines)}
    Closed path: {"kind", "faction", "seed", "rps", "centre": [sx, sy, dist], "drift": [ax, ay, az], "closed": true,
                  "attitude", "searchlights": {"housings": [[x, y, z], ...], "targets": [{"centre": [x, y, z],
                  "amp": [ax, ay], "rate": [wx, wy], "phase": [px, py]}, ...], "range_m", "cone_deg", "colour", "gain"}}
    A searchlight target sweeps x = cx + ax sin(t wx + px), y = cy + ay cos(t wy + py) on the ground (world metres).
    """

    def __init__(self, cfg, cam0, fwd, right, up, aspect, enabled=None):
        self.cfg = cfg or {}
        dp = self.cfg.get("dieselpunk", {}) if isinstance(self.cfg, dict) else {}
        self.paths = {k: dict(p, faction=_faction(p.get("faction", EAST))) for k, p in (dp.get("paths") or {}).items()}
        self.enabled = set(enabled if enabled is not None else dp.get("flights", list(self.paths)))
        self.scale = float(dp.get("scale", 1.0))
        vfov = cam0["vfov"]
        self.cam0 = cam0
        self.fwd, self.right, self.up, self.aspect = fwd, right, up, aspect
        self.d = {}
        for k, p in self.paths.items():
            if p.get("closed"):
                sx, sy, dd = p["centre"]
                c = _screen_to_world(cam0["pos"], fwd, right, up, vfov, aspect, sx, sy, dd)
                self.d[k] = {**p, "centre_w": c}
                continue
            wp = [(t, _screen_to_world(cam0["pos"], fwd, right, up, vfov, aspect, sx, sy, dd)) for (t, sx, sy, dd) in p["pts"]]
            self.d[k] = {**p, "wp": wp, "t0": wp[0][0], "t1": wp[-1][0]}

    # ------------------------------------------------------------------ paths
    def state(self, k, t):
        d = self.d[k]
        roll_amp, pitch_off = d.get("attitude", (0.0, 0.0))
        s = d["seed"] * 41.0
        if d.get("closed"):
            # airship: slow closed ellipse (one lap per film), heading along screen-right, broadside to camera
            th = 2 * math.pi * (t / 15.0)
            ax, ay, az = d["drift"]
            ty = math.tan(self.cam0["vfov"] / 2) * self.aspect * 2 * d["centre"][2]
            pos = (d["centre_w"] + self.right * (ax * ty * math.sin(th)) + self.fwd * (ay * ty * (1 - math.cos(th)))
                   + np.array([0, 0, az * 0.5 * math.sin(th + 0.7)]))
            base_yaw = math.atan2(self.right[1], self.right[0])
            # attitude wobble on harmonics of the 15 s loop so frame 450 == frame 0 exactly
            yaw = base_yaw + 0.07 * math.sin(th) + 0.02 * math.sin(2 * th + s)
            pitch = 0.012 * math.sin(th + s) + 0.01 * math.cos(th)
            roll = 0.01 * math.sin(2 * th + s)
            vel = self.right * (ax * ty * math.cos(th) * 2 * math.pi / 15.0)
            return {"pos": pos, "yaw": yaw, "pitch": pitch, "roll": roll, "vel": vel, "visible": True}
        wp = d["wp"]
        margin = 0.35
        visible = (d["t0"] - margin) <= t <= (d["t1"] + margin)
        if not visible:
            return {"visible": False}
        pos = None
        for (ta, pa), (tb, pb) in zip(wp[:-1], wp[1:]):
            if t <= tb or tb == wp[-1][0]:
                u = (t - ta) / (tb - ta)
                vel = (pb - pa) / (tb - ta)
                if len(wp) > 2 and 0.0 <= u <= 1.0:
                    e = u * u * (3 - 2 * u)
                    pos = pa + (pb - pa) * e
                    vel = vel * (6 * u * (1 - u))
                else:
                    pos = pa + (pb - pa) * u            # straight legs extrapolate before / after
                break
        # gentle turbulence / station keeping
        wob = np.array([math.sin(t * 0.8 + s) * 0.6, math.cos(t * 0.65 + s * 1.3) * 0.6, math.sin(t * 1.1 + s * 0.7) * 1.2])
        pos = pos + wob
        vh = math.hypot(vel[0], vel[1])
        yaw = math.atan2(vel[1], vel[0])
        pitch = math.atan2(vel[2], vh) + pitch_off
        roll = roll_amp * math.sin(t * 0.55 + s)
        return {"pos": pos, "yaw": yaw, "pitch": pitch, "roll": roll, "vel": vel, "visible": True}

    def _ships(self, t):
        """Yield (kind, faction, seed, pos, yaw, pitch, roll, prop_phase) for every airframe at time t."""
        for k in self.paths:
            if k not in self.enabled:
                continue
            d = self.d[k]
            st = self.state(k, t)
            if not st["visible"]:
                continue
            Mrot = G.rot_matrix(st["yaw"], st["pitch"], st["roll"])
            for i, off in enumerate(d.get("formation", [(0, 0, 0)])):
                p = st["pos"] + Mrot @ np.asarray(off, np.float64)
                seed = (d["seed"] + 0.173 * i) % 1.0
                # wingmen lag slightly in roll
                roll = st["roll"] * (1.0 - 0.25 * i) + 0.02 * math.sin(t * (2 * math.pi / 15.0) * 3 + i * 2.0)   # loop-periodic
                phase = (t * d["rps"] + seed) % 1.0
                yield k, i, d["kind"], d["faction"], seed, p, st["yaw"], st["pitch"], roll, phase

    # --------------------------------------------------------------- geometry
    def vertices(self, t):
        parts = []
        for k, i, kind, faction, seed, p, yaw, pitch, roll, phase in self._ships(t):
            parts.append(place(kind, p, yaw, pitch, roll, self.scale, faction, phase, 1.0, seed))
        return np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)

    # ----------------------------------------------------------------- lights
    @staticmethod
    def search_targets(spec, t):
        """Ground targets (world metres) of a craft's searchlights at time t, one per spec["targets"] entry."""
        out = []
        for g in spec.get("targets", []):
            (cx, cy, cz), (ax, ay), (wx, wy), (px, py) = g["centre"], g["amp"], g["rate"], g.get("phase", (0.0, 0.0))
            out.append(np.array([cx + ax * math.sin(t * wx + px), cy + ay * math.cos(t * wy + py), cz]))
        return out

    def spotlights(self, t):
        pos, dirs, cols = [], [], []
        for k, d in self.d.items():
            sl = d.get("searchlights")
            if not sl or k not in self.enabled:
                continue
            st = self.state(k, t)
            if not st["visible"]:
                continue
            Mrot = G.rot_matrix(st["yaw"], st["pitch"], st["roll"])
            housings = [np.array(h, np.float64) for h in sl.get("housings", [])]
            rng_m, cos_half = float(sl.get("range_m", 1700.0)), math.cos(math.radians(float(sl.get("cone_deg", 4.5))))
            g = float(sl.get("gain", 2.2))
            for h, tgt in zip(housings, self.search_targets(sl, t)):
                p = st["pos"] + Mrot @ (h * self.scale)
                dv = tgt - p
                dv /= np.linalg.norm(dv)
                pos.append((*p, rng_m))
                dirs.append((*dv, cos_half))
                cols.append((*sl.get("colour", (1.0, 0.95, 0.85)), 0.0))
                cols[-1] = tuple(np.array(cols[-1]) * np.array([g, g, g, 1.0]))
        return (np.array(pos, np.float32).reshape(-1, 4), np.array(dirs, np.float32).reshape(-1, 4),
                np.array(cols, np.float32).reshape(-1, 4))

    def lights(self, t):
        """Dim engine-glow point lights (one per airframe) + the airship gondola lamp."""
        pos, col = [], []
        for k, i, kind, faction, seed, p, yaw, pitch, roll, phase in self._ships(t):
            jet = kind in ("west_gull", "west_flying_wing")
            if kind == "airship":
                pos.append((*(p + G.rot_matrix(yaw, pitch, roll) @ np.array([8.0, 0.0, -12.5])), 90.0))
                col.append((0.9, 0.7, 0.45, 0.0))
                continue
            fl = 0.8 + 0.2 * math.sin(t * 9.0 + seed * 30.0)
            r = {"east_bomber": 70.0, "east_fighter": 35.0, "west_gull": 45.0, "west_flying_wing": 50.0}[kind]
            c = np.array([0.55, 0.70, 1.0]) * 0.45 if jet else np.array([1.0, 0.45, 0.14]) * 0.6
            pos.append((*p, r))
            col.append((*(c * fl), 0.0))
        return np.array(pos, np.float32).reshape(-1, 4), np.array(col, np.float32).reshape(-1, 4)

    # ------------------------------------------------------------------ debug
    def describe(self, t):
        rows = []
        for k, i, kind, faction, seed, p, yaw, pitch, roll, phase in self._ships(t):
            rows.append(f"{k:12s}#{i} {kind:17s} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:6.1f}) yaw={math.degrees(yaw):6.1f} "
                        f"pitch={math.degrees(pitch):5.1f} roll={math.degrees(roll):5.1f} dist={np.linalg.norm(p - self.cam0['pos']):6.0f}")
        return "\n".join(rows)
