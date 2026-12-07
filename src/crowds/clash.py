"""Clashes (reyertas) at the police lines (scene.json crowds.fronts) on the crowd's open space.

Each Front is a shield wall (mat 23) with two rows of police (mat 22) behind it, facing a
mass of protesters. Per frame it produces:
  * line displacement: the wall advances in jolts, then is pushed back before the loop point
  * charges: pairs of officers break out, run ~12 m into the crowd and re-form (2-3 s)
  * falls: protesters go down, lie prone (p1 > 0.5 flips the silhouette), are dragged, get up
  * projectiles: tiny boxes (mat 72) on parabolas from the crowd towards the wall, ~25/s
  * Molotovs: ember streak -> ground fire burst (flame/wisp billboards, point light)
  * tear-gas canisters landing in the crowd (grey cloud; the scatter itself is applied by
    the crowd system to every agent within 60 m)
All timings are read from src/events.py; everything is periodic over the 15 s loop."""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, MATERIALS, beam
from src.core.ground import ground_height as terrain_height   # the shared rendered ground (src/core/ground.py)
from src.events import GAS_TIMES, CHARGE_TIMES, MOLOTOV_TIMES
from src.fx.billboards import _quads, KIND_FLAME, KIND_WISP, KIND_EMBER, KIND_ASH
from src.crowds.flow import T, window, staircase, cubes

MAT_PHONE, MAT_CLOTH, MAT_PROJECTILE = 70, 71, 72


class Front:
    """A police line: centre c (world xy), facing f (unit, towards the protesters), lateral g."""

    def __init__(self, fid, c, f, half_w, r, ground, rows=3, charge_time=None, gas_time=None):
        self.fid = fid
        self.c = np.asarray(c, np.float64)
        self.f = np.asarray(f, np.float64) / np.linalg.norm(f)
        self.g = np.array([-self.f[1], self.f[0]])
        self.half_w = float(half_w)
        self.rows = rows
        self.charge_time = charge_time
        self.gas_time = gas_time
        self.r = r
        self.z = float(ground(self.c[0], self.c[1]))
        self.police_idx = None          # slice of agent indices (set by the builder)
        self.charge_pairs = []          # list of (agent indices, heading offset)
        self.steps = tuple(sorted(float(x) for x in (r.uniform(1.8, 3.0), r.uniform(5.4, 6.6), r.uniform(9.0, 10.2))))

    # ------------------------------------------------------------ layout
    def police_layout(self):
        """(x, y, kind, row, col) for the formation; shields in front, police behind."""
        cols = int(self.half_w * 2 / 1.15)
        xs, ys, kinds, rows, colsv = [], [], [], [], []
        for i in range(self.rows):
            for j in range(cols):
                off_g = (j - cols / 2 + 0.5) * 1.15 + self.r.normal(0, 0.08)
                off_f = -i * 1.7 + self.r.normal(0, 0.12)
                p = self.c + self.g * off_g + self.f * off_f
                xs.append(p[0]); ys.append(p[1]); kinds.append(23 if i == 0 else 22); rows.append(i); colsv.append(j)
        return np.array(xs), np.array(ys), np.array(kinds, np.float32), np.array(rows), np.array(colsv)

    def gas_point(self):
        return self.c + self.f * self.r.uniform(13, 19) + self.g * self.r.uniform(-self.half_w * 0.5, self.half_w * 0.5)

    # ------------------------------------------------------------ per-frame scalars
    def advance(self, tt):
        """Signed displacement of the wall along f: jolts forward, shoved back before the loop."""
        a = staircase(tt, self.steps, 1.25, 0.55)
        u = np.clip((tt - 13.0) / 1.5, 0.0, 1.0)
        return a - 3.75 * (u * u * (3 - 2 * u))

    def charge_env(self, tt):
        if self.charge_time is None:
            return 0.0
        return float(window(tt, self.charge_time, 1.0, 0.45, 1.5))


