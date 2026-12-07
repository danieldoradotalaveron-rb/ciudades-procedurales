"""
Crowd system: ~12k deterministic billboard agents laid out in GROUPS and driven by a
lightweight flow field.

Composition first: the lower third of the frame is dark lawn / asphalt with distinct masses
on it, not a carpet. The layout is hierarchical:
  centres    8-14 group centres spread with dart-throwing (Poisson-disc / blue-noise) over the
             near zone (camera side of the central police line) and the occupied field beyond
             it, each with its own radius, density and role (torch knot, phone island, plain
             mass, pressing mass); blobs have soft edges and a few stragglers
  marches    cortèges along real OSM streets named in crowds.marches (in Paris: the allées of
             the Champ de Mars and the left-bank quay) as spaced BLOCKS (25-40 m long,
             15-30 m gaps) that visibly advance as units
  knots      a dense knot of protesters only at the point of contact with each police line,
             a 12-20 m no-man's-land everywhere else along the walls; a knot behind the
             burning barricade; a loose ring 30-45 m around the statue
  streams    thin lines of people walking along the lawn edges, runner corridors across the
             dark ground
  police     three fronts (shield wall + two rows); charges, batons, vans - see clash.py
  bridge     the two torch chains on the bridge named in crowds.bridge (in Paris: Pont d'Iena)
             with the lone figure in the gap
  far        crowds.far_masses (in Paris: Trocadero / right-bank) and side streets as sparse
             LOD clusters
Positions on the open space are in the arena frame (crowds.arena, see flow.Arena): s along the
axis, l across it. Every place-specific value is read from scene.json crowds; a feature whose data
is absent is simply not built.
Exclusion zones (config crowds.exclusion_zones + the rave + fires.exclude_zones + the armour
lane) keep the other focal points clear; no torch / phone light near the rave.

Motion is a pure function of time: along-path position (s_off + v*t) mod (v*T), lateral
jitter and milling on integer harmonics of 1/T, a shared per-group drift / surge harmonic so
the group moves as a unit, 0.2 Hz surges at the fronts, and event windows (tear gas scatter,
police charges, falls, the explosion flash + shockwave) that close before T, so frame 450 ==
frame 0 exactly. Marching blocks: every agent of a column walks at v = P / T where P is the
block period, so the block pattern is invariant under the per-agent wrap and the whole column
advances by exactly one period over the loop.

Agents are camera-facing billboards whose silhouette is drawn by the G-buffer shader
(mat 9 person, 22 police, 23 shield, 70 person with phone light, 71 flag, 10 torch flame).
p0 = leg-swing phase, p1 > 0.5 = prone silhouette (p1 < 0.5 = darkening for LOD agents).
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, MATERIALS, box
from src.core.common import rng, terrain_height
from src import events as _events
from src.events import EXPLOSION_T, shock_arrival
from src.crowds.flow import (T, TWO_PI_T, Polyline, GroundProbe, chain_ways, arena_frame, front_specs,
                             harmonic, window)
from src.crowds.clash import Front, ClashSystem, MAT_PHONE, MAT_CLOTH

G_NEAR, G_FIELD, G_MARCH, G_RUNNER, G_POLICE, G_BRIDGE, G_LONE, G_FAR, G_DISPERSE, G_GATHER, G_FLAG = range(1, 12)


def _seg_pts(roads, cam_xy, view_dir, half, dmin, dmax, classes):
    segs = []
    for f in roads:
        t = f["tags"]
        if f["type"] != "way" or t.get("highway") not in classes or t.get("bridge") == "yes":
            continue
        c = np.asarray(f["coords"])
        for i in range(len(c) - 1):
            a, b = c[i], c[i + 1]
            L = np.hypot(*(b - a))
            if L < 30:
                continue
            m = (a + b) / 2
            rel = m - cam_xy
            d = np.hypot(*rel)
            ang = math.atan2(rel[1], rel[0])
            dang = (ang - view_dir + math.pi) % (2 * math.pi) - math.pi
            if dmin < d < dmax and abs(dang) < half:
                segs.append((a, b, L, d, t.get("highway")))
    return segs


class _Builder:
    """Structure-of-arrays agent builder (bulk appends)."""
    FIELDS = dict(x0=0.0, y0=0.0, dx=0.0, dy=0.0, v=0.0, s_off=0.0, jit_a=0.0, jit_k=2.0, ph=0.0, seed=0.0,
                  kind=9.0, torch=0.0, scale=1.0, tint=0.0, surge_a=0.0, surge_x=0.0, surge_y=0.0, surge_ph=0.0,
                  front=-1.0, walk_k=0.0, group=0.0, a1=0.0, a2=0.0, k1=1.0, k2=2.0, ph1=0.0, ph2=0.0, ang=0.0,
                  gdx=0.0, gdy=0.0, gk=1.0, gph=0.0, gid=-1.0,
                  z=np.nan, w=0.6, h=1.8, zoff=0.0)

    def __init__(self):
        self.cols = {k: [] for k in self.FIELDS}
        self.n = 0

    def add(self, n, **kw):
        if n <= 0:
            return
        for k, d in self.FIELDS.items():
            v = kw.get(k, d)
            self.cols[k].append(np.broadcast_to(np.asarray(v, np.float64), (n,)).copy())
        self.n += n

    def pack(self):
        return {k: (np.concatenate(v) if v else np.zeros(0)) for k, v in self.cols.items()}


class CrowdSystem:
    def __init__(self, cfg, feats, fires, cam_xy, view_dir, armour=None):
        self.cfg = cfg
        self.armour = armour
        cc = cfg["crowds"]
        self.dens = float(cc.get("density", 1.0))
        self.torch_f = float(cc.get("torch_fraction", 0.16))
        self.phone_f = float(cc.get("phone_fraction", 0.12))
        seed = cfg["seed"]
        r = rng(seed, 31)
        self.r = r
        self.feats = feats
        self.cam_xy = np.asarray(cam_xy, np.float64)
        self.view_dir = view_dir
        self.B = _Builder()
        self.props = []
        self.groups = []            # layout summary: dicts(kind, x, y, R, n)
        self.flags = []
        # rendered ground height (park caps sit above the analytic terrain)
        self.ground = armour.ground if (armour is not None and getattr(armour, "ground", None) is not None) else GroundProbe(feats)
        # the open space the crowd occupies (None if the scene has no crowds.arena)
        self.arena = arena_frame(cfg)
        # -------------------------------------------------- the fronts (police lines), crowds.fronts; front 0 is the main one
        self.fronts = []
        specs = front_specs(cfg)
        if specs:
            A = self._arena("fronts")
            for fid, (s_, l_, f) in enumerate(specs):
                self.fronts.append(Front(fid, A.to_world(s_, l_), A.direction(f["facing"]), f["half_width_m"], rng(seed, 32, fid),
                                         self.ground, charge_time=f.get("charge_s"), gas_time=f.get("gas_s")))
        self.no_mans_land = float(cc.get("no_mans_land_m", 18.0))
        self.clash = ClashSystem(cfg, self.fronts, rng(seed, 33))
        # -------------------------------------------------- exclusion zones (x, y, radius)
        rave = cfg.get("rave", {}) if isinstance(cfg.get("rave", {}), dict) else {}
        rc = rave.get("centre", cc.get("rave_default_centre"))
        self.rave_c = None if rc is None else (float(rc[0]), float(rc[1]))
        self.rave_r = float(cc.get("rave_clear_m", 45.0))
        self.rave_light_r = float(cc.get("rave_light_clear_m", 70.0))
        self._exclusions = [tuple(float(v) for v in z) for z in cc.get("exclusion_zones", [])]
        if self.rave_c is not None:
            self._exclusions.append((self.rave_c[0], self.rave_c[1], self.rave_r))
        self._fire_zones = [tuple(float(v) for v in z) for z in cfg.get("fires", {}).get("exclude_zones", [])]
        self._march_paths = []
        # -------------------------------------------------- scenarios
        self._front_knots(r)
        self._marches(r)
        self._near_groups(r)
        self._field_groups(r)
        self._statue_ring(r)
        self._streams(r)
        self._police(r)
        self._runners(r)
        self._bridge(feats, r)
        self._far(r)
        self._side_streets(r, fires)
        self._gather(r, fires)
        self._pack()
        self._props(r, fires)
        self._finalize()
        g = self.group
        kinds = {}
        for gr in self.groups:
            kinds[gr["kind"]] = kinds.get(gr["kind"], 0) + 1
        print(f"[crowd] {self.n} billboards (near={int((g == G_NEAR).sum())} field={int((g == G_FIELD).sum())} "
              f"march={int((g == G_MARCH).sum())} run={int((g == G_RUNNER).sum())} police={int((g == G_POLICE).sum())} "
              f"bridge={int(((g == G_BRIDGE) | (g == G_LONE)).sum())} far={int((g == G_FAR).sum())} "
              f"streets={int(((g == G_DISPERSE) | (g == G_GATHER)).sum())}), represents ~{int(self.represents.sum())} people, "
              f"{len(self.props)} props; groups: {kinds}")

    # ================================================================== sampling helpers
    def _excluded(self, x, y, corridor=True, margin=0.0, fire_zones=True):
        x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
        bad = np.zeros(len(x), bool)
        zones = self._exclusions + (self._fire_zones if fire_zones else [])
        for ex, ey, er in zones:
            bad |= np.hypot(x - ex, y - ey) < er + margin
        if corridor and self.armour is not None and getattr(self.armour, "path", None) is not None:
            d, _ = self.armour.path.distance(x, y)
            bad |= d < self.armour.lane_clear_m + margin
        return bad

    def _front_strip(self, x, y, margin=0.0):
        """Inside the no-man's-land in front of a wall or the police/van area behind it."""
        x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
        bad = np.zeros(len(x), bool)
        for fr in self.fronts:
            rel = np.stack([x - fr.c[0], y - fr.c[1]], axis=1)
            along = rel @ fr.f; across = rel @ fr.g
            bad |= (along > -34.0 - margin) & (along < self.no_mans_land + margin) & (np.abs(across) < fr.half_w + 14.0 + margin)
        return bad

    def _blocked(self, x, y, corridor=True, margin=0.0):
        return self._excluded(x, y, corridor, margin) | self._front_strip(x, y, margin)

    def _near_march(self, x, y, margin):
        for p in self._march_paths:
            d, _ = p.distance(np.atleast_1d(x), np.atleast_1d(y))
            if d[0] < margin:
                return True
        return False

    def _spread_centres(self, r, s0, s1, l0, l1, count, R_lo, R_hi, gap, tries=6000, corridor=True):
        """Dart-throwing (Poisson-disc) group centres in the arena frame: (s, l, R)."""
        out = []
        for _ in range(tries):
            if len(out) >= count:
                break
            s = r.uniform(s0, s1); l = r.uniform(l0, l1); R = r.uniform(R_lo, R_hi)
            x, y = self.arena.to_world(s, l)
            if self._blocked(np.array([x]), np.array([y]), corridor=corridor, margin=0.3 * R)[0]:
                continue
            if self._near_march(x, y, R + 2.0):
                continue
            if any(math.hypot(s - a, l - b) < R + c + gap for a, b, c in out):
                continue
            # keep a clear margin from the contact knots too (they are seeded before the blobs)
            if any(g["kind"] == "knot" and math.hypot(x - g["x"], y - g["y"]) < R + gap + 4.0 for g in self.groups):
                continue
            out.append((s, l, R))
        return out

    def _blob(self, r, cs, cl, R, n, elong=1.0, rot=0.0, straggle=0.06):
        """Blobby disc (3rd/5th angular harmonics), soft edge, a few stragglers. Returns (s, l)."""
        th = r.uniform(0, 2 * math.pi, n)
        p1, p2 = r.uniform(0, 2 * math.pi, 2)
        shape = 1.0 + 0.22 * np.sin(3 * th + p1) + 0.12 * np.sin(5 * th + p2)
        rad = R * np.sqrt(r.random(n)) ** 0.72 * shape
        rad *= 1.0 + 0.08 * r.normal(size=n)
        strag = r.random(n) < straggle
        rad = np.where(strag, R * shape * r.uniform(1.15, 1.9, n), rad)
        u = np.cos(th) * rad * elong; w = np.sin(th) * rad
        c, s_ = math.cos(rot), math.sin(rot)
        return cs + u * c - w * s_, cl + u * s_ + w * c

    def _kinds(self, n, r, torch_f, phone_f):
        u = r.random(n)
        torch = u < torch_f
        phone = (u >= torch_f) & (u < torch_f + phone_f)
        kind = np.where(phone, MAT_PHONE, 9.0)
        return kind, torch.astype(np.float64)

    def _walk_k(self, v):
        """Integer harmonic for the leg swing: ~2 Hz walking, ~3 Hz running (periodic over T)."""
        v = np.asarray(v, np.float64)
        return np.where(v > 0.05, np.rint(T * (1.6 + 0.36 * v)), 0.0)

    def _surge_fields(self, r, x, y, phase_noise=0.12):
        """Surge/retreat at the fronts (0.2 Hz): shared phase so a knot rocks as a unit, front rows lead."""
        n = len(x)
        surge_a = np.zeros(n); sx = np.zeros(n); sy = np.zeros(n); sph = np.zeros(n); front = np.full(n, -1.0)
        for fr in self.fronts:
            rel = np.stack([x - fr.c[0], y - fr.c[1]], axis=1)
            along = rel @ fr.f; across = rel @ fr.g
            reach = 45.0 if fr.fid == 0 else 30.0
            m = (along > 0) & (along < reach) & (np.abs(across) < fr.half_w + 14)
            a = (6.5 if fr.fid == 0 else 5.0) * np.clip(1.0 - along / reach, 0, 1) ** 1.1
            take = m & (a > surge_a)
            surge_a = np.where(take, a, surge_a)
            sx = np.where(take, fr.f[0], sx); sy = np.where(take, fr.f[1], sy)
            sph = np.where(take, fr.fid * 2.1 + r.normal(0, phase_noise, n) + along * 0.05, sph)
            front = np.where(take, fr.fid, front)
        return surge_a, sx, sy, sph, front

    def _add_mass(self, r, x, y, group, gid, torch_f, phone_f, mode="mill", heading=None, v_lo=0.5, v_hi=0.9,
                  drift=(3.0, 8.0), mill=(1.0, 3.0), scale=1.0, tint=0.0, flags=0, surge=True):
        """Add a group of agents standing / milling / pressing, with a shared drift harmonic."""
        x = np.asarray(x, np.float64); y = np.asarray(y, np.float64)
        # shared group drift (whole blob sways as one, 1-2 cycles per loop)
        da = r.uniform(*drift); dang = r.uniform(0, 2 * math.pi); gk = float(r.integers(1, 3)); gph = r.uniform(0, 2 * math.pi)
        gdx, gdy = da * math.cos(dang), da * math.sin(dang)
        # the motion envelope (drift + milling + jitter) must stay out of the exclusion zones
        env = da + (0.0 if mode == "press" else mill[1] + 0.7 * mill[1]) + 0.8
        if mode == "press":
            hd = self._arena("near_groups / field_groups").heading if heading is None else heading
            n = len(x)
            ang = hd + r.normal(0, 0.15, n)
            v = r.uniform(v_lo, v_hi, n)
            s_off = r.random(n) * v * T
            dx, dy = np.cos(ang), np.sin(ang)
            x = x - dx * s_off; y = y - dy * s_off           # so the blob is centred at t = 0
            ok = ~(self._excluded(x, y, corridor=False, margin=env) | self._excluded(x + dx * v * T, y + dy * v * T, corridor=False, margin=env))
            x, y, ang, v, s_off, dx, dy = x[ok], y[ok], ang[ok], v[ok], s_off[ok], dx[ok], dy[ok]
            n = len(x)
            if n == 0:
                return
            a1 = np.zeros(n); a2 = np.zeros(n); walk_k = self._walk_k(v)
        else:
            ok = ~self._excluded(x, y, corridor=False, margin=env)
            x, y = x[ok], y[ok]
            n = len(x)
            if n == 0:
                return
            ang = r.uniform(0, 2 * math.pi, n)
            v = np.zeros(n); s_off = np.zeros(n)
            dx, dy = np.cos(ang), np.sin(ang)
            a1 = r.uniform(mill[0], mill[1], n); a2 = r.uniform(0.6 * mill[0], 0.7 * mill[1], n)
            walk_k = np.full(n, np.rint(T * 1.4))
        if surge:
            surge_a, sx, sy, sph, front = self._surge_fields(r, x, y)
        else:
            surge_a = sx = sy = sph = np.zeros(n); front = np.full(n, -1.0)
        kind, torch = self._kinds(n, r, torch_f, phone_f)
        if gid >= 0:
            self.groups[int(gid)]["n"] = n
        self.B.add(n, x0=x, y0=y, dx=dx, dy=dy, v=v, s_off=s_off, jit_a=r.uniform(0.25, 0.8, n),
                   jit_k=r.integers(2, 5, n).astype(float), ph=r.uniform(0, 6.283, n), seed=r.random(n), kind=kind,
                   torch=torch, scale=scale, tint=tint, surge_a=surge_a, surge_x=sx, surge_y=sy, surge_ph=sph, front=front,
                   walk_k=walk_k, group=group, a1=a1, a2=a2, k1=r.integers(1, 4, n).astype(float),
                   k2=r.integers(1, 3, n).astype(float), ph1=r.uniform(0, 6.283, n), ph2=r.uniform(0, 6.283, n),
                   ang=r.uniform(0, 6.283, n), gdx=gdx, gdy=gdy, gk=gk, gph=gph, gid=gid)
        if flags > 0:
            i = r.choice(n, size=min(flags, n), replace=False)
            self.B.add(len(i), x0=x[i], y0=y[i], dx=dx[i], dy=dy[i], v=v[i], s_off=s_off[i], jit_a=0.3, jit_k=2.0,
                       ph=r.uniform(0, 6.283, len(i)), seed=r.random(len(i)), kind=MAT_CLOTH, scale=scale,
                       surge_a=surge_a[i], surge_x=sx[i], surge_y=sy[i], surge_ph=sph[i], walk_k=walk_k[i],
                       group=G_FLAG, w=1.15, h=1.25, zoff=2.55, gdx=gdx, gdy=gdy, gk=gk, gph=gph, gid=gid)

    def _new_gid(self, kind, x, y, R, n):
        self.groups.append(dict(kind=kind, x=float(x), y=float(y), R=float(R), n=int(n)))
        return float(len(self.groups) - 1)

    def _arena(self, feature):
        """The arena frame, required by `feature` (a crowds key given in arena coordinates)."""
        if self.arena is None:
            arena_frame(self.cfg, feature)          # raises the explanatory error
        return self.arena

    # ================================================================== scenarios
    def _front_knots(self, r):
        """A dense knot of protesters only at the point of contact with each wall."""
        cc = self.cfg["crowds"]
        k = float(cc.get("knot_scale", 1.0)) * self.dens
        for fr in self.fronts:
            if fr.fid == 0:
                Ra, Rb, dens, lat = 12.0, 20.0, 1.4, 14.0
            else:
                Ra, Rb, dens, lat = 10.0, 13.0, 1.2, 0.0
            n = int(dens * math.pi * Ra * Rb * k)
            u, w = self._blob(r, 0.0, 0.0, Rb, n, elong=Ra / Rb, straggle=0.02)
            along = 7.0 + Ra + u; across = lat + w
            along = np.where(along < 7.0, 7.0 + (7.0 - along) * 0.3, along)
            x = fr.c[0] + fr.f[0] * along + fr.g[0] * across
            y = fr.c[1] + fr.f[1] * along + fr.g[1] * across
            ok = ~self._excluded(x, y)
            x, y = x[ok], y[ok]
            cx = fr.c + fr.f * (7.0 + Ra) + fr.g * lat
            gid = self._new_gid("knot", cx[0], cx[1], Rb, len(x))
            self._add_mass(r, x, y, G_NEAR, gid, torch_f=0.22, phone_f=0.05, mode="mill", drift=(1.0, 2.5),
                           mill=(1.0, 2.6), flags=4 if fr.fid == 0 else 2)

    def _march_blocks(self, r, path, arc_lo, arc_hi, block_len, gap, width, dens, group, torch_blocks=0.35,
                      phone_f=0.03, scale=1.0, tint=0.0, reverse=False, straggle=0.05, name=""):
        """A cortège as spaced blocks. Period P = block + gap; all walkers at v = P / T so the pattern is
        invariant under the per-agent wrap and the column advances exactly one period over the loop."""
        if path is None:
            return
        P = block_len + gap
        v0 = P / T
        arc_lo = max(0.0, arc_lo); arc_hi = min(path.L, arc_hi)
        if arc_hi - arc_lo < block_len:
            return
        sgn = -1.0 if reverse else 1.0
        phase0 = r.uniform(0, P)
        pts_a, pts_lat, blk = [], [], []
        start = arc_lo + phase0 - P
        k = 0
        while start < arc_hi:
            nb = int(dens * block_len * width * self.dens)
            a = start + r.random(nb) * block_len
            a = a + r.normal(0, 1.2, nb)                                      # soft block edges
            ns = int(nb * straggle)
            a = np.concatenate([a, start + block_len + r.random(ns) * gap])    # stragglers in the gap
            lat = r.uniform(-width / 2, width / 2, len(a)) + r.normal(0, 0.35, len(a))
            pts_a.append(a); pts_lat.append(lat); blk.append(np.full(len(a), k))
            start += P; k += 1
        a = np.concatenate(pts_a); lat = np.concatenate(pts_lat); blk = np.concatenate(blk)
        keep = (a >= arc_lo) & (a <= arc_hi)
        a, lat, blk = a[keep], lat[keep], blk[keep]
        n = len(a)
        if n == 0:
            return
        # walkers wrap after P: start them s_off behind their sample so the pattern holds at t = 0
        s_off = r.random(n) * P
        x, y, ddx, ddy = path.point(a - sgn * s_off)
        x = x - ddy * lat; y = y + ddx * lat
        xe = x + ddx * sgn * P; ye = y + ddy * sgn * P                     # track end (after one period)
        xm = x + ddx * sgn * P * 0.5; ym = y + ddy * sgn * P * 0.5
        ok = ~(self._blocked(x, y) | self._blocked(xe, ye) | self._blocked(xm, ym))
        x, y, ddx, ddy, blk, s_off = x[ok], y[ok], ddx[ok], ddy[ok], blk[ok], s_off[ok]
        n = len(x)
        if n == 0:
            return
        v = v0 * (1.0 + r.normal(0, 0.012, n))
        # torches: whole blocks are lit or dark (islands)
        nblk = int(blk.max()) + 1
        lit = r.random(nblk) < torch_blocks
        tf = np.where(lit[blk], 0.3, 0.0)
        kind, torch = self._kinds(n, r, 0.0, phone_f)
        torch = (r.random(n) < tf).astype(np.float64)
        pang = np.arctan2(ddy * sgn, ddx * sgn)
        self.B.add(n, x0=x, y0=y, dx=ddx * sgn, dy=ddy * sgn, v=v, s_off=s_off, jit_a=r.uniform(0.2, 0.5, n),
                   jit_k=r.integers(2, 5, n).astype(float), ph=r.uniform(0, 6.283, n), seed=r.random(n), kind=kind,
                   torch=torch, scale=scale, tint=tint, walk_k=self._walk_k(v), group=group,
                   a1=r.uniform(0.3, 0.9, n), a2=0.0, k1=r.integers(2, 5, n).astype(float), ph1=r.uniform(0, 6.283, n),
                   ang=pang, gid=float(len(self.groups)))
        # flags at the head of the lit blocks
        heads = np.where(lit[blk] & (r.random(n) < 0.02))[0][:max(1, nblk)]
        if len(heads):
            self.B.add(len(heads), x0=x[heads], y0=y[heads], dx=ddx[heads] * sgn, dy=ddy[heads] * sgn, v=v[heads],
                       s_off=s_off[heads], jit_a=0.3, jit_k=2.0, ph=r.uniform(0, 6.283, len(heads)), seed=r.random(len(heads)),
                       kind=MAT_CLOTH, scale=scale, walk_k=self._walk_k(v[heads]), group=G_FLAG, w=1.15, h=1.25, zoff=2.55,
                       gid=float(len(self.groups)))
        xm_, ym_, _, _ = path.point(0.5 * (arc_lo + arc_hi))
        self.groups.append(dict(kind="march", x=float(xm_), y=float(ym_), R=0.5 * (arc_hi - arc_lo), n=int(n),
                                blocks=int(lit.sum()), block_len=block_len, gap=gap, name=name))
        self._march_paths.append(path)

    def _marches(self, r):
        """Cortèges along real streets, scene.json crowds.marches: each march chains the OSM ways named in
        `osm_names` into one path (chains start at their westernmost end) and lays spaced blocks on one or more
        arc ranges of it. A segment's block / gap length is `block_m` / `gap_m` if given, else crowds.march_block_m /
        march_gap_m plus `block_delta_m` / `gap_delta_m`. No marches without the key."""
        feats = self.feats
        cc = self.cfg["crowds"]
        k = float(cc.get("march_scale", 1.0))
        bl = float(cc.get("march_block_m", 30.0)); gp = float(cc.get("march_gap_m", 16.0))
        for mc in cc.get("marches", []):
            p = chain_ways(feats, set(mc["osm_names"]))
            if p is None:
                continue
            for sg in mc["segments"]:
                blm = sg["block_m"] if "block_m" in sg else (bl + sg["block_delta_m"] if "block_delta_m" in sg else bl)
                gpm = sg["gap_m"] if "gap_m" in sg else (gp + sg["gap_delta_m"] if "gap_delta_m" in sg else gp)
                arc_lo, arc_hi = sg["arc_m"]
                self._march_blocks(r, p, arc_lo, arc_hi, blm, gpm, sg["width_m"], sg["density"] * k, G_MARCH,
                                   reverse=bool(sg.get("reverse", False)), torch_blocks=sg.get("torch_blocks", 0.35),
                                   scale=sg.get("scale", 1.0), tint=sg.get("tint", 0.0), name=sg.get("label", mc.get("label", "")))

    def _near_groups(self, r):
        """Blobs of protesters on the camera side of the central line, blue-noise spread."""
        cc = self.cfg["crowds"]
        if not all(key in cc for key in ("near_s0_m", "front_s_m", "near_half_width_m")):
            return
        self._arena("near_s0_m")
        s0 = float(cc["near_s0_m"]); s1 = float(cc["front_s_m"]) - self.no_mans_land - 6.0
        lw = float(cc["near_half_width_m"])
        count = int(cc.get("near_groups", 9))
        centres = self._spread_centres(r, s0 + 8, s1 - 6, -lw, lw, count, 8.0, 24.0, float(cc.get("group_gap_m", 14.0)))
        roles = ["torch", "plain", "phone", "press", "plain", "torch", "plain", "press", "phone", "plain", "torch", "plain", "plain", "plain"]
        for i, (cs, cl, R) in enumerate(centres):
            role = roles[i % len(roles)]
            dens = r.uniform(0.7, 1.15) * (1.15 if role == "torch" else 1.0)
            n = int(dens * math.pi * R * R * self.dens)
            s, l = self._blob(r, cs, cl, R, n, straggle=0.035)
            x, y = self.arena.to_world(s, l)
            ok = ~self._blocked(x, y)
            x, y = x[ok], y[ok]
            cx, cy = self.arena.to_world(cs, cl)
            gid = self._new_gid("blob_" + role, cx, cy, R, len(x))
            if role == "torch":
                self._add_mass(r, x, y, G_NEAR, gid, torch_f=0.4, phone_f=0.03, flags=3, drift=(3.0, 6.0))
            elif role == "phone":
                self._add_mass(r, x, y, G_NEAR, gid, torch_f=0.0, phone_f=0.32, drift=(2.0, 5.0))
            elif role == "press":
                self._add_mass(r, x, y, G_NEAR, gid, torch_f=0.01, phone_f=0.03, mode="press", v_lo=0.5, v_hi=0.85,
                               drift=(2.0, 4.0), flags=2)
            else:
                self._add_mass(r, x, y, G_NEAR, gid, torch_f=0.01, phone_f=0.03, drift=(3.0, 7.0), mill=(1.2, 3.2))

    def _field_groups(self, r):
        """The occupied field beyond the line: fewer, looser clusters; LOD beyond 900 m from the camera."""
        cc = self.cfg["crowds"]
        if not all(key in cc for key in ("front_s_m", "field_s1_m", "field_half_width_m")):
            return
        self._arena("field_s1_m")
        s0 = float(cc["front_s_m"]) + 36.0; s1 = float(cc["field_s1_m"])
        lw = float(cc["field_half_width_m"])
        count = int(cc.get("field_groups", 7))
        centres = self._spread_centres(r, s0, s1, -lw, lw, count, 10.0, 26.0, float(cc.get("group_gap_m", 14.0)) + 6.0, corridor=False)
        roles = ["torch", "plain", "press", "plain", "torch", "plain", "phone", "plain", "torch", "plain"]
        for i, (cs, cl, R) in enumerate(centres):
            role = roles[i % len(roles)]
            x0, y0 = self.arena.to_world(cs, cl)
            d = math.hypot(x0 - self.cam_xy[0], y0 - self.cam_xy[1])
            lod = d > 900.0
            dens = r.uniform(0.45, 0.8) * (0.45 if lod else 1.0)
            n = int(dens * math.pi * R * R * self.dens)
            s, l = self._blob(r, cs, cl, R, n, straggle=0.05)
            x, y = self.arena.to_world(s, l)
            ok = ~self._blocked(x, y, corridor=False)
            x, y = x[ok], y[ok]
            gid = self._new_gid("field_" + role + ("_lod" if lod else ""), x0, y0, R, len(x))
            sc, tn = (1.35, 0.3) if lod else (1.0, 0.0)
            if role == "torch":
                self._add_mass(r, x, y, G_FIELD, gid, torch_f=0.35, phone_f=0.02, scale=sc, tint=tn, flags=0 if lod else 2, surge=False)
            elif role == "phone":
                self._add_mass(r, x, y, G_FIELD, gid, torch_f=0.0, phone_f=0.25, scale=sc, tint=tn, surge=False)
            elif role == "press":
                self._add_mass(r, x, y, G_FIELD, gid, torch_f=0.01, phone_f=0.02, mode="press", v_lo=0.9, v_hi=1.5,
                               scale=sc, tint=tn, surge=False)
            else:
                self._add_mass(r, x, y, G_FIELD, gid, torch_f=0.01, phone_f=0.02, scale=sc, tint=tn, surge=False)

    def _statue_ring(self, r):
        """A loose ring of people 30-45 m around crowds.statue_centre (never on it); none without a statue."""
        cc = self.cfg["crowds"]
        st = cc.get("statue_centre")
        if st is None:
            return
        n = int(cc.get("statue_ring_agents", 110) * self.dens)
        ang = r.uniform(0, 2 * math.pi, n)
        rad = r.uniform(float(cc.get("statue_ring_r0_m", 31.0)), float(cc.get("statue_ring_r1_m", 45.0)), n)
        x = st[0] + np.cos(ang) * rad; y = st[1] + np.sin(ang) * rad
        ok = ~self._blocked(x, y)
        x, y = x[ok], y[ok]
        gid = self._new_gid("ring", st[0], st[1], 45.0, len(x))
        self._add_mass(r, x, y, G_NEAR, gid, torch_f=0.0, phone_f=0.3, drift=(0.5, 1.5), mill=(0.6, 1.6), surge=False)

    def _stream_on_path(self, r, path, n, v_lo, v_hi, width, group, torch_f=0.1, phone_f=0.08, scale=1.0, tint=0.0,
                        reverse_frac=0.0, s_lo=None, s_hi=None, gid=-1.0, corridor=True):
        if path is None or n <= 0:
            return 0
        s = r.uniform(0.0 if s_lo is None else s_lo, path.L if s_hi is None else s_hi, n)
        x, y, ddx, ddy = path.point(s)
        lat = r.uniform(-width / 2, width / 2, n)
        x = x - ddy * lat; y = y + ddx * lat
        sgn = np.where(r.random(n) < reverse_frac, -1.0, 1.0)
        v = r.uniform(v_lo, v_hi, n)
        # the whole track (one wrap = v*T along the path) must stay clear, not just the start
        L = v * T * sgn
        ok = ~(self._blocked(x, y, corridor=corridor) | self._blocked(x + ddx * L, y + ddy * L, corridor=corridor)
               | self._blocked(x + ddx * L * 0.5, y + ddy * L * 0.5, corridor=corridor))
        x, y, ddx, ddy, sgn, v = x[ok], y[ok], ddx[ok], ddy[ok], sgn[ok], v[ok]
        n = len(x)
        kind, torch = self._kinds(n, r, torch_f, phone_f)
        self.B.add(n, x0=x, y0=y, dx=ddx * sgn, dy=ddy * sgn, v=v, s_off=r.random(n) * v * T, jit_a=r.uniform(0.2, 0.6, n),
                   jit_k=r.integers(2, 5, n).astype(float), ph=r.uniform(0, 6.283, n), seed=r.random(n), kind=kind,
                   torch=torch, scale=scale, tint=tint, walk_k=self._walk_k(v), group=group, gid=gid)
        return n

    def _streams(self, r):
        """Thin streams of walkers along the lawn edges, scene.json crowds.streams: straight lines in the arena
        frame, `from` / `to` = [s, l]; an end's s is an offset from the crowds key `from_ref` / `to_ref` when given.
        Streams on the camera side of crowds.front_s_m belong to the near zone, the others to the field."""
        cc = self.cfg["crowds"]
        lines = cc.get("streams", [])
        if not lines:
            return
        A = self._arena("streams")
        k = float(cc.get("stream_scale", 1.0)) * self.dens
        s_front = float(cc["front_s_m"]) if "front_s_m" in cc else math.inf
        for ln in lines:
            (sa, la), (sb, lb), dens = ln["from"], ln["to"], ln["density"]
            if "from_ref" in ln:
                sa = float(cc[ln["from_ref"]]) + sa
            if "to_ref" in ln:
                sb = float(cc[ln["to_ref"]]) + sb
            a = np.array(A.to_world(sa, la)); b = np.array(A.to_world(sb, lb))
            p = Polyline([a, b])
            n = int(dens * p.L * k)
            gid = float(len(self.groups))
            m = self._stream_on_path(r, p, n, 1.2, 1.9, 3.0, G_NEAR if sa < s_front else G_FIELD, torch_f=0.04, phone_f=0.04,
                                     reverse_frac=0.3, gid=gid, corridor=sa < s_front)
            mid = (a + b) / 2
            self.groups.append(dict(kind="stream", x=float(mid[0]), y=float(mid[1]), R=p.L / 2, n=int(m)))

    def _police(self, r):
        for fr in self.fronts:
            x, y, kind, rows, cols = fr.police_layout()
            n = len(x)
            start = self.B.n
            self.B.add(n, x0=x, y0=y, dx=fr.f[0], dy=fr.f[1], v=0.0, jit_a=0.08, jit_k=3.0, ph=r.uniform(0, 6.283, n),
                       seed=r.random(n), kind=kind, front=fr.fid, walk_k=0.0, group=G_POLICE)
            fr.police_idx = np.arange(start, start + n)
            ncols = int(fr.half_w * 2 / 1.15)
            for c in range(1, ncols - 1, 5):
                pair = fr.police_idx[(rows == 1) & ((cols == c) | (cols == c + 1))]
                if len(pair):
                    fr.charge_pairs.append((pair, float(r.normal(0, 0.35)), float(r.uniform(10.0, 14.0))))

    def _runners(self, r):
        """Corridors of people running across the dark ground between the groups (crowds.runner_corridors,
        [s, l] ends in the arena frame)."""
        cc = self.cfg["crowds"]
        k = float(cc.get("runner_scale", 1.0)) * self.dens
        corridors = [(c["from"], c["to"], c["agents"]) for c in cc.get("runner_corridors", [])]
        if corridors:
            self._arena("runner_corridors")
        for (sa, la), (sb, lb), n in corridors:
            a = np.array(self.arena.to_world(sa, la)); b = np.array(self.arena.to_world(sb, lb))
            gid = float(len(self.groups))
            m = self._stream_on_path(r, Polyline([a, b]), int(n * k), 3.2, 4.6, 5.0, G_RUNNER, torch_f=0.03, phone_f=0.06, gid=gid)
            mid = (a + b) / 2
            self.groups.append(dict(kind="runners", x=float(mid[0]), y=float(mid[1]), R=np.hypot(*(b - a)) / 2, n=int(m)))

    def _bridge(self, feats, r):
        """Two torch chains on the bridge whose OSM name contains crowds.bridge.osm_name_contains (in Paris the
        Pont d'Iena), with the lone figure in the gap; no bridge without that key."""
        bc = self.cfg["crowds"].get("bridge") or {}
        key = bc.get("osm_name_contains")
        ways = [] if not key else [f for f in feats[bc.get("layer", "landmarks")]
                                   if key in f["tags"].get("name", "") and f["type"] == "way"]
        if not ways:
            self.bridge = None
            return
        c = np.concatenate([np.asarray(f["coords"]) for f in ways])
        try:
            from shapely.geometry import Polygon, Point
            from shapely.ops import unary_union
            polys = []
            for w in feats["land"]:
                t = w["tags"]
                if t.get("natural") == "water" or t.get("waterway") == "riverbank":
                    for ring in ([w["coords"]] if w["type"] == "way" else w.get("outers", [])):
                        if len(ring) >= 4:
                            polys.append(Polygon(ring).buffer(0))
            water = unary_union(polys).buffer(6)
            over = np.array([pt for pt in c if water.contains(Point(pt))])
            if len(over) >= 4:
                c = over
        except Exception as e:  # noqa
            print("[crowd] water test failed", e)
        m = c.mean(axis=0)
        u, sv, vt = np.linalg.svd(c - m, full_matrices=False)
        axis = vt[0]
        proj = (c - m) @ axis
        L = max(float(proj.max() - proj.min()), 150.0)
        a = m - axis * L / 2; b = m + axis * L / 2
        dirv = (b - a) / L
        nrm = np.array([-dirv[1], dirv[0]])
        mid = (a + b) / 2
        off = float(self.cfg.get("crowds", {}).get("bridge_gap_offset_m", 0.0))
        ext = float(self.cfg.get("crowds", {}).get("bridge_chain_extend_m", 0.0))
        gc = mid + dirv * off
        self.bridge = {"a": a, "b": b, "mid": mid, "gap": gc, "dir": dirv, "nrm": nrm, "L": L}
        gap, width = 7.0, 22.0
        dens_b = float(self.cfg.get("crowds", {}).get("bridge_density", 0.3))
        for side in (-1, 1):
            tmax = (L / 2 - 2.0 + side * (-off)) + (ext if side > 0 else 0.0)
            n = int(max(tmax, 0) * width * dens_b * self.dens)
            t = r.uniform(gap, tmax, n)
            dens_t = 1.0 - (t - gap) / max(tmax, 1.0)
            keep = r.random(n) < 0.45 + 0.55 * dens_t
            t = t[keep]; n = len(t)
            lat = r.uniform(-width / 2, width / 2, n)
            x = gc[0] + dirv[0] * side * t + nrm[0] * lat; y = gc[1] + dirv[1] * side * t + nrm[1] * lat
            stand = r.random(n) < 0.6
            v = np.where(stand, 0.0, 0.25)
            self.B.add(n, x0=x, y0=y, dx=-side * dirv[0], dy=-side * dirv[1], v=v, s_off=r.random(n) * v * T, jit_a=0.15,
                       jit_k=2.0, ph=r.uniform(0, 6.283, n), seed=r.random(n), kind=9.0, torch=(r.random(n) < 0.42).astype(float),
                       walk_k=self._walk_k(v), group=G_BRIDGE, z=7.6)
        self.B.add(1, x0=gc[0], y0=gc[1], dx=dirv[0], dy=dirv[1], v=0.0, jit_a=0.0, seed=0.5, kind=9.0, group=G_LONE, z=7.6)
        print(f"[crowd] bridge L={L:.0f} m mid=({mid[0]:.0f},{mid[1]:.0f}) gap=({gc[0]:.0f},{gc[1]:.0f})")

    def _far(self, r):
        """Far masses (crowds.far_masses: world centre, radius, sub-clusters, agents) as sparse LOD clusters
        (in Paris the Trocadero esplanade and the right-bank quays, 1.4-2 km away)."""
        cc = self.cfg["crowds"]
        k = float(cc.get("far_scale", 1.0)) * self.dens
        for fm in cc.get("far_masses", []):
            (cx, cy), rad, nsub, n_tot = fm["centre"], fm["radius_m"], fm["subclusters"], int(fm["agents"] * k)
            subs = []
            for _ in range(400):
                if len(subs) >= nsub:
                    break
                a = r.uniform(0, 2 * math.pi); rr = rad * 0.7 * math.sqrt(r.random()); R = r.uniform(16.0, 28.0)
                sx, sy = cx + math.cos(a) * rr, cy + math.sin(a) * rr
                if any(math.hypot(sx - u, sy - w) < R + q + 10 for u, w, q in subs):
                    continue
                subs.append((sx, sy, R))
            for j, (sx, sy, R) in enumerate(subs):
                n = n_tot // max(len(subs), 1)
                u, w = self._blob(r, 0.0, 0.0, R, n, straggle=0.08)
                x = sx + u; y = sy + w
                ok = ~self._excluded(x, y, corridor=False)
                x, y = x[ok], y[ok]
                gid = self._new_gid("far_lod", sx, sy, R, len(x))
                # one torch-lit island per far mass, the rest dark silhouettes
                self._add_mass(r, x, y, G_FAR, gid, torch_f=0.45 if j == 0 else 0.0, phone_f=0.06, scale=1.5, tint=0.35,
                               drift=(1.0, 3.0), mill=(1.0, 2.2), surge=False)

    def _side_streets(self, r, fires):
        half = math.radians(10.0)
        small = _seg_pts(self.feats["roads"], self.cam_xy, self.view_dir, half, 500, 1800,
                         {"residential", "tertiary", "unclassified", "secondary", "primary"})
        r.shuffle(small)
        used = []
        n_disp = 0
        max_streets = int(self.cfg["crowds"].get("side_streets", 10))
        for a, b, L, d, cls in small:
            m = (a + b) / 2
            if any(np.hypot(*(m - u)) < 90 for u in used):
                continue
            used.append(m)
            n = int(r.integers(18, 48) * self.dens)
            lod = d > 900
            gid = float(len(self.groups))
            got = self._stream_on_path(r, Polyline([a, b]), n, 1.2, 2.4, 5.0, G_DISPERSE, reverse_frac=0.3, torch_f=0.0, phone_f=0.04,
                                       scale=1.35 if lod else 1.0, tint=0.3 if lod else 0.0, gid=gid, corridor=False)
            self.groups.append(dict(kind="street", x=float(m[0]), y=float(m[1]), R=L / 2, n=int(got)))
            n_disp += 1
            if n_disp >= max_streets:
                break

    def _gather(self, r, fires):
        for f in fires.medium + fires.small:
            if f["dist"] > 1900 or r.random() > 0.6:
                continue
            n = int(r.integers(8, 26) * self.dens)
            ang = r.uniform(0, 6.283, n)
            rad = f["radius"] + r.uniform(2.5, 7.0, n)
            x = f["x"] + np.cos(ang) * rad; y = f["y"] + np.sin(ang) * rad
            ok = ~self._excluded(x, y, corridor=False)
            x, y, ang = x[ok], y[ok], ang[ok]; n = len(x)
            if n == 0:
                continue
            self.B.add(n, x0=x, y0=y, dx=np.cos(ang), dy=np.sin(ang), v=0.0, jit_a=0.2, jit_k=2.0, ph=r.uniform(0, 6.283, n),
                       seed=r.random(n), kind=9.0, torch=0.0, walk_k=np.rint(T * 1.3),
                       group=G_GATHER, a1=1.2, a2=0.8, k1=1.0, k2=2.0, ph1=r.uniform(0, 6.283, n), ph2=r.uniform(0, 6.283, n), ang=ang)

    # ================================================================== props
    def _props(self, r, fires):
        for f in fires.medium + fires.small:
            kind = "vehicle" if (f["kind"] == "medium" and r.random() < 0.5) else "barricade"
            self.props.append((kind, f["x"], f["y"], r.uniform(0, 3.14), float(r.random())))
            if f["kind"] == "medium":
                for k in range(3):
                    self.props.append(("barricade", f["x"] + r.normal(0, 3), f["y"] + r.normal(0, 3), r.uniform(0, 3.14), float(r.random())))
        self.props += self.clash.props(r)
        half = math.radians(10.0)
        segs = _seg_pts(self.feats["roads"], self.cam_xy, self.view_dir, half, 550, 2400,
                        {"primary", "secondary", "trunk", "residential", "tertiary"})
        r.shuffle(segs)
        for a, b, L, d, cls in segs[:24]:
            for _ in range(int(r.integers(1, 4))):
                t = r.random()
                p = a + (b - a) * t
                dirv = (b - a) / L
                p = p + np.array([-dirv[1], dirv[0]]) * r.uniform(-5, 5)
                self.props.append(("vehicle", p[0], p[1], math.atan2(dirv[1], dirv[0]) + r.normal(0, 0.5), float(r.random())))
        parts = []
        for kind, x, y, rot, s in self.props:
            gz = float(self.ground(x, y))
            if kind == "vehicle":
                parts.append(box(x, y, gz + 0.2, 4.4, 1.9, 1.5, MATERIALS["vehicle"], s, rot=rot))
            elif kind == "emergency":
                parts.append(box(x, y, gz + 0.2, 5.4, 2.1, 2.4, MATERIALS["emergency"], s, rot=rot))
                parts.append(box(x, y, gz + 2.6, 1.2, 0.5, 0.25, MATERIALS["emergency"], s, p0=1.0, rot=rot))
            elif kind == "barricade":
                parts.append(box(x, y, gz, 1.3 + s, 0.9, 0.9 + 0.8 * s, MATERIALS["barricade"], s, rot=rot))
        self.prop_verts = np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)

    # ================================================================== packing
    def _pack(self):
        A = self.B.pack()
        for k, v in A.items():
            setattr(self, k, v)
        self.n = len(self.x0)
        self.lp = np.where(self.v > 0.05, self.v * T, 1.0)
        self.group = self.group.astype(np.int32)
        # the rave is a dark island: no torch / phone light anywhere near it
        if self.rave_c is not None:
            near_rave = np.hypot(self.x0 - self.rave_c[0], self.y0 - self.rave_c[1]) < self.rave_light_r
            self.torch = np.where(near_rave, 0.0, self.torch)
            self.kind = np.where(near_rave & (self.kind == MAT_PHONE), 9.0, self.kind)
        self.torch_b = self.torch > 0.5
        gz = self.ground(self.x0, self.y0) + 0.04
        self.z = np.where(np.isnan(self.z), gz, self.z)
        self.represents = np.where(self.scale > 1.2, 2.4, 1.0)
        # explosion: shockwave arrival per agent (static base position is accurate enough)
        self.t_shock = shock_arrival(self.x0, self.y0)
        self.blast_xy = tuple(float(v) for v in _events.EXPLOSION_POS)        # the timeline's explosion
        self.in_blast_view = np.hypot(self.x0 - self.blast_xy[0], self.y0 - self.blast_xy[1]) < 1500.0
        # per-agent uv extents (the shader draws silhouettes in metres)
        self.u_max = np.full(self.n, 0.6); self.v_max = np.full(self.n, 1.8)
        self.v_max[self.kind == MAT_PHONE] = 2.1
        fl = self.kind == MAT_CLOTH
        self.u_max[fl] = 1.0; self.v_max[fl] = 1.0

    def _finalize(self):
        """Subsets used by the per-frame event code."""
        # protesters near each front: candidates for falls and charge repulsion
        cands = {}
        zone = np.zeros(self.n, bool)
        near = self.group == G_NEAR
        for fr in self.fronts:
            rel = np.stack([self.x0 - fr.c[0], self.y0 - fr.c[1]], axis=1)
            along = rel @ fr.f; across = rel @ fr.g
            m = near & (along > 6) & (along < 48) & (np.abs(across) < fr.half_w + 10)
            zone |= m
            cands[fr.fid] = np.where(near & (along > 7) & (along < 26) & (np.abs(across) < fr.half_w))[0]
        self.zone_idx = np.where(zone)[0]
        self.clash.add_falls(cands, rng(self.cfg["seed"], 34), n_per_front=int(self.cfg["crowds"].get("falls_per_front", 12)))
        # agents that can be shoved by the armour column
        if self.armour is not None and getattr(self.armour, "path", None) is not None:
            d, _ = self.armour.path.distance(self.x0, self.y0)
            self.lane_idx = np.where(d < 18.0)[0]
        else:
            self.lane_idx = np.zeros(0, np.int64)

    # ================================================================== convoy (unchanged)
    def convoy_positions(self, t):
        """Vehicles along scene.json::crowds.convoy {path, t0, t1, n, gap_m}; none without it."""
        c = self.cfg["crowds"].get("convoy")
        if not c:
            return []
        P = np.array([tuple(p) for p in c["path"]])
        seg = np.linalg.norm(np.diff(P, axis=0), axis=1)
        L = seg.sum()
        u = (t - c["t0"]) / (c["t1"] - c["t0"])
        head = u * (L + c["gap_m"] * c["n"]) - c["gap_m"] * 0.5
        out = []
        for i in range(c["n"]):
            d = head - i * c["gap_m"] - 3.0 * math.sin(t * 0.7 + i)
            if d < 0 or d > L:
                continue
            k = 0
            while k < len(seg) - 1 and d > seg[k]:
                d -= seg[k]; k += 1
            dirv = (P[k + 1] - P[k]) / seg[k]
            pos = P[k] + dirv * d + np.array([-dirv[1], dirv[0]]) * 4.0
            out.append((pos[0], pos[1], float(terrain_height(pos[0], pos[1])), math.atan2(dirv[1], dirv[0]), 0.1 + 0.13 * i))
        return out

    def convoy_verts(self, t):
        parts = []
        for x, y, gz, rot, s in self.convoy_positions(t):
            parts.append(box(x, y, gz + 0.2, 5.4, 2.1, 2.4, MATERIALS["emergency"], s, rot=rot))
            parts.append(box(x, y, gz + 2.6, 1.2, 0.5, 0.25, MATERIALS["emergency"], s, p0=1.0, rot=rot))
        return np.concatenate(parts) if parts else np.zeros((0, STRIDE), np.float32)

    def convoy_lights(self, t):
        pos, col = [], []
        for x, y, gz, rot, s in self.convoy_positions(t):
            ph = (t * 1.6 + s * 3.0) % 1.0
            on = 1.0 if (ph < 0.06 or 0.12 < ph < 0.18) else 0.0
            pos.append((x, y, gz + 3.0, 16.0)); col.append((0.25 * 2.5 * on, 0.45 * 2.5 * on, 2.2 * 2.5 * on, 0.0))
        return (np.array(pos, np.float32).reshape(-1, 4), np.array(col, np.float32).reshape(-1, 4))

    # ================================================================== per frame
    def state(self, t):
        """Agent state at time t: positions, quad sizes, height scale, prone flag, leg phase."""
        tt = t % T
        n = self.n
        adv = (self.s_off + self.v * tt) % self.lp
        adv = np.where(self.v > 0.05, adv, 0.0)
        lat = self.jit_a * harmonic(tt, self.jit_k, self.ph)
        px = self.x0 + self.dx * adv - self.dy * lat
        py = self.y0 + self.dy * adv + self.dx * lat
        # milling (two orthogonal harmonics)
        m1 = self.a1 * harmonic(tt, self.k1, self.ph1); m2 = self.a2 * harmonic(tt, self.k2, self.ph2)
        ca, sa = np.cos(self.ang), np.sin(self.ang)
        px += m1 * ca - m2 * sa; py += m1 * sa + m2 * ca
        # shared group drift: the whole blob sways as a unit
        gd = harmonic(tt, self.gk, self.gph)
        px += self.gdx * gd; py += self.gdy * gd
        # surges / retreats at the fronts (0.2 Hz = 3 cycles per loop)
        sg = self.surge_a * harmonic(tt, 3.0, self.surge_ph)
        px += sg * self.surge_x; py += sg * self.surge_y
        hs = np.ones(n)                                   # vertical scale (ducking)
        w = self.w * self.scale; h = self.h * self.scale
        p1 = self.tint.copy()
        walk = np.where(self.walk_k > 0, harmonic(tt, self.walk_k, self.ph), 0.18 * harmonic(tt, 2.0, self.ph))
        # ---- police line motion + charges
        dxp, dyp = self.clash.police_displacement(tt, n)
        px += dxp; py += dyp
        # ---- charging officers shove the protesters in front of them
        ch = self.clash.charger_positions(tt, px, py)
        if len(ch) and len(self.zone_idx):
            zi = self.zone_idx
            dx = px[zi, None] - ch[None, :, 0]; dy = py[zi, None] - ch[None, :, 1]
            d = np.hypot(dx, dy)
            k = d.argmin(axis=1); dmin = d[np.arange(len(zi)), k]
            push = np.clip(12.0 - dmin, 0, None) * 0.85
            ux = dx[np.arange(len(zi)), k] / np.maximum(dmin, 0.3); uy = dy[np.arange(len(zi)), k] / np.maximum(dmin, 0.3)
            px[zi] += ux * push; py[zi] += uy * push
        # ---- tear gas: everyone within 60 m runs radially away, then drifts back
        for g in self.clash.gas:
            a = tt - g["t0"]
            if a < 0 or a > g["run"] + g["hold"] + g["back"]:
                continue
            env = float(window(tt, g["t0"], g["run"], g["hold"], g["back"]))
            dx = px - g["x"]; dy = py - g["y"]
            d = np.hypot(dx, dy)
            m = d < 60.0
            D = 11.0 * np.clip(1.0 - d / 60.0, 0, 1) ** 0.7 * env
            px += np.where(m, dx / np.maximum(d, 0.5) * D, 0.0); py += np.where(m, dy / np.maximum(d, 0.5) * D, 0.0)
            hs -= np.where(m, 0.12 * env * np.clip(1.0 - d / 60.0, 0, 1), 0.0)
        # ---- explosion: flash flinch, then the pressure wave ducks the crowd outward at 340 m/s
        if EXPLOSION_T - 0.1 < tt < EXPLOSION_T + 6.5:
            flinch = window(tt, EXPLOSION_T + 0.12, 0.12, 0.25, 0.45) * 0.12
            hs -= flinch * self.in_blast_view
            wave = window(tt, self.t_shock, 0.08, 0.14, 0.26)
            hs -= 0.3 * wave
            dx = px - self.blast_xy[0]; dy = py - self.blast_xy[1]
            d = np.maximum(np.hypot(dx, dy), 1.0)
            px += dx / d * 1.4 * wave; py += dy / d * 1.4 * wave
        # ---- armour: the crowd is shoved aside by the vehicles
        if self.armour is not None and len(self.lane_idx):
            V = self.armour.positions_xy(t)
            if len(V):
                li = self.lane_idx
                dx = px[li, None] - V[None, :, 0]; dy = py[li, None] - V[None, :, 1]
                d = np.hypot(dx, dy)
                k = d.argmin(axis=1); idx = np.arange(len(li)); dmin = d[idx, k]
                push = np.clip(9.5 - dmin, 0, None) * 0.9
                px[li] += dx[idx, k] / np.maximum(dmin, 0.3) * push; py[li] += dy[idx, k] / np.maximum(dmin, 0.3) * push
        # ---- falls / prone / dragged
        self.clash.apply_falls(tt, px, py, w, h, p1, walk)
        # keep the lone figure perfectly still
        lone = self.group == G_LONE
        px[lone] = self.x0[lone]; py[lone] = self.y0[lone]
        hs = np.clip(hs, 0.55, 1.0)
        return dict(tt=tt, px=px, py=py, pz=self.z, w=w, h=h * hs, hs=hs, p1=p1, walk=walk)

    def positions(self, t):
        st = self.state(t)
        return st["px"], st["py"]

    def vertices(self, t, cam_right, cam_fwd):
        """Billboard quads for all agents at time t (+ torch flames, batons, projectiles)."""
        st = self.state(t)
        tt, px, py, pz, w, h, p1, walk = st["tt"], st["px"], st["py"], st["pz"], st["w"], st["h"], st["p1"], st["walk"]
        n = self.n
        rx, ry = cam_right[0], cam_right[1]
        prone = p1 > 0.5
        u_max = np.where(prone, 1.8, self.u_max); v_max = np.where(prone, 0.6, self.v_max)
        # head bob with the stride (walkers only)
        bob = 0.06 * np.abs(walk) * (self.walk_k > 0) * (p1 < 0.5)
        V = np.zeros((n, 6, STRIDE), np.float32)
        corners = [(-0.5, 0.0, 0.0, 0.0), (0.5, 0.0, 1.0, 0.0), (0.5, 1.0, 1.0, 1.0), (-0.5, 0.0, 0.0, 0.0), (0.5, 1.0, 1.0, 1.0), (-0.5, 1.0, 0.0, 1.0)]
        zbase = pz + self.zoff + bob
        for k, (cx, cz, uu, vv) in enumerate(corners):
            V[:, k, 0] = px + rx * cx * w
            V[:, k, 1] = py + ry * cx * w
            V[:, k, 2] = zbase + cz * h
            V[:, k, 6] = uu * u_max; V[:, k, 7] = vv * v_max
        V[:, :, 3] = -cam_fwd[0]; V[:, :, 4] = -cam_fwd[1]; V[:, :, 5] = 0.0
        V[:, :, 8] = self.kind[:, None]
        V[:, :, 9] = self.seed[:, None]
        V[:, :, 10] = walk[:, None]
        V[:, :, 11] = p1[:, None]
        out = [V.reshape(-1, STRIDE)]
        # torches: small emissive quads held high (follow the agent, duck with it)
        ti = np.where(self.torch_b & ~prone)[0]
        if len(ti):
            Tq = np.zeros((len(ti), 6, STRIDE), np.float32)
            tw, th = 0.35, 0.55
            flick = 0.08 * np.sin(tt * 6.0 + self.phase_t(ti))
            sc = self.scale[ti]
            for k, (cx, cz, uu, vv) in enumerate(corners):
                Tq[:, k, 0] = px[ti] + rx * (cx * tw + 0.25) * sc
                Tq[:, k, 1] = py[ti] + ry * (cx * tw + 0.25) * sc
                Tq[:, k, 2] = pz[ti] + h[ti] * 0.97 + cz * th * sc + flick
                Tq[:, k, 6] = uu * tw; Tq[:, k, 7] = vv * th
            Tq[:, :, 3] = -cam_fwd[0]; Tq[:, :, 4] = -cam_fwd[1]
            Tq[:, :, 8] = MATERIALS["torch"]
            Tq[:, :, 9] = self.seed[ti][:, None]
            out.append(Tq.reshape(-1, STRIDE))
        out.append(self.clash.baton_verts(tt, px, py, pz))
        out.append(self.clash.projectile_verts(tt))
        return np.concatenate(out)

    def phase_t(self, idx):
        return self.ph[idx] * 3.0

    # ---- FX / lights exposed to render_frame
    def clash_fx(self, t, cam_pos, right):
        return self.clash.clash_fx(t, cam_pos, right)

    def clash_lights(self, t):
        return self.clash.lights(t)

    def torch_lights(self, t, max_n=78):
        """Aggregated warm lights for the torch islands (one per 32 m cell, brightest cells first).
        With torches grouped into islands the cell count stays well under the light budget."""
        if not hasattr(self, "_torch_cells"):
            ti = np.where(self.torch_b)[0]
            cell = float(self.cfg["crowds"].get("torch_light_cell_m", 40.0))
            min_n = int(self.cfg["crowds"].get("torch_light_min_torches", 6))
            gx = np.floor(self.x0[ti] / cell); gy = np.floor(self.y0[ti] / cell)
            keys = gx * 100000 + gy
            uniq, inv, counts = np.unique(keys, return_inverse=True, return_counts=True)
            order = np.argsort(-counts)
            order = order[counts[order] >= min_n]            # a lone torch or two does not light the ground
            pos, col = [], []
            for u in order:
                m = inv == u
                pos.append((self.x0[ti][m].mean(), self.y0[ti][m].mean(), self.z[ti][m].mean() + 2.4, 24.0))
                I = min(counts[u], 40) * 0.060          # 14% under the old 0.07 so the torch field yields to the rave
                col.append((1.0 * I, 0.5 * I, 0.18 * I, 0.0))
            self._torch_cells = (np.array(pos, np.float32).reshape(-1, 4), np.array(col, np.float32).reshape(-1, 4))
        pos, col = self._torch_cells
        return pos[:max_n], col[:max_n]
