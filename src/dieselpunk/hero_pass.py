"""Hero fly-by: ONE close pass of an EAST heavy bomber per loop, dropping propaganda leaflets.

    hp = HeroPass(cfg, cam0, fwd, right, up, aspect)
    hp.vertices(t)                      -> (N,12) float32  airframe + open bomb bay (empty when off screen)
    hp.fx_vertices(t, cam_pos, right, up) -> (M,12) float32  leaflet billboards, FX kind 48 (empty when none alive)
    hp.lights(t)                        -> (pos[K,4] xyz+radius, col[K,4])   K <= 4 (2 engine glows, bay lamp, tail strobe)
    hp.state(t)                         -> dict(pos, yaw, pitch, roll, vel, visible, bay_open)
    hp.drop_window()                    -> (t_open, t_close)  seconds, leaflets released while open
    hp.screen_path(step=0.1)            -> rows (t, sx, sy, apparent width fraction, distance m)
    hp.window()                         -> (t_start, t_end)   airframe completely off screen outside

Everything is a pure function of the loop time (t mod 15) and the REAL camera at that time
(src.core.common.camera_state, incl. the closed drift circle), so frames render independently and
frame 450 == frame 0: the airframe is off screen for t in [0, t_start) and (t_end, 15], and every
leaflet has faded before 15 s (per-leaflet life fade x a global fade in the last 1.5 s of the loop).

Path authoring is the FlightSystem convention: screen-space waypoints (t, sx, sy, dist) -- but each
waypoint is converted with the camera AT ITS OWN TIME, so the drift is already accounted for. The
bomber flies a straight constant-speed line between them (a shallow dive, slightly banked towards the
camera so the wing undersides -- with the EAST insignia -- face the lens).

Materials: everything reuses the dieselpunk ids (40 hull_east, 42 insignia_east, 44 engine_glow,
46 nav_light, 61 prop_disc). The leaflets are FX kind 48 (see HERO_INTEGRATION.md for the GLSL branch).
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from src.architecture.city import STRIDE
from src.architecture.landmarks import leaflet_hits_landmark as leaflet_hits_tower
from src.core.common import camera_state, look_matrices, rng, terrain_height
from . import geom as G
from .aircraft import template
from .materials import MATERIALS_DP as M, EAST, HULL, INSIGNIA, PAINT, METAL, RADIAL, NAV_STROBE

KIND_HERO_LEAFLET = 48          # FX kind reserved for the close-up leaflets (billboard.frag)
LOOP_S = 15.0
SEED_SALT = 48                  # rng(cfg["seed"], 48, ...) for everything in this module

_EMPTY = np.zeros((0, STRIDE), np.float32)

# GLSL branch for FX kind 48 -- paste into src/shaders/billboard.frag (needs hash21 from that file) and call it
# first in main(); the identical text is compile-checked by preview_hero.py. Copy also in HERO_INTEGRATION.md.
LEAFLET_GLSL = r"""
// ================================================================== hero leaflets (FX kind 48, src/dieselpunk/hero_pass.py)
// Close-up propaganda leaflet: pale bone paper (0.30 x 0.20 m, boosted ~x2 for legibility) tumbling in the air.
// Camera-facing square quad, uv 0..1. seed = per-leaflet random; p0 = tumble phase (turns);
// p1 = alpha (fractional part) + 10 * fire-light factor (integer part / 10, 0..3).
// Two-sided: printed face (header + two dark text bands + emblem block) / blank reverse with one block.
// Foreshortened by the tumble, lit warm from below (the fires), cold and dark on the sky side, glinting when
// the sheet turns face-on. Returns true when `kind` is 48; `color` is premultiplied.
bool hero_leaflet(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    color = vec4(0.0);
    if (kind != 48) return false;
    float alpha = fract(p1);
    float light = floor(p1 + 1e-4) * 0.1;
    vec2 p = uv * 2.0 - 1.0;
    float ph = p0 * 6.2831853;
    float spin = ph * 0.5 + seed * 6.2831853;                 // slow spin about the view axis
    float cs = cos(spin), sn = sin(spin);
    vec2 q = vec2(cs * p.x + sn * p.y, -sn * p.x + cs * p.y);
    float flip = cos(ph);                                     // flip about the long axis: |flip| = foreshortening
    float fs = max(abs(flip), 0.06);
    vec2 hsz = vec2(0.82, 0.55 * fs);                         // paper half-size in quad units (3:2 sheet)
    vec2 r = q / hsz;
    if (abs(r.x) > 1.0 || abs(r.y) > 1.0) return true;
    vec2 luv = r * 0.5 + 0.5;
    bool back = flip < 0.0;
    vec3 paper = vec3(0.86, 0.80, 0.66) * (0.92 + 0.08 * hash21(vec2(seed * 91.0, 3.0)));   // EAST bone
    float ink = 0.0;
    if (!back) {
        ink += step(0.08, luv.y) * step(luv.y, 0.22) * step(0.10, luv.x) * step(luv.x, 0.90);   // bold header
        ink += step(0.34, luv.y) * step(luv.y, 0.42) * step(0.08, luv.x) * step(luv.x, 0.92);   // text band 1
        ink += step(0.50, luv.y) * step(luv.y, 0.58) * step(0.08, luv.x) * step(luv.x, 0.80);   // text band 2
        ink += step(0.70, luv.y) * step(luv.y, 0.90) * step(0.32, luv.x) * step(luv.x, 0.68);   // emblem block
    } else {
        ink += step(0.32, luv.y) * step(luv.y, 0.68) * step(0.18, luv.x) * step(luv.x, 0.82) * 0.6;
    }
    ink = clamp(ink, 0.0, 1.0) * (0.7 + 0.3 * hash21(floor(luv * vec2(8.0, 12.0)) + seed));    // broken print
    vec3 c = mix(paper, vec3(0.12, 0.10, 0.09), ink);
    float below = clamp(0.5 - 0.5 * q.y, 0.0, 1.0);          // 1 at the bottom of the quad (faces the fires)
    // most sheets are dim (edge-on / turned away); the ones swinging face-on to the fires flash -> glitter
    float glint = pow(fs, 4.0) * (0.5 + 0.5 * sin(ph * 2.0 + seed * 20.0));
    vec3 warm = vec3(1.0, 0.68, 0.42), cold = vec3(0.30, 0.34, 0.50);
    vec3 lit = c * (cold * 0.10 + warm * light * (0.18 + 0.55 * below) * (0.30 + 1.8 * glint));
    float edge = smoothstep(1.0, 0.8, max(abs(r.x), abs(r.y)));
    float a = alpha * mix(0.6, 0.85, edge);
    color = vec4(lit * a, a);
    return true;
}
"""
# call site for billboard.frag main(), first thing after `int kind = int(v_mat + 0.5);`
LEAFLET_GLSL_CALL = ("    { vec4 hc; if (hero_leaflet(kind, v_uv, v_seed, v_p0, v_p1, u_time, hc)) "
                     "{ if (hc.a < 0.004) discard; o_color = hc; return; } }")


# ------------------------------------------------------------------------------ helpers
def _screen_to_world(cam, fwd, right, up, vfov, aspect, sx, sy, dist):
    ty = math.tan(vfov / 2)
    tx = ty * aspect
    d = fwd + right * ((sx * 2 - 1) * tx) + up * ((1 - sy * 2) * ty)
    d = d / np.linalg.norm(d)
    return cam + d * dist


def _smooth(a, b, x):
    u = np.clip((x - a) / (b - a + 1e-12), 0.0, 1.0)
    return u * u * (3 - 2 * u)


def _quads(centers, size, right, up, kinds, seeds, p0, p1):
    """Centred camera-facing square quads (n*6, 12); uv 0..1."""
    n = len(centers)
    V = np.zeros((n, 6, STRIDE), np.float32)
    corners = [(-0.5, -0.5, 0.0, 0.0), (0.5, -0.5, 1.0, 0.0), (0.5, 0.5, 1.0, 1.0),
               (-0.5, -0.5, 0.0, 0.0), (0.5, 0.5, 1.0, 1.0), (-0.5, 0.5, 0.0, 1.0)]
    for k, (cx, cy, u, v) in enumerate(corners):
        V[:, k, 0:3] = centers + right[None] * (cx * size)[:, None] + up[None] * (cy * size)[:, None]
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 5] = 1.0
    V[:, :, 8] = float(kinds)
    V[:, :, 9] = np.asarray(seeds, np.float32)[:, None]
    V[:, :, 10] = np.asarray(p0, np.float32)[:, None]
    V[:, :, 11] = np.asarray(p1, np.float32)[:, None]
    return V.reshape(-1, STRIDE)


# ------------------------------------------------------------------------------ airframe
@lru_cache(maxsize=4)
def hero_template(seed: float = 0.31) -> np.ndarray:
    """EAST heavy bomber + open bomb bay / leaflet dispenser hatch (body frame, cached).

    Bay: x -3.6..+1.4 (under the wing centre section), 2.1 m wide, doors swung 65 deg down and out,
    a dark interior box (hull METAL variant), a dispenser chute at the rear lip and a faint warm lamp
    inside (engine_glow, RADIAL, low intensity) so the open belly reads as a hole with something in it.
    An extra EAST roundel is painted on the UNDERSIDE of each wing between the nacelles, where the film
    camera (below and in front) sees it."""
    hull, ins = HULL[EAST], INSIGNIA[EAST]
    P = [template("east_bomber", EAST, seed)]
    x0, x1, hw, zb = -3.6, 1.4, 1.05, -1.42
    # interior: open-bottomed box, dark metal
    P.append(G.loft([G.rect_z(zb, x1 - x0, 2 * hw, cx=0.5 * (x0 + x1)), G.rect_z(-0.25, x1 - x0, 2 * hw, cx=0.5 * (x0 + x1))],
                    hull, seed, 0.0, METAL, cap_start=False, cap_end=True))
    # bay doors, hinged along the belly edges, hanging 65 deg down-and-out (double-sided)
    a = math.radians(65.0)
    L = 1.35
    for sgn in (1.0, -1.0):
        yh = sgn * hw
        yo = sgn * (hw + L * math.cos(a))
        zo = zb - L * math.sin(a)
        door = G.quad((x0, yh, zb), (x1, yh, zb), (x1, yo, zo), (x0, yo, zo), hull, seed, 0.0, PAINT,
                      uvs=((0, 0), (x1 - x0, 0), (x1 - x0, L), (0, L)), double=True)
        P.append(door)
        # door actuator struts
        P.append(G.beam((x0 + 1.2, sgn * (hw - 0.3), zb + 0.6), (x0 + 1.2, yo * 0.92, zo + 0.25), 0.07, hull, seed, 0.0, METAL))
        P.append(G.beam((x1 - 1.2, sgn * (hw - 0.3), zb + 0.6), (x1 - 1.2, yo * 0.92, zo + 0.25), 0.07, hull, seed, 0.0, METAL))
    # dispenser chute at the rear lip + a paper-stack bundle inside (pale, insignia material gives bone/rust paper)
    P.append(G.box((x0 + 0.55, 0.0, zb - 0.35), (0.9, 1.3, 0.7), hull, seed, 0.0, METAL))
    P.append(G.loft([G.rect_z(zb + 0.02, 2.4, 1.2, cx=-0.6), G.rect_z(zb + 0.6, 2.4, 1.2, cx=-0.6)], hull, seed, 0.0, METAL,
                    cap_start=True, cap_end=False))
    # faint warm lamp in the bay (engine_glow material, radial type, low intensity)
    P.append(G.box((x0 + 2.6, 0.0, -0.45), (0.5, 0.5, 0.18), M["engine_glow"], RADIAL, 0.0, 0.35))
    # big underside roundels between the nacelles (y ~ 7.3), facing DOWN
    wing_st = [(3.2, 1.3, -0.25, 5.8, 1.00), (2.3, 17.5, 0.75, 2.6, 0.30)]
    (xa, ya, za, ca, ta), (xb, yb, zbb, cb, tb) = wing_st
    f = (7.3 - ya) / (yb - ya)
    x_le = xa + (xb - xa) * f; z = za + (zbb - za) * f; c = ca + (cb - ca) * f; th = ta + (tb - ta) * f
    dz = (zbb - za) / (yb - ya)
    up = np.array([0.0, -dz, 1.0]); up /= np.linalg.norm(up)
    fwd = np.array([1.0, 0.0, 0.0]); side = np.cross(up, fwd)
    sz = min(2.6, 0.55 * c)
    dec = G.decal(np.array([x_le - 0.5 * c, 7.3, z - 0.39 * th]) - up * 0.06, side, fwd, sz, sz, ins, seed)
    P.append(dec)
    P.append(G.mirror_y(dec))
    return G.cat(P)


# ------------------------------------------------------------------------------ the pass
class HeroPass:
    # Screen-space waypoints (t, sx, sy, dist) -- each converted with the camera at ITS time. The scene sets them in
    # cfg hero_pass.path {"t0", "a": [sx, sy, dist], "t1", "b": [...]} (and hero_pass.bay_s); this generic default is a
    # plain crossing from above the top-right corner down to the lower left, closest ~200 m, late in the loop.
    DEFAULT_PATH = {
        "t0": 10.5, "a": (1.25, -0.10, 300.0),
        "t1": 13.5, "b": (-0.25, 0.40, 170.0),
    }
    ROLL_DEG = 16.0            # right bank (belly towards the camera, which sits on the port side)
    PITCH_AOA_DEG = 6.0        # nose above the flight path (the attitude reads ~13 deg nose-down, the path dives ~19)
    RPS = 15.0                 # prop turns per second (p0 of the discs)
    SCALE = 1.0
    BAY = (0.25, 0.20)         # default: bay opens BAY[0] s after t0, closes BAY[1] s before t1 (cfg hero_pass.bay_s)
    # leaflets
    N_LEAFLETS = 2200
    LEAFLET_W, LEAFLET_H = 0.30, 0.20        # metres, real
    LEAFLET_BOOST = 2.2                      # legibility boost at 100-400 m (0.66 m sheet ~ 6 art px at 200 m)
    LOOP_FADE = (13.4, 14.9)                 # global alpha fade of the leaflets: everything gone before frame 449

    def __init__(self, cfg, cam0, fwd, right, up, aspect, seed=None):
        self.cfg = cfg or {}
        self.cam0, self.fwd0, self.right0, self.up0, self.aspect = cam0, fwd, right, up, aspect
        self.vfov = cam0["vfov"]
        self.seed = int(self.cfg.get("seed", 1830)) if seed is None else int(seed)
        hp = self.cfg.get("hero_pass", {}) if isinstance(self.cfg, dict) else {}
        self.scale = float(hp.get("scale", self.SCALE))
        self.roll = math.radians(float(hp.get("roll_deg", self.ROLL_DEG)))
        self.n_leaflets = int(hp.get("leaflets", self.N_LEAFLETS))
        self.boost = float(hp.get("leaflet_boost", self.LEAFLET_BOOST))
        self._cam_cache = {}
        # ---- world path
        self.path, self.bay = self.path_spec(self.cfg)
        self.t0, self.t1 = float(self.path["t0"]), float(self.path["t1"])
        self.p0 = self._screen_point(self.t0, *self.path["a"])
        self.p1 = self._screen_point(self.t1, *self.path["b"])
        self.vel = (self.p1 - self.p0) / (self.t1 - self.t0)
        self.speed = float(np.linalg.norm(self.vel))
        vh = math.hypot(self.vel[0], self.vel[1])
        self.yaw = math.atan2(self.vel[1], self.vel[0])
        self.path_pitch = math.atan2(self.vel[2], vh)
        self.pitch = self.path_pitch + math.radians(self.PITCH_AOA_DEG)
        self.tpl = hero_template(0.31)
        self._radius = float(np.linalg.norm(self.tpl[:, :3], axis=1).max()) * self.scale
        # on-screen window: first / last time any part of the airframe is inside the frame (+2 % margin)
        self.t_start, self.t_end = self._find_window()
        # ---- wind
        w = np.array(list(self.cfg.get("smoke", {}).get("wind", [-0.5, 0.85])) + [0.0], np.float64)
        w /= np.linalg.norm(w) + 1e-9
        self.wind = w * float(self.cfg.get("smoke", {}).get("wind_speed", 1.6)) * 1.5     # paper catches more wind than smoke drifts
        self._build_leaflets()
        self._probe = _FireProbe(self.cfg)

    @classmethod
    def path_spec(cls, cfg):
        """(path, bay) of the scene: cfg hero_pass.path / hero_pass.bay_s, else the generic defaults."""
        hp = (cfg or {}).get("hero_pass", {}) if isinstance(cfg, dict) else {}
        return dict(hp.get("path") or cls.DEFAULT_PATH), tuple(hp.get("bay_s", cls.BAY))

    # ------------------------------------------------------------------ camera
    def _cam(self, t):
        """Real camera (incl. the closed drift) at loop time t -> (cam, view, proj, fwd, right, up)."""
        key = round(float(t), 5)
        c = self._cam_cache.get(key)
        if c is None:
            if "camera" in self.cfg:
                cam = camera_state(self.cfg, (t % LOOP_S) / LOOP_S)
            else:
                cam = self.cam0
            view, proj, fwd, right, up = look_matrices(cam["pos"], cam["yaw"], cam["pitch"], cam["vfov"], self.aspect,
                                                       cam["near"], cam["far"], roll=cam.get("roll", 0.0))
            c = (cam, view, proj, fwd, right, up)
            if len(self._cam_cache) > 4096:
                self._cam_cache.clear()
            self._cam_cache[key] = c
        return c

    def _screen_point(self, t, sx, sy, dist):
        cam, view, proj, fwd, right, up = self._cam(t)
        return _screen_to_world(cam["pos"], fwd, right, up, cam["vfov"], self.aspect, sx, sy, dist)

    def project(self, t, pts):
        """World points (N,3) -> (sx, sy, depth) with sx/sy in frame fractions (0..1 inside)."""
        cam, view, proj, fwd, right, up = self._cam(t)
        P = np.asarray(pts, np.float64)
        h = np.c_[P, np.ones(len(P))] @ (proj @ view).T
        w = np.where(np.abs(h[:, 3]) < 1e-9, 1e-9, h[:, 3])
        ndc = h[:, :3] / w[:, None]
        sx = (ndc[:, 0] + 1) * 0.5
        sy = (1 - ndc[:, 1]) * 0.5
        return sx, sy, -(view @ np.c_[P, np.ones(len(P))].T).T[:, 2]

    # ------------------------------------------------------------------ state
    def _pos(self, t):
        return self.p0 + self.vel * (t - self.t0)

    def state(self, t):
        t = float(t) % LOOP_S
        if not (self.t_start <= t <= self.t_end):
            return {"visible": False, "bay_open": False}
        s = self.seed * 1e-3
        # gentle turbulence -- tiny, the pass is short
        wob = np.array([math.sin(t * 1.7 + s) * 0.25, math.cos(t * 1.3 + s) * 0.25, math.sin(t * 2.1 + s) * 0.45])
        bo, bc = self.drop_window()
        return {"pos": self._pos(t) + wob, "yaw": self.yaw, "pitch": self.pitch + 0.004 * math.sin(t * 2.3),
                "roll": self.roll + 0.012 * math.sin(t * 1.9 + s), "vel": self.vel.copy(), "visible": True,
                "bay_open": bo <= t <= bc, "dist": float(np.linalg.norm(self._pos(t) - self._cam(t)[0]["pos"]))}

    def window(self):
        return self.t_start, self.t_end

    def drop_window(self):
        return self.t0 + self.bay[0], self.t1 - self.bay[1]

    def _find_window(self):
        """Scan the loop at 1/120 s for the first / last time the airframe's projected bounding box touches
        the frame (2 % margin) -- the straight path never re-enters, so this is one interval."""
        Mrot = G.rot_matrix(self.yaw, self.pitch, self.roll)
        # sparse sample of the template surface for the box test
        idx = np.arange(0, len(self.tpl), max(1, len(self.tpl) // 400))
        local = (self.tpl[idx, :3] * self.scale) @ Mrot.T
        ts = np.arange(max(0.0, self.t0 - 1.5), min(LOOP_S, self.t1 + 1.5), 1.0 / 120.0)
        on = []
        for t in ts:
            pts = local + self._pos(t)
            sx, sy, d = self.project(t, pts)
            ok = (d > 1.0) & (sx > -0.02) & (sx < 1.02) & (sy > -0.02) & (sy < 1.02)
            on.append(bool(ok.any()))
        on = np.array(on)
        if not on.any():
            return self.t0, self.t1
        i0, i1 = int(np.argmax(on)), int(len(on) - 1 - np.argmax(on[::-1]))
        return float(ts[max(0, i0 - 1)]), float(ts[min(len(ts) - 1, i1 + 1)])

    # ------------------------------------------------------------------ geometry
    def vertices(self, t):
        st = self.state(t)
        if not st["visible"]:
            return _EMPTY.copy()
        tl = float(t) % LOOP_S
        v = self.tpl.copy()
        pm = v[:, 8] == M["prop_disc"]
        v[pm, 10] = (tl * self.RPS + v[pm, 9]) % 1.0
        return G.transform(v, st["pos"], G.rot_matrix(st["yaw"], st["pitch"], st["roll"]), self.scale)

    def hatch_world(self, t):
        st = self.state(t)
        if not st["visible"]:
            return None
        return st["pos"] + G.rot_matrix(st["yaw"], st["pitch"], st["roll"]) @ (np.array([-2.2, 0.0, -2.1]) * self.scale)

    # ------------------------------------------------------------------ lights
    def lights(self, t):
        """<= 4 small lights: port / starboard engine glow (warm, flickering), the bay lamp, the tail strobe."""
        st = self.state(t)
        if not st["visible"]:
            return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)
        tl = float(t) % LOOP_S
        Mrot = G.rot_matrix(st["yaw"], st["pitch"], st["roll"])
        pos, col = [], []
        for yy in (7.3, -7.3):
            fl = 0.8 + 0.2 * math.sin(tl * 11.0 + yy)
            pos.append((*(st["pos"] + Mrot @ (np.array([1.4, yy, -0.6]) * self.scale)), 10.0))
            col.append((*(np.array([1.0, 0.40, 0.12]) * 0.12 * fl), 0.0))
        # no bay lamp / tail strobe: keep the airframe a silhouette against the fire-lit smoke
        return np.array(pos, np.float32).reshape(-1, 4), np.array(col, np.float32).reshape(-1, 4)

    # ------------------------------------------------------------------ leaflets
    def _build_leaflets(self):
        r = rng(self.seed, SEED_SALT, 1)
        n = self.n_leaflets
        bo, bc = self.drop_window()
        # release times: dense stream, slightly bunched (the dispenser feeds bundles)
        tr = np.sort(r.uniform(bo, bc, n))
        tr += 0.04 * np.sin(tr * 9.0)
        tr = np.clip(tr, bo, bc)
        Mrot = G.rot_matrix(self.yaw, self.pitch, self.roll)
        hatch = np.array([-2.2, 0.0, -2.1]) * self.scale
        rel = self.p0[None] + self.vel[None] * (tr - self.t0)[:, None] + (Mrot @ hatch)[None]
        rel = rel + r.normal(0.0, 0.35, (n, 3)) * np.array([1.0, 1.0, 0.4])
        # initial velocity: 60 % of the aircraft's + scatter (the slipstream throws them back and down)
        v0 = self.vel[None] * 0.6 + r.normal(0.0, 1.0, (n, 3)) * np.array([4.5, 4.5, 2.5]) + np.array([0.0, 0.0, -2.0])
        self.L = {
            "tr": tr.astype(np.float64), "rel": rel, "v0": v0,
            "vt": r.uniform(1.5, 2.5, n),                      # terminal fall speed m/s
            "tau": r.uniform(0.5, 1.3, n),                     # slipstream decay (s)
            "gl_amp": r.uniform(0.5, 1.6, n),                  # side-glide amplitude (m)
            "gl_ph": r.uniform(0, 2 * np.pi, n),
            "gl_dir": (lambda a: np.stack([np.cos(a), np.sin(a), np.zeros(n)], 1))(r.uniform(0, 2 * np.pi, n)),
            "diff": r.normal(0.0, 0.9, (n, 3)) * np.array([1.0, 1.0, 0.5]),   # slow turbulent spreading (m / sqrt(s))
            "tumble0": r.random(n), "tumble_rate": r.uniform(0.7, 1.9, n) * np.where(r.random(n) < 0.5, 1, -1),
            "life": r.uniform(4.5, 8.0, n),                    # per-leaflet life before it is lost in the dark (s)
            "seed": r.random(n), "size": r.uniform(0.85, 1.15, n),
        }

    def leaflet_positions(self, t):
        """(P (n,3), alpha (n,), tumble (n,), alive mask (N,)) of the leaflets alive at loop time t."""
        tl = float(t) % LOOP_S
        L = self.L
        age = tl - L["tr"]
        none = (np.zeros((0, 3)), np.zeros(0), np.zeros(0), np.zeros(len(age), bool))
        loop_fade = 1.0 - _smooth(self.LOOP_FADE[0], self.LOOP_FADE[1], tl)
        if loop_fade <= 1e-3:
            return none
        life_fade = 1.0 - _smooth(L["life"] - 1.6, L["life"], age)
        alive = (age >= 0.0) & (life_fade * loop_fade > 0.02)
        if not alive.any():
            return none
        a = age[alive]
        tau = L["tau"][alive]
        dec = tau * (1.0 - np.exp(-a / tau))                   # integral of v0 e^{-a/tau}: slipstream carry
        P = L["rel"][alive] + L["v0"][alive] * dec[:, None]
        # fall: approaches the terminal speed in ~0.6 s
        tf = 0.6
        fall = L["vt"][alive] * (a - tf * (1.0 - np.exp(-a / tf)))
        P[:, 2] -= fall
        # wind drift (full after the slipstream dies) + 2 Hz side-to-side glide
        P += self.wind[None] * (a - dec)[:, None]
        P += L["diff"][alive] * np.sqrt(a)[:, None]
        P += L["gl_dir"][alive] * (L["gl_amp"][alive] * np.sin(2 * np.pi * 2.0 * a + L["gl_ph"][alive]))[:, None]
        P[:, 2] += 0.12 * L["gl_amp"][alive] * np.cos(2 * np.pi * 4.0 * a + L["gl_ph"][alive])   # small bob
        alpha = life_fade[alive] * loop_fade * np.clip(a / 0.08, 0.0, 1.0)
        tumble = (L["tumble0"][alive] + L["tumble_rate"][alive] * a) % 1.0
        return P, alpha, tumble, alive

    def fx_vertices(self, t, cam_pos, right, up):
        """Leaflet billboards (FX kind 48). seed = per-leaflet random, p0 = tumble phase (turns),
        p1 = alpha (0..1) + 10 * fire-light factor (0..~3, how much warm light reaches the leaflet)."""
        P, alpha, tumble, alive = self.leaflet_positions(t)
        if len(P) == 0:
            return _EMPTY.copy()
        L = self.L
        tl = float(t) % LOOP_S
        seeds = L["seed"][alive]; size = L["size"][alive]
        # 3D: the sheet, or any corner of it, sits on a sightline through the tower volume
        half = 0.5 * math.hypot(self.LEAFLET_W, self.LEAFLET_H) * self.boost * size
        near = leaflet_hits_tower(P, cam_pos, right, up, half, half)
        if near.any():
            keep = ~near
            P, alpha, tumble, seeds, size = P[keep], alpha[keep], tumble[keep], seeds[keep], size[keep]
            if len(P) == 0:
                return _EMPTY.copy()
        # quad side: the rotated boosted rectangle must fit (diagonal)
        side = math.hypot(self.LEAFLET_W, self.LEAFLET_H) * self.boost * size
        light = np.clip(self._probe.factor(P, tl), 0.0, 3.0)
        p1 = np.clip(alpha, 0.0, 0.999) + np.round(light * 10.0)           # integer part / 10 = light, fract = alpha
        return _quads(P, side, np.asarray(right, np.float64), np.asarray(up, np.float64), KIND_HERO_LEAFLET, seeds, tumble, p1)

    # ------------------------------------------------------------------ docs
    def screen_path(self, step=0.1):
        """Rows (t, sx, sy, width_frac, dist_m) of the airframe centre; width = projected span extent / frame width."""
        rows = []
        Mrot = G.rot_matrix(self.yaw, self.pitch, self.roll)
        idx = np.arange(0, len(self.tpl), max(1, len(self.tpl) // 600))
        local = (self.tpl[idx, :3] * self.scale) @ Mrot.T
        t = self.t_start
        while t <= self.t_end + 1e-6:
            pos = self._pos(t)
            sx, sy, d = self.project(t, (local + pos))
            ok = d > 1.0
            cx, cy, _ = self.project(t, pos[None])
            w = float(sx[ok].max() - sx[ok].min()) if ok.any() else 0.0
            rows.append((round(t, 2), float(cx[0]), float(cy[0]), w, float(np.linalg.norm(pos - self._cam(t)[0]["pos"]))))
            t += step
        return rows

    def screen_bbox(self, t):
        """Projected bounding box (x0, y0, x1, y1) in frame fractions of the airframe at t, or None when off screen."""
        st = self.state(t)
        if not st["visible"]:
            return None
        Mrot = G.rot_matrix(st["yaw"], st["pitch"], st["roll"])
        idx = np.arange(0, len(self.tpl), max(1, len(self.tpl) // 600))
        sx, sy, d = self.project(t, (self.tpl[idx, :3] * self.scale) @ Mrot.T + st["pos"])
        ok = d > 1.0
        if not ok.any():
            return None
        return float(sx[ok].min()), float(sy[ok].min()), float(sx[ok].max()), float(sy[ok].max())

    def text_overlap(self, rect=(0.078, 0.611, 0.922, 0.809), step=1 / 30):
        """Seconds during which the airframe's screen box intersects the text block rectangle."""
        n = 0
        t = self.t_start
        while t <= self.t_end:
            b = self.screen_bbox(t)
            if b and b[0] < rect[2] and b[2] > rect[0] and b[1] < rect[3] and b[3] > rect[1]:
                n += 1
            t += step
        return n * step

    def closest_approach(self):
        ts = np.arange(self.t_start, self.t_end, 1 / 60)
        d = [np.linalg.norm(self._pos(t) - self._cam(t)[0]["pos"]) for t in ts]
        i = int(np.argmin(d))
        return float(ts[i]), float(d[i])

    def describe(self):
        bo, bc = self.drop_window()
        tc, dc = self.closest_approach()
        return (f"HeroPass: EAST bomber, on screen {self.t_start:.2f}-{self.t_end:.2f} s, path {self.t0}-{self.t1} s, "
                f"speed {self.speed:.1f} m/s, heading {math.degrees(self.yaw):.1f} deg, dive {math.degrees(self.path_pitch):.1f} deg "
                f"(attitude {math.degrees(self.pitch):.1f}), bank {math.degrees(self.roll):.1f} deg, closest {dc:.0f} m at {tc:.2f} s, "
                f"bay open {bo:.2f}-{bc:.2f} s, {self.n_leaflets} leaflets, alt {self.p0[2]:.0f}->{self.p1[2]:.0f} m")


