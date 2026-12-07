"""The armour column rolling across the open ground in front of the camera.

Two lanes follow the real OSM polyline of the roads named in scene.json::armour.road_names (chained
by endpoint; armour.fallback_path [[x, y], ...] if none is found, else the layer is off). In the Paris
film that is Avenue du General Margueritte, the transverse allee crossing the lower band of the frame
at ~600 m from the camera, so the vehicles are seen side-on. Heavy tanks on the far lane at ~6 km/h, armoured cars overtaking on the near lane at
twice that. Vehicles are spaced exactly v*T along their lane, so after one loop every vehicle
sits where the next one started and the column is perfectly periodic (vehicles enter and
leave at the frame edges). Turret traverse, hull pitch on bumps, tread phase and exhaust
puffs are functions of the distance along the lane, hence periodic too. One tank ploughs
through a heap of boxes around 7 s (the debris is toppled, lies crushed, and sinks away
before the loop point)."""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, MATERIALS, box
from src.core.common import terrain_height
from src.crowds.flow import T, chain_ways, Polyline, GroundProbe, cubes
from src.armour.tanks import heavy_tank, armoured_car, MAT_EXHAUST


class ArmourSystem:
    def __init__(self, cfg, feats, cam0):
        ac = cfg.get("armour", {})
        self.cfg = cfg
        self.enabled = bool(ac.get("enabled", True))
        self.ground = GroundProbe(feats)          # shared with the crowd (rendered ground height)
        names = set(ac.get("road_names", []))
        p = chain_ways(feats, names)
        if p is None and ac.get("fallback_path"):
            p = Polyline([tuple(q) for q in ac["fallback_path"]])
        if p is None:                             # no route in this scene: the layer is off
            self.enabled = False
            p = Polyline([(0.0, 0.0), (1.0, 0.0)])
        if int(ac.get("direction", -1)) < 0:
            p = p.reversed()
        p = p.extended(float(ac.get("extend_before_m", 70.0)), float(ac.get("extend_after_m", 60.0)))
        self.path = p.trimmed(float(ac.get("trim_before_m", 0.0)))
        self.lane_clear_m = float(ac.get("lane_clear_m", 7.5))
        self.tank = heavy_tank()
        self.apc = armoured_car()
        wind = np.array(cfg["smoke"]["wind"] + [0.0], np.float64); wind /= np.linalg.norm(wind) + 1e-9
        self.wind = wind * 1.4
        v_t = float(ac.get("tank_speed_mps", 1.75)); v_a = float(ac.get("apc_speed_mps", 3.5))
        self.hit_t = float(ac.get("debris_hit_s", 7.0))
        # the debris heap sits on the tank lane at a fixed fraction of the (extended) path; the
        # tank phase is chosen so that one hull front reaches it at hit_t
        self.debris_s = float(ac.get("debris_path_fraction", 0.42)) * self.path.L
        self.lamp_centre_s = float(ac.get("searchlight_centre_fraction", 0.5)) * self.path.L
        self.lamp_half_m = float(ac.get("searchlight_half_window_m", 45.0))
        tank_phase = (self.debris_s - self.tank.length / 2 - v_t * self.hit_t) % (v_t * T)
        self.lanes = [
            dict(veh=self.tank, v=v_t, spacing=v_t * T, offset=float(ac.get("tank_lane_offset_m", -3.2)), phase=tank_phase, seed=0.37),
            dict(veh=self.apc, v=v_a, spacing=v_a * T, offset=float(ac.get("apc_lane_offset_m", 3.6)), phase=(tank_phase * 1.7 + 11.0) % (v_a * T), seed=0.61),
        ]
        r = np.random.default_rng(cfg["seed"] + 71)
        self.debris = [(r.uniform(-2.0, 2.0), r.uniform(-1.4, 1.4), r.uniform(0.6, 1.1), r.uniform(0, 3.14), float(r.random()),
                        r.uniform(0.0, 0.45), r.choice([-1.0, 1.0]) * r.uniform(1.6, 3.6), r.uniform(1.5, 4.0)) for _ in range(14)]
        # stack the heap: boxes on two levels
        self.debris = [(dx, dy, sz, rot, sd, delay, lat, fwd, (0.0 if i < 9 else 0.85)) for i, (dx, dy, sz, rot, sd, delay, lat, fwd) in enumerate(self.debris)]
        print(f"[armour] path {self.path.L:.0f} m, tanks every {v_t * T:.1f} m at {v_t * 3.6:.1f} km/h, "
              f"APCs every {v_a * T:.1f} m at {v_a * 3.6:.1f} km/h, debris at s={self.debris_s:.0f}")

    # ------------------------------------------------------------------ kinematics
    def _lane_vehicles(self, lane, tt):
        """Vehicles of one lane at loop time tt: list of dicts (s, x, y, z, heading, pitch, turret)."""
        v, sp = lane["v"], lane["spacing"]
        s_head = lane["phase"] + v * tt
        k0 = math.floor(-s_head / sp)
        out = []
        k = k0
        while True:
            s = s_head + k * sp
            if s > self.path.L:
                break
            if s >= 0:
                x, y, dx, dy = self.path.point(s)
                lx, ly = -dy, dx
                x = float(x + lx * lane["offset"]); y = float(y + ly * lane["offset"])
                heading = math.atan2(float(dy), float(dx))
                pitch = 0.022 * math.sin(2 * math.pi * s / 6.3) + 0.014 * math.sin(2 * math.pi * s / 2.7 + 1.0)
                turret = math.radians(25.0) * math.sin(2 * math.pi * s / sp + lane["seed"] * 6.0)
                z = self.ground(x, y) + 0.05
                out.append(dict(s=float(s), x=x, y=y, z=z, heading=heading, pitch=pitch, turret=turret, veh=lane["veh"], v=v))
            k += 1
        return out

    def vehicles(self, t):
        tt = t % T
        out = []
        for lane in self.lanes:
            out += self._lane_vehicles(lane, tt)
        return out

    def _lamp(self, vh):
        """Searchlight state of a tank as a function of its position: on in the central window,
        sweeping +-55 deg about the direction facing the camera side of the lane."""
        if vh["veh"].kind != "tank":
            return 0.0, 0.0
        s = vh["s"]
        c0, hw = self.lamp_centre_s, self.lamp_half_m
        on = min(max((hw - abs(s - c0)) / 10.0, 0.0), 1.0)
        on = on * on * (3 - 2 * on)
        sweep = 0.95 * math.sin(2 * math.pi * s / (2.0 * self.lanes[0]["spacing"]))
        return on, sweep

    def spotlights(self, t, max_n=3):
        """Turret searchlights sweeping the crowd (format of DroneSystem.spotlights)."""
        pos, dirs, cols = [], [], []
        if not self.enabled:
            return (np.zeros((0, 4), np.float32),) * 3
        for vh in self.vehicles(t):
            on, sweep = self._lamp(vh)
            if on < 0.02:
                continue
            veh = vh["veh"]
            # lamp position follows the turret
            c, s = math.cos(vh["turret"]), math.sin(vh["turret"])
            piv = veh.turret_pivot
            l = veh.lamp_local
            lp = np.array([piv[0] + (l[0] - piv[0]) * c - (l[1] - piv[1]) * s, piv[1] + (l[0] - piv[0]) * s + (l[1] - piv[1]) * c, l[2]])
            p = veh.world_points(lp[None], vh["x"], vh["y"], vh["z"], vh["heading"], vh["pitch"])[0]
            # aim: perpendicular to the lane towards the near (camera) side = left of travel, swept, tilted down
            ang = vh["heading"] + math.pi / 2 + sweep
            d = np.array([math.cos(ang), math.sin(ang), -0.10])
            d /= np.linalg.norm(d)
            pos.append((p[0], p[1], p[2], 90.0)); dirs.append((*d, math.cos(math.radians(7.0))))
            I = 3.2 * on
            cols.append((1.0 * I, 0.92 * I, 0.72 * I, 0.0))
            if len(pos) >= max_n:
                break
        return (np.array(pos, np.float32).reshape(-1, 4), np.array(dirs, np.float32).reshape(-1, 4),
                np.array(cols, np.float32).reshape(-1, 4))

    def positions_xy(self, t):
        """Front and rear points of every vehicle (for crowd repulsion)."""
        pts = []
        for vh in self.vehicles(t):
            c, s = math.cos(vh["heading"]), math.sin(vh["heading"])
            L = vh["veh"].length * 0.32
            pts.append((vh["x"] + c * L, vh["y"] + s * L)); pts.append((vh["x"] - c * L, vh["y"] - s * L))
        return np.array(pts, np.float64).reshape(-1, 2)

    # ------------------------------------------------------------------ geometry
    def vertices(self, t):
        if not self.enabled:
            return np.zeros((0, STRIDE), np.float32)
        tt = t % T
        parts = []
        for vh in self.vehicles(t):
            veh = vh["veh"]
            parts.append(veh.world(vh["x"], vh["y"], vh["z"], vh["heading"], vh["pitch"], vh["turret"], vh["s"], lamp=self._lamp(vh)[0]))
            # exhaust puffs trailing the stacks (positions are functions of s -> periodic)
            ages = 0.15 + 0.45 * np.arange(4)
            tops = veh.world_points(veh.stacks, vh["x"], vh["y"], vh["z"], vh["heading"], vh["pitch"])
            c, s = math.cos(vh["heading"]), math.sin(vh["heading"])
            for top in tops:
                px = top[0] - c * vh["v"] * ages + self.wind[0] * ages + 0.3 * np.sin(vh["s"] * 2.0 + ages * 7.0)
                py = top[1] - s * vh["v"] * ages + self.wind[1] * ages + 0.3 * np.cos(vh["s"] * 1.7 + ages * 5.0)
                pz = top[2] + 0.2 + 1.7 * ages
                size = 0.4 + 0.5 * ages
                parts.append(cubes(px, py, pz, size, MAT_EXHAUST, veh.seed, p0=ages / 2.0))
        parts.append(self.debris_verts(tt))
        return np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)

    def debris_verts(self, tt):
        lane = self.lanes[0]
        x, y, dx, dy = self.path.point(self.debris_s)
        lx, ly = -float(dy), float(dx)
        cx = float(x) + lx * lane["offset"]; cy = float(y) + ly * lane["offset"]
        gz = self.ground(cx, cy)
        heading = math.atan2(float(dy), float(dx))
        parts = []
        for (ox, oy, sz, rot, sd, delay, lat, fwd, lvl) in self.debris:
            a = tt - (self.hit_t + delay)
            # push: 0 -> 1 over 0.6 s starting 0.25 s before the hull front arrives at the box
            push = min(max((a + 0.25) / 0.6, 0.0), 1.0); push = push * push * (3 - 2 * push)
            # the crushed debris sinks away at 13.0-13.8 s and the heap re-forms at 14.2-14.9 s
            if tt > 13.0:
                k = min(max((tt - 13.0) / 0.8, 0.0), 1.0)
                scale = 1.0 - k
                if tt > 14.2:
                    scale = min(max((tt - 14.2) / 0.7, 0.0), 1.0); push = 0.0
            else:
                scale = 1.0
            if scale <= 0.02:
                continue
            fx, fy = math.cos(heading) * fwd, math.sin(heading) * fwd
            px = cx + ox + (fx + lx * lat) * push
            py = cy + oy + (fy + ly * lat) * push
            z0 = gz + lvl * (1.0 - push)
            h = sz * (1.0 - 0.55 * push) * scale
            parts.append(box(px, py, z0, sz * scale, (sz * 0.8) * scale, h, MATERIALS["barricade"], sd, rot=rot + push * 1.1 * (1 if lat > 0 else -1)))
        return np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)

    # ------------------------------------------------------------------ lights
    def lights(self, t, max_n=14):
        """Headlights as warm point lights (one per vehicle, a little ahead of the hull)."""
        if not self.enabled:
            return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)
        pos, col = [], []
        for vh in self.vehicles(t)[:max_n]:
            c, s = math.cos(vh["heading"]), math.sin(vh["heading"])
            L = vh["veh"].length / 2 + 2.0
            I = 1.5 if vh["veh"].kind == "tank" else 1.0
            pos.append((vh["x"] + c * L, vh["y"] + s * L, vh["z"] + 1.6, 16.0))
            col.append((1.0 * I, 0.78 * I, 0.48 * I, 0.0))
            # deck light: cool spill from the hull lamps / searchlight housing so the slab of armour
            # reads as a solid lit block against the warm, noisy crowd around it
            on, _ = self._lamp(vh)
            J = (1.1 + 1.6 * on) if vh["veh"].kind == "tank" else 0.8
            pos.append((vh["x"] - c * 1.0, vh["y"] - s * 1.0, vh["z"] + 4.6, 9.0))
            col.append((0.62 * J, 0.72 * J, 0.95 * J, 0.0))
        return np.array(pos, np.float32).reshape(-1, 4), np.array(col, np.float32).reshape(-1, 4)