class ClashSystem:
    def __init__(self, cfg, fronts, r):
        self.cfg = cfg
        self.fronts = fronts
        self.r = r
        cc = cfg["crowds"]
        self.proj_rate = float(cc.get("projectiles_per_s", 25.0))
        self.falls = []            # dicts: idx, t0, dirx, diry
        self._build_projectiles()
        self._build_molotovs()
        self._build_gas()

    # ------------------------------------------------------------ setup helpers
    def _build_projectiles(self):
        r = self.r
        P = []
        for fr in self.fronts:
            n = int(self.proj_rate * T)
            for i in range(n):
                t0 = (i + r.random()) * T / n
                src = fr.c + fr.f * r.uniform(9.0, 30.0) + fr.g * r.uniform(-fr.half_w, fr.half_w)
                dst = fr.c - fr.f * r.uniform(-2.0, 7.0) + fr.g * r.uniform(-fr.half_w * 1.1, fr.half_w * 1.1)
                tf = r.uniform(1.25, 1.85)
                P.append((t0, src[0], src[1], dst[0], dst[1], tf, r.random(), fr.z))
        self.P = np.array(P, np.float64) if P else np.zeros((0, 8))

    def _build_molotovs(self):
        r = self.r
        self.molotovs = []
        if not self.fronts:
            return
        for t0, fid in MOLOTOV_TIMES:
            fr = self.fronts[fid % len(self.fronts)]
            src = fr.c + fr.f * r.uniform(14.0, 22.0) + fr.g * r.uniform(-fr.half_w * 0.7, fr.half_w * 0.7)
            dst = fr.c + fr.f * r.uniform(-1.5, 4.0) + fr.g * r.uniform(-fr.half_w * 0.8, fr.half_w * 0.8)
            self.molotovs.append(dict(t0=float(t0), src=src, dst=dst, tf=1.45, z=fr.z, seed=float(r.random())))

    def _build_gas(self):
        self.gas = []
        if not self.fronts:
            return
        for k, t0 in enumerate(GAS_TIMES):
            fr = self.fronts[k % len(self.fronts)]
            g = fr.gas_point()
            # the last canister has less time before the loop point: shorter envelope
            run, hold, back = (2.3, 0.6, 3.2) if t0 + 6.5 < T else (1.8, 0.3, 1.4)
            self.gas.append(dict(t0=float(t0), x=float(g[0]), y=float(g[1]), z=fr.z, run=run, hold=hold, back=back,
                                 front=fr.fid, seed=float(self.r.random())))

    def add_falls(self, cands, r, n_per_front=12):
        """Choose protesters near each front that will fall / be dragged during the film."""
        for fr in self.fronts:
            idx = cands[fr.fid]
            if len(idx) == 0:
                continue
            pick = r.choice(idx, size=min(n_per_front, len(idx)), replace=False)
            for i in pick:
                t0 = r.uniform(0.2, 6.3)
                ang = r.normal(0, 0.5)
                d = np.array([math.cos(ang) * fr.f[0] - math.sin(ang) * fr.f[1], math.sin(ang) * fr.f[0] + math.cos(ang) * fr.f[1]])
                self.falls.append((int(i), float(t0), float(d[0]), float(d[1])))
        self.fall_idx = np.array([f[0] for f in self.falls], np.int64)
        self.fall_t0 = np.array([f[1] for f in self.falls])
        self.fall_dir = np.array([[f[2], f[3]] for f in self.falls]).reshape(-1, 2)

    # ------------------------------------------------------------ per-frame agent modifiers
    def police_displacement(self, tt, n_agents):
        """(dx, dy) arrays for the police of every front (line advance + charging pairs)."""
        dx = np.zeros(n_agents); dy = np.zeros(n_agents)
        for fr in self.fronts:
            if fr.police_idx is None:
                continue
            a = float(fr.advance(tt))
            dx[fr.police_idx] += fr.f[0] * a; dy[fr.police_idx] += fr.f[1] * a
            e = fr.charge_env(tt)
            if e > 0:
                for idx, ang, dist in fr.charge_pairs:
                    cx, sx = math.cos(ang), math.sin(ang)
                    d = (fr.f[0] * cx - fr.f[1] * sx, fr.f[0] * sx + fr.f[1] * cx)
                    dx[idx] += d[0] * dist * e; dy[idx] += d[1] * dist * e
        return dx, dy

    def charger_positions(self, tt, px, py):
        """World positions of currently charging officers (for crowd repulsion)."""
        out = []
        for fr in self.fronts:
            if fr.charge_env(tt) > 0.05:
                for idx, ang, dist in fr.charge_pairs:
                    out.append(np.stack([px[idx], py[idx]], axis=1))
        return np.concatenate(out) if out else np.zeros((0, 2))

    def apply_falls(self, tt, px, py, w, h, p1, walk):
        """Falling / prone / dragged protesters. Modifies arrays in place."""
        if len(self.falls) == 0:
            return
        idx = self.fall_idx
        a = tt - self.fall_t0
        active = (a >= 0) & (a < 8.4)
        if not active.any():
            return
        idx = idx[active]; a = a[active]; d = self.fall_dir[active]
        # 0-0.4 fall, 0.4-3.4 prone, 3.4-5.9 dragged, 5.9-6.4 getting up, 6.4-8.4 walking back
        fall = np.clip(a / 0.4, 0, 1)
        up = np.clip((a - 5.9) / 0.5, 0, 1)
        prone = fall * (1.0 - up)                       # 0 upright .. 1 prone
        w[idx] = 0.6 + 1.2 * prone
        h[idx] = 1.8 - 1.2 * prone
        p1[idx] = prone
        drag = np.clip((a - 3.4) / 2.5, 0, 1) * 3.2
        back = np.clip((a - 6.4) / 2.0, 0, 1)
        disp = drag * (1.0 - back * back * (3 - 2 * back))
        px[idx] += d[:, 0] * disp; py[idx] += d[:, 1] * disp
        walk[idx] *= (1.0 - prone)

    # ------------------------------------------------------------ per-frame geometry
    def projectile_verts(self, tt):
        P = self.P
        if len(P) == 0:
            return np.zeros((0, STRIDE), np.float32)
        tau = (tt - P[:, 0]) % T
        alive = tau < P[:, 5]
        if not alive.any():
            return np.zeros((0, STRIDE), np.float32)
        Q = P[alive]; tau = tau[alive]
        u = tau / Q[:, 5]
        x = Q[:, 1] + (Q[:, 3] - Q[:, 1]) * u
        y = Q[:, 2] + (Q[:, 4] - Q[:, 2]) * u
        z0, z1 = 1.7, 1.2
        vz = (z1 - z0 + 4.9 * Q[:, 5] ** 2) / Q[:, 5]
        z = Q[:, 7] + z0 + vz * tau - 4.9 * tau * tau
        size = 0.45 + 0.25 * Q[:, 6]
        return cubes(x, y, z - size / 2, size, MAT_PROJECTILE, Q[:, 6], p0=u, p1=0.0)

    def baton_verts(self, tt, px, py, pz):
        """Short swinging beams held by every third shield-row officer (cheap)."""
        parts = []
        for fr in self.fronts:
            if fr.police_idx is None:
                continue
            idx = fr.police_idx[:int(fr.half_w * 2 / 1.15)][::3]
            for k, i in enumerate(idx):
                ph = tt * 2.0 * math.pi * (2.0 + (k % 3) * 0.2) + k * 1.7
                sw = math.sin(ph)
                base = np.array([px[i] + fr.f[0] * 0.3, py[i] + fr.f[1] * 0.3, pz[i] + 1.35])
                tip = base + np.array([fr.f[0] * 0.55 * (0.4 + 0.6 * sw), fr.f[1] * 0.55 * (0.4 + 0.6 * sw), 0.55 * (0.5 - 0.5 * sw)])
                parts.append(beam(base, tip, 0.09, MATERIALS["police"], 0.3))
        return np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)

    def props(self, r):
        """Static props at the fronts: two vans with strobes behind each line, barricade debris."""
        out = []
        self.vans = []
        for fr in self.fronts:
            for k in range(2):
                p = fr.c - fr.f * (12 + k * 8) + fr.g * r.uniform(-6, 6)
                out.append(("emergency", p[0], p[1], math.atan2(fr.f[1], fr.f[0]) + r.normal(0, 0.25), float(r.random())))
                self.vans.append((float(p[0]), float(p[1]), fr.z, float(r.random())))
            for k in range(7):
                p = fr.c + fr.f * r.uniform(5, 9) + fr.g * r.uniform(-fr.half_w, fr.half_w)
                out.append(("barricade", p[0], p[1], r.uniform(0, 3.14), float(r.random())))
        return out

    # ------------------------------------------------------------ FX billboards + lights
    def _molotov_state(self, m, tt):
        a = tt - m["t0"]
        if a < 0 or a > m["tf"] + 3.2:
            return None
        if a < m["tf"]:
            return "fly", a
        return "burn", a - m["tf"]

    def clash_fx(self, t, cam_pos, right):
        tt = t % T
        out = []
        # Molotovs: ember streak in flight, flame + wisp burst on impact
        for m in self.molotovs:
            st = self._molotov_state(m, tt)
            if st is None:
                continue
            if st[0] == "fly":
                a = st[1]
                taus = np.clip(a - np.linspace(0.0, 0.28, 6), 0.0, m["tf"])
                u = taus / m["tf"]
                x = m["src"][0] + (m["dst"][0] - m["src"][0]) * u
                y = m["src"][1] + (m["dst"][1] - m["src"][1]) * u
                vz = (0.3 - 1.7 + 4.9 * m["tf"] ** 2) / m["tf"]
                z = m["z"] + 1.7 + vz * taus - 4.9 * taus * taus
                P = np.stack([x, y, z], axis=1)
                size = np.full(len(P), 0.9) * np.linspace(1.0, 0.5, len(P))
                bright = np.linspace(1.6, 0.6, len(P))
                out.append(_quads(P, size, size, right, [KIND_EMBER] * len(P), np.full(len(P), m["seed"]), bright,
                                  np.zeros(len(P)), anchor_bottom=False))
            else:
                a = st[1]
                env = min(a / 0.12, 1.0) * (1.0 - max(0.0, (a - 1.6) / 1.6))
                env = max(env, 0.0) * (0.85 + 0.15 * math.sin(a * 23.0 + m["seed"] * 9))
                rad = 2.6 * (0.7 + 0.3 * min(a / 0.5, 1.0))
                c = np.array([[m["dst"][0], m["dst"][1], m["z"] - 0.1]])
                out.append(_quads(c, np.array([rad * 2.3]), np.array([3.8 * (0.8 + 0.2 * env)]), right, [KIND_FLAME],
                                  np.array([m["seed"]]), np.array([env * 1.3]), np.array([rad])))
                cw = c.copy(); cw[:, 2] += 2.0
                out.append(_quads(cw, np.array([rad * 3.0]), np.array([7.0]), right, [KIND_WISP], np.array([m["seed"]]),
                                  np.array([env]), np.array([rad])))
        # tear gas clouds: expanding grey puffs drifting with the wind
        wind = np.array(self.cfg["smoke"]["wind"] + [0.0]); wind /= np.linalg.norm(wind) + 1e-9
        for g in self.gas:
            a = tt - g["t0"]
            if a < -1.2 or a > 5.5:
                continue
            if a < 0:
                # canister in flight from the line (small bright ember)
                fr = self.fronts[g["front"]]
                u = (a + 1.2) / 1.2
                src = fr.c - fr.f * 1.0
                x = src[0] + (g["x"] - src[0]) * u; y = src[1] + (g["y"] - src[1]) * u
                z = g["z"] + 1.5 + 14.0 * u * (1 - u)
                out.append(_quads(np.array([[x, y, z]]), np.array([0.6]), np.array([0.6]), right, [KIND_EMBER],
                                  np.array([g["seed"]]), np.array([1.2]), np.array([0.3]), anchor_bottom=False))
                continue
            n = 9
            k = np.arange(n)
            ang = k * 2.399 + g["seed"] * 6.28
            rr = 1.5 + 7.0 * (a / 5.0) ** 0.6 * (0.6 + 0.4 * np.sin(k * 1.3))
            x = g["x"] + np.cos(ang) * rr + wind[0] * a * 1.3
            y = g["y"] + np.sin(ang) * rr + wind[1] * a * 1.3
            z = g["z"] + 0.8 + 1.6 * np.sqrt(a) + 0.4 * np.sin(k)
            size = 3.5 + 6.0 * (a / 5.0) ** 0.6
            I = 1.5 * (1.0 - np.clip((a - 2.5) / 3.0, 0, 1)) * np.clip(a / 0.3, 0, 1)
            out.append(_quads(np.stack([x, y, z], axis=1), size, size * 0.7, right, [KIND_ASH] * n,
                              (k * 0.1 + g["seed"]) % 1.0, np.full(n, I), np.zeros(n), anchor_bottom=False))
        return np.concatenate(out) if out else np.zeros((0, STRIDE), np.float32)

    def lights(self, t):
        tt = t % T
        pos, col = [], []
        # blue strobes on the vans behind each line (2 Hz -> 30 cycles per loop, so periodic)
        for (x, y, z, sd) in getattr(self, "vans", []):
            ph = 2.0 * math.pi * (2.0 * tt + sd)
            I = 1.6 if math.sin(ph) > 0.35 else 0.12
            pos.append((x, y, z + 3.2, 18.0))
            col.append((0.25 * I, 0.55 * I, 2.2 * I, 1.0))
        # police floodlights on masts just behind each shield wall, lighting the no-man's-land and the
        # protester front: the wall reads as a dark line against the lit strip
        for fr in self.fronts:
            for side in (-0.5, 0.5):
                p = fr.c - fr.f * 3.0 + fr.g * (fr.half_w * side)
                flick = 0.94 + 0.06 * math.sin(2 * math.pi * (3.0 * tt) + side * 7 + fr.fid)
                pos.append((p[0], p[1], fr.z + 5.5, 26.0))
                col.append((0.95 * 2.4 * flick, 0.97 * 2.4 * flick, 1.0 * 2.4 * flick, 3.0))
        for m in self.molotovs:
            st = self._molotov_state(m, tt)
            if st is None or st[0] != "burn":
                continue
            a = st[1]
            env = min(a / 0.12, 1.0) * max(0.0, 1.0 - max(0.0, (a - 1.6) / 1.6))
            env *= 0.85 + 0.15 * math.sin(a * 23.0 + m["seed"] * 9)
            pos.append((m["dst"][0], m["dst"][1], m["z"] + 1.6, 13.0))
            col.append((2.6 * env, 1.0 * env, 0.3 * env, 0.0))
        return (np.array(pos, np.float32).reshape(-1, 4), np.array(col, np.float32).reshape(-1, 4))