class _FireProbe:
    """Tiny CPU light probe (same attenuation shape as lighting.frag) for the warm tint of the leaflets:
    the authored large fires of scene.json with their growth / decay envelopes. Normalised so a leaflet
    ~200 m above the fire-lit ground reads ~0.6-1.2 (Paris: above the Champ de Mars)."""

    def __init__(self, cfg):
        self.f = []
        for f in cfg.get("fires", {}).get("large", []):
            z = float(terrain_height(f["x"], f["y"])) + f["height"] * 0.6
            self.f.append((f["x"], f["y"], z, f["radius"] * 3.0, f["intensity"], f.get("grow_start_s"), f.get("grow_end_s"),
                           f.get("decay_start_s"), f.get("decay_end_s")))

    def factor(self, P, t):
        if not self.f or len(P) == 0:
            return np.full(len(P), 0.8)
        out = np.zeros(len(P))
        for (x, y, z, r, I, g0, g1, d0, d1) in self.f:
            g = 1.0
            if g0 is not None:
                g = 0.15 + 0.85 * float(_smooth(g0, g1, t))
            if d0 is not None:
                g *= 1.0 - 0.92 * float(_smooth(d0, d1, t))
            d2 = ((P - np.array([x, y, z])) ** 2).sum(1)
            out += I * g * r * r / (d2 + r * r)
        return out * 6.0


if __name__ == "__main__":
    from src.core.common import load_config
    cfg = load_config()
    aspect = cfg["output"]["width"] / cfg["output"]["height"]
    cam0 = camera_state(cfg, 0.0)
    _, _, fwd, right, up = look_matrices(cam0["pos"], cam0["yaw"], cam0["pitch"], cam0["vfov"], aspect, cam0["near"], cam0["far"])
    hp = HeroPass(cfg, cam0, fwd, right, up, aspect)
    print(hp.describe())
    for row in hp.screen_path(0.25):
        print("t=%5.2f  sx=%6.3f  sy=%6.3f  width=%4.2f  dist=%4.0f m" % row)
    import time as _t
    t0 = _t.time()
    for t in np.linspace(hp.t_start, 14.9, 60):
        v = hp.vertices(t); f = hp.fx_vertices(t, cam0["pos"], right, up); hp.lights(t)
    print(f"per-frame cost {(_t.time() - t0) / 60 * 1000:.2f} ms, airframe {len(hp.vertices(hp.t0 + 1)):,} verts, "
          f"leaflets max {max(len(hp.fx_vertices(t, cam0['pos'], right, up)) // 6 for t in np.linspace(11, 14.9, 40))}")
    print("off screen at t=0:", len(hp.vertices(0.0)) == 0 and len(hp.fx_vertices(0.0, cam0["pos"], right, up)) == 0,
          " at t=14.967:", len(hp.vertices(449 / 30)) == 0, len(hp.fx_vertices(449 / 30, cam0["pos"], right, up)))
