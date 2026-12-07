"""Sound system, van, scaffold truss, laser heads, green laser fans, strobes, lights.

Materials (G-buffer, see shader_snippets.glsl):
    82 stage prop   p1 variant: 0 speaker cabinet (tiny green LED), 1 van, 2 generator, 3 truss steel,
                    4 laser head (green aperture), 5 DJ table      p0 = box height (m) for the LED placement
    83 laser beam   long thin box, uv.x = metres along the beam, p0 = length (m), p1 = intensity
    84 laser dot    camera-facing quad at the ground hit, uv 0..1, p1 = intensity
    85 strobe lamp  box on the truss, white when rave_strobe(t) > 0
FX billboard kinds (billboard.frag, additive):
    40 beam glow ribbon   uv.x along (0..1), uv.y across, p0 intensity, p1 length
    41 hit bloom          soft disc, p0 intensity
    42 strobe flash glow  soft disc, p0 level

Everything periodic over the 15 s loop: sweeps use k/15 Hz, beat-locked events use the 128 BPM grid
(32 beats per loop). Strobes fire for 2 frames on beats 4, 8, 16.5, 20, 24
(t = 1.875, 3.75, 7.73, 9.375, 11.25 s).
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, box
from src.core.common import rng
from .crowd import BEAT_HZ, FILM_S, TWO_PI, beat_phase
from .placement import ground_height

MAT_STAGE, MAT_BEAM, MAT_DOT, MAT_STROBE = 82, 83, 84, 85
FX_BEAM_GLOW, FX_DOT_BLOOM, FX_STROBE = 40, 41, 42
LASER_RGB = np.array([0.10, 1.00, 0.25], np.float32)
STROBE_BEATS = (4, 8, 16.5, 20, 24)   # 128 BPM grid: five pops / loop, still a harmonic of 1/15 Hz
STROBE_FRAMES = 2
FPS = 30.0
LIGHT_KIND = 3.0          # lighting.frag: w > 0.5 -> not a fire (no water streaks)


def strobe_level(t):
    """1.0 during the 2-frame white flashes (beats 4, 8, 16.5, 20, 24), else 0.0. Loop-periodic."""
    fr = math.floor((t % FILM_S) * FPS + 0.5)                 # nearest frame index
    for b in STROBE_BEATS:
        fb = math.floor(b / BEAT_HZ * FPS + 1e-4)              # first frame of the flash
        if fb <= fr < fb + STROBE_FRAMES:                      # 56-57, 112-113, 232-233, 281-282, 337-338
            return 1.0
    return 0.0


def _hash(i):
    """Deterministic 0..1 per integer (matches hash11-style use in the shader only loosely; Python side only)."""
    x = math.sin(float(i) * 12.9898 + 78.233) * 43758.5453
    return x - math.floor(x)


def _beam_boxes(A, B, width, mat, p0, p1):
    """N square-section beams a->b (4 side faces, 24 verts each). uv.x = metres along, uv.y = face id."""
    A = np.asarray(A, np.float64); B = np.asarray(B, np.float64)
    n = len(A)
    if n == 0:
        return np.zeros((0, STRIDE), np.float32)
    d = B - A
    L = np.linalg.norm(d, axis=1)
    d = d / np.maximum(L, 1e-9)[:, None]
    helper = np.where((np.abs(d[:, 2]) < 0.9)[:, None], np.array([[0, 0, 1.0]]), np.array([[1.0, 0, 0]]))
    u = np.cross(d, helper); u /= np.linalg.norm(u, axis=1)[:, None]
    v = np.cross(d, u)
    h = width / 2
    c = [A + u * h + v * h, A - u * h + v * h, A - u * h - v * h, A + u * h - v * h]
    V = np.zeros((n, 4, 6, STRIDE), np.float32)
    for i in range(4):
        c0, c1 = c[i], c[(i + 1) % 4]
        nrm = np.cross(c1 - c0, d); nrm /= np.linalg.norm(nrm, axis=1)[:, None] + 1e-9
        q = [c0, c1, c1 + d * L[:, None], c0, c1 + d * L[:, None], c0 + d * L[:, None]]
        along = [0.0, 0.0, 1.0, 0.0, 1.0, 1.0]
        for k in range(6):
            V[:, i, k, 0:3] = q[k]
            V[:, i, k, 3:6] = nrm
            V[:, i, k, 6] = along[k] * L
            V[:, i, k, 7] = i
    V[..., 8] = mat
    V[..., 9] = ((np.arange(n) % 97) / 97.0)[:, None, None]
    V[..., 10] = np.asarray(p0, np.float32)[:, None, None] if np.ndim(p0) else p0
    V[..., 11] = np.asarray(p1, np.float32)[:, None, None] if np.ndim(p1) else p1
    return V.reshape(-1, STRIDE)


def _facing_quads(P, size, right, mat, seed, p0, p1, up_vec=None):
    """Camera-facing square quads centred on P (n,3), uv 0..1."""
    n = len(P)
    if n == 0:
        return np.zeros((0, STRIDE), np.float32)
    up = np.array([0.0, 0.0, 1.0]) if up_vec is None else up_vec
    V = np.zeros((n, 6, STRIDE), np.float32)
    corners = [(-0.5, -0.5, 0.0, 0.0), (0.5, -0.5, 1.0, 0.0), (0.5, 0.5, 1.0, 1.0), (-0.5, -0.5, 0.0, 0.0), (0.5, 0.5, 1.0, 1.0), (-0.5, 0.5, 0.0, 1.0)]
    size = np.broadcast_to(np.asarray(size, np.float64), (n,))
    for k, (ex, ey, u, v) in enumerate(corners):
        V[:, k, 0:3] = P + right[None] * (ex * size)[:, None] + up[None] * (ey * size)[:, None]
        V[:, k, 6] = u; V[:, k, 7] = v
    V[:, :, 5] = 1.0
    V[:, :, 8] = mat
    V[:, :, 9] = np.broadcast_to(np.asarray(seed, np.float32), (n,))[:, None]
    V[:, :, 10] = np.broadcast_to(np.asarray(p0, np.float32), (n,))[:, None]
    V[:, :, 11] = np.broadcast_to(np.asarray(p1, np.float32), (n,))[:, None]
    return V.reshape(-1, STRIDE)


class RaveStage:
    """Static stage geometry + per-frame lasers / lights / spots."""

    # head layout on the truss (local x across, y towards the camera, z above ground)
    HEADS = [
        # (local pos, fan 'h' horizontal (spread in azimuth) or 'v' vertical (spread in elevation), base az offset deg, length m)
        ((-3.6, 1.7, 6.35), "v", 30.0, 170.0),
        ((3.6, 1.7, 6.35), "h", -30.0, 130.0),
        ((-3.6, -1.7, 6.35), "h", 150.0, 110.0),
        ((3.6, -1.7, 6.35), "v", -150.0, 150.0),
    ]
    STROBES = [(0.0, 2.0, 6.5), (0.0, -2.0, 6.5)]

    def __init__(self, cfg, centre, yaw, seed=None, beam_width_m=None, cam_dist_m=580.0, beams_per_head=8,
                 n_heads=4, spot_mode=1, n_ring_lights=8):
        seed = cfg["seed"] if seed is None else seed
        rc = cfg.get("rave", {})                                   # optional config block, all keys default
        n_heads = int(rc.get("heads", n_heads)); beams_per_head = int(rc.get("beams_per_head", beams_per_head))
        spot_mode = int(rc.get("spot_mode", spot_mode))
        self.r = rng(seed, 83, 2)
        self.cfg = cfg
        self.c = np.array([centre[0], centre[1]], np.float64)
        self.yaw = float(yaw)
        self.gz = float(ground_height(centre[0], centre[1]))      # rendered ground (park cap)
        self.ex = np.array([math.cos(yaw), math.sin(yaw)])          # stage forward (towards the camera)
        self.ey = np.array([-math.sin(yaw), math.cos(yaw)])         # stage left
        self.n_heads = int(n_heads); self.nb = int(beams_per_head); self.spot_mode = int(spot_mode)
        self.n_ring = int(n_ring_lights)
        # one supersampled pixel at the rave distance; ~0.85 of it rasterises as a continuous 1-art-px line
        o = cfg["output"]
        px_m = cam_dist_m * 2.0 * math.tan(math.radians(cfg["camera"]["vfov_deg"]) / 2) / (o["height"] / o["pixel_scale"] * o["supersample"])
        self.px_m = px_m
        self.beam_w = float(beam_width_m) if beam_width_m is not None else max(0.08, 0.85 * px_m)
        self.len_scale = float(rc.get("beam_length_scale", 1.0))      # 1.0 = the 110-170 m fans of the design
        self.strobe_r = float(rc.get("strobe_radius_m", 18.0))        # white flash reach (lights the trees / facades)
        self.strobe_I = float(rc.get("strobe_intensity", 1.6))
        self.heads = [(self.world(p), kind, math.radians(az), L * self.len_scale) for (p, kind, az, L) in self.HEADS[: self.n_heads]]
        self.strobes = [self.world(p) for p in self.STROBES]
        self.head_phase = self.r.uniform(0, TWO_PI, (4, 3))
        self.head_k = self.r.choice([1, 2], (4, 2))
        self._beam_cache = None
        self.static = self._build_static()
        # tower link: a hidden emitter high on a landmark (rave.tower_link.emitter_xy [x, y] + platform m above
        # the terrain there; e.g. the Eiffel antenna tip in the Paris film) fires one crisp green beam down to
        # the rave; the rave's first head answers up to the emitter. Beat-pulsed, two windows per loop. Off
        # unless enabled and both emitter_xy and platform are given.
        tl = rc.get("tower_link", {})
        self.link_on = bool(tl.get("enabled", False)) and "emitter_xy" in tl and "platform" in tl
        self.link_windows = [(float(a), float(b)) for a, b in tl.get("windows_s", [[2.34375, 4.6875], [9.375, 12.1875]])]
        self.link_w = float(tl.get("width_m", 0.12))
        self.link_I = float(tl.get("intensity", 1.0))
        plat = float(tl.get("platform", 0.0))
        ex, ey = (float(v) for v in tl.get("emitter_xy", [0.0, 0.0]))
        from src.core.common import terrain_height
        tz = float(terrain_height(ex, ey)) + plat
        self.link_emitter = np.array([ex, ey, tz])
        self.link_target = self.world((0.0, 0.0, 6.9))                               # top of the truss, stage centre
        self.link_head = self.heads[0][0] if self.heads else self.link_target

    # ------------------------------------------------------------------ frames
    def world(self, p):
        x, y, z = p
        w = self.c + self.ex * y + self.ey * x
        return np.array([w[0], w[1], self.gz + z])

    def _box(self, lx, ly, z0, sx, sy, sz, p1, seed=0.3, rot=0.0):
        w = self.c + self.ex * ly + self.ey * lx
        return box(w[0], w[1], self.gz + z0, sx, sy, sz, MAT_STAGE, seed, p0=sz, p1=float(p1), rot=self.yaw + rot)

    def _build_static(self):
        parts = []
        r = self.r
        # the van (back of the stage) and the generator beside it
        parts.append(self._box(0.0, -7.2, 0.25, 2.2, 5.4, 2.4, 1, seed=0.61, rot=0.0))
        parts.append(self._box(3.4, -6.4, 0.0, 0.9, 1.6, 1.0, 2, seed=0.2))
        # speaker stacks: two towers of 3 cabinets on a wider sub, flanking the DJ table
        for sx in (-3.3, 3.3):
            parts.append(self._box(sx, 0.4, 0.0, 1.4, 1.1, 0.75, 0, seed=r.random()))
            for k in range(3):
                parts.append(self._box(sx, 0.4, 0.75 + k * 0.95, 1.2, 0.85, 0.95, 0, seed=r.random()))
        # a second, lower pair further out
        for sx in (-6.0, 6.0):
            parts.append(self._box(sx, -1.0, 0.0, 1.3, 1.0, 0.8, 0, seed=r.random()))
            parts.append(self._box(sx, -1.0, 0.8, 1.1, 0.8, 0.9, 0, seed=r.random()))
        parts.append(self._box(0.0, -2.4, 0.0, 2.6, 0.8, 0.95, 5, seed=0.4))            # DJ table
        # scaffold truss: 4 posts, top rectangle, two diagonals per long side
        posts = [(-4.4, 2.3), (4.4, 2.3), (-4.4, -2.3), (4.4, -2.3)]
        H = 6.2
        for lx, ly in posts:
            a = self.world((lx, ly, 0.0)); b = self.world((lx, ly, H))
            parts.append(_beam_boxes(a[None], b[None], 0.34, MAT_STAGE, H, 3.0))
        top = [self.world((lx, ly, H)) for lx, ly in posts]
        for i, j in ((0, 1), (2, 3), (0, 2), (1, 3)):
            parts.append(_beam_boxes(top[i][None], top[j][None], 0.30, MAT_STAGE, H, 3.0))
        for (lx0, lx1), ly in (((-4.4, 4.4), 2.3), ((4.4, -4.4), -2.3)):
            a = self.world((lx0, ly, 0.3)); b = self.world((lx1, ly, H - 0.3))
            parts.append(_beam_boxes(a[None], b[None], 0.12, MAT_STAGE, H, 3.0))
        # laser heads and strobe lamps hang under the top rails
        for (p, kind, az, L) in self.HEADS[: self.n_heads]:
            parts.append(self._box(p[0], p[1], p[2] - 0.45, 0.5, 0.45, 0.32, 4, seed=0.5))
        for (lx, ly, lz) in self.STROBES:
            w = self.c + self.ex * ly + self.ey * lx
            parts.append(box(w[0], w[1], self.gz + lz - 0.35, 0.55, 0.3, 0.28, MAT_STROBE, 0.5, p0=0.28, rot=self.yaw))
        return np.concatenate(parts).astype(np.float32)

    # ------------------------------------------------------------------ lasers
    def _fan(self, i, t):
        """Directions (nb,3) and intensity of head i at time t. All terms are 15 s periodic."""
        pos, kind, az0, L = self.heads[i]
        w = TWO_PI * t / FILM_S
        ph = self.head_phase[i]; k = self.head_k[i]
        b = t * BEAT_HZ
        drop = (16.0 <= (b % 32) < 24.0)
        # slow sine sweep of the fan centre
        az = self.yaw + az0 + math.radians(42.0) * math.sin(w * k[0] + ph[0])
        el = math.radians(13.0) + math.radians(9.0) * math.sin(w * k[1] + ph[1])
        spread = math.radians(17.0) + math.radians(11.0) * math.sin(w * 2.0 + ph[2])
        inten = 1.06
        if drop:
            # fast scan: the whole fan jumps every half beat (hash of the half-beat index -> periodic)
            hb = int(math.floor(b * 2.0)) % 64
            az += math.radians(28.0) * (_hash(hb + i * 17) - 0.5) * 2.0
            el += math.radians(10.0) * (_hash(hb + 101 + i * 7) - 0.5) * 2.0
            spread = math.radians(26.0)
            inten = 1.32
        s = np.linspace(-1.0, 1.0, self.nb)
        if kind == "h":
            azs = az + spread * s; els = np.full(self.nb, el)
        else:
            # vertical fans sit lower: their bottom beams rake the crowd and end on the ground
            azs = np.full(self.nb, az); els = (el - math.radians(6.0)) + spread * 1.1 * s
        d = np.stack([np.cos(azs) * np.cos(els), np.sin(azs) * np.cos(els), np.sin(els)], axis=1)
        return d, inten, L

    def beams(self, t):
        """(A (n,3) heads, B (n,3) ends, hit (n,) bool, inten (n,), head id (n,)). Cached per t."""
        if self._beam_cache is not None and self._beam_cache[0] == t:
            return self._beam_cache[1]
        A, B, hit, I, hid = [], [], [], [], []
        for i in range(self.n_heads):
            pos, kind, az0, L = self.heads[i]
            d, inten, Lmax = self._fan(i, t)
            for j in range(self.nb):
                dj = d[j]
                Lj = Lmax; h = False
                if dj[2] < -1e-3:
                    # ground hit (two terrain iterations)
                    Lg = (pos[2] - self.gz) / -dj[2]
                    for _ in range(2):
                        q = pos + dj * Lg
                        gz = float(ground_height(q[0], q[1]))
                        Lg = max((pos[2] - gz) / -dj[2], 1.0)
                    if Lg < Lmax:
                        Lj = Lg; h = True
                A.append(pos); B.append(pos + dj * Lj); hit.append(h); I.append(inten); hid.append(i)
        out = (np.array(A), np.array(B), np.array(hit, bool), np.array(I, np.float32), np.array(hid))
        self._beam_cache = (t, out)
        return out

    # ------------------------------------------------------------------ tower link
    def link_level(self, t):
        """Intensity of the tower link at t: 0 outside the windows, else a 128 BPM pulse (duty ~0.5, slight decay)."""
        if not self.link_on:
            return 0.0
        tt = t % FILM_S
        if not any(a - 1e-6 <= tt < b - 1e-6 for a, b in self.link_windows):
            return 0.0
        ph = beat_phase(t)
        if ph >= 0.5:
            return 0.0
        return self.link_I * (1.0 - 0.35 * ph / 0.5)

    def link_beams(self, t):
        """(A (2,3), B (2,3), I (2,)) of the tower -> rave and rave -> tower beams, or empty arrays when off."""
        lv = self.link_level(t)
        if lv <= 0.0:
            return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0,), np.float32)
        A = np.array([self.link_emitter, self.link_head]); B = np.array([self.link_target, self.link_emitter])
        return A, B, np.array([lv, lv * 0.85], np.float32)

    def dynamic_vertices(self, t, cam_right):
        A, B, hit, I, hid = self.beams(t)
        L = np.linalg.norm(B - A, axis=1)
        out = [_beam_boxes(A, B, self.beam_w, MAT_BEAM, L, I)]
        if hit.any():
            P = B[hit].copy(); P[:, 2] += 0.35
            out.append(_facing_quads(P, max(0.8, 2.4 * self.px_m), cam_right, MAT_DOT, 0.5, 0.0, I[hit]))
        LA, LB, LI = self.link_beams(t)
        if len(LA):
            out.append(_beam_boxes(LA, LB, self.link_w, MAT_BEAM, np.linalg.norm(LB - LA, axis=1), LI))
            P = np.array([self.link_target + [0.0, 0.0, 0.3], self.link_emitter])        # hit dots at both ends
            out.append(_facing_quads(P, max(0.8, 2.4 * self.px_m), cam_right, MAT_DOT, 0.5, 0.0, LI))
        return np.concatenate(out).astype(np.float32)

    def fx_vertices(self, t, cam_pos, cam_right):
        """Additive glow billboards for the FX pass (kinds 40-42)."""
        A, B, hit, I, hid = self.beams(t)
        LA, LB, LI = self.link_beams(t)
        if len(LA):
            A = np.concatenate([A, LA]); B = np.concatenate([B, LB]); I = np.concatenate([I, LI])
            hit = np.concatenate([hit, np.zeros(len(LA), bool)])
        n = len(A)
        d = B - A; L = np.linalg.norm(d, axis=1); d /= np.maximum(L, 1e-9)[:, None]
        mid = 0.5 * (A + B)
        side = np.cross(d, mid - np.asarray(cam_pos)[None]); side /= np.linalg.norm(side, axis=1)[:, None] + 1e-9
        w = 3.0 * self.px_m
        V = np.zeros((n, 6, STRIDE), np.float32)
        corners = [(0.0, -0.5), (1.0, -0.5), (1.0, 0.5), (0.0, -0.5), (1.0, 0.5), (0.0, 0.5)]
        for k, (ua, va) in enumerate(corners):
            V[:, k, 0:3] = A + d * (ua * L)[:, None] + side * (va * w)
            V[:, k, 6] = ua; V[:, k, 7] = va + 0.5
        V[..., 5] = 1.0; V[..., 8] = FX_BEAM_GLOW; V[..., 9] = 0.5
        V[..., 10] = I[:, None]; V[..., 11] = L[:, None]
        out = [V.reshape(-1, STRIDE)]
        if hit.any():
            P = B[hit].copy(); P[:, 2] += 0.6
            out.append(_facing_quads(P, 3.0, cam_right, FX_DOT_BLOOM, 0.5, I[hit], 0.0))
        if len(LA):
            P = np.array([self.link_target + [0.0, 0.0, 0.6], self.link_emitter])
            out.append(_facing_quads(P, 3.0, cam_right, FX_DOT_BLOOM, 0.5, LI, 0.0))
        s = strobe_level(t)
        if s > 0:
            P = np.array(self.strobes)
            out.append(_facing_quads(P, 3.2, cam_right, FX_STROBE, 0.5, s, 0.0))
        return np.concatenate(out).astype(np.float32)

    def beam_segments(self, t, n_max=16):
        """(A (16,4), B (16,4)) padded for the volumetric snippet (w = intensity). Longest beams first."""
        A, B, hit, I, hid = self.beams(t)
        LA, LB, LI = self.link_beams(t)
        if len(LA):                                                       # the link's in-scatter rides the same slots
            A = np.concatenate([A, LA]); B = np.concatenate([B, LB]); I = np.concatenate([I, LI])
        L = np.linalg.norm(B - A, axis=1)
        order = np.argsort(-np.round(L, 3), kind="stable")[:n_max]       # stable: equal lengths keep head order
        a = np.zeros((n_max, 4), np.float32); b = np.zeros((n_max, 4), np.float32)
        a[:len(order), :3] = A[order]; a[:len(order), 3] = I[order]
        b[:len(order), :3] = B[order]; b[:len(order), 3] = L[order]
        return a, b, len(order)

    # ------------------------------------------------------------------ lights
    def lights(self, t):
        """(pos[N,4] xyz+radius, col[N,4] rgb*intensity + kind) in render_frame's light format."""
        pos, col = [], []
        pump = 0.5 + 0.5 * math.cos(TWO_PI * beat_phase(t))          # bright on the beat
        for i in range(self.n_ring):
            a = TWO_PI * (i + 0.5) / self.n_ring
            p = self.c + np.array([math.cos(a), math.sin(a)]) * 11.0
            z = float(ground_height(p[0], p[1])) + 3.5
            # alternate heads pulse on alternate beats so the pool shimmers rather than breathes
            ph = pump if (i % 2 == 0) else (1.0 - pump)
            pos.append((p[0], p[1], z, 8.0)); col.append((*(LASER_RGB * (0.86 + 0.74 * ph)), LIGHT_KIND))
        pos.append((self.c[0], self.c[1], self.gz + 7.0, 11.0)); col.append((*(LASER_RGB * 0.88), LIGHT_KIND))
        # a low green fill, not a wash: figures have to stay darker than the beams
        dome = 0.88 + 0.12 * math.cos(TWO_PI * beat_phase(t))
        pos.append((self.c[0], self.c[1], self.gz + 18.0, 18.0)); col.append((*(LASER_RGB * 0.38 * dome), LIGHT_KIND))
        A, B, hit, I, hid = self.beams(t)
        for k in np.where(hit)[0][:4]:
            p = B[k]
            pos.append((p[0], p[1], p[2] + 0.8, 3.0)); col.append((*(LASER_RGB * 2.0 * I[k]), LIGHT_KIND))
        lv = self.link_level(t)
        if lv > 0.0:                                                   # the two link hit dots light their surroundings
            p = self.link_target; pos.append((p[0], p[1], p[2] + 0.8, 4.0)); col.append((*(LASER_RGB * 2.0 * lv), LIGHT_KIND))
            p = self.link_emitter; pos.append((p[0], p[1], p[2] + 0.5, 6.0)); col.append((*(LASER_RGB * 1.5 * lv), LIGHT_KIND))
        s = strobe_level(t)
        if s > 0:
            for p in self.strobes:
                pos.append((p[0], p[1], p[2], self.strobe_r)); col.append((self.strobe_I * s, self.strobe_I * s, self.strobe_I * 1.08 * s, LIGHT_KIND))
        return np.array(pos, np.float32).reshape(-1, 4), np.array(col, np.float32).reshape(-1, 4)

    def spotlights(self, t, mode=None):
        """DroneSystem format: (pos[N,4] xyz+range, dir[N,4] xyz+cos(half), col[N,4]).
        mode 0 none, 1 one green cone on the main vertical fan (default), 2 both vertical fans."""
        mode = self.spot_mode if mode is None else mode
        pos, dirs, cols = [], [], []
        for i in ([] if mode == 0 else ([0] if mode == 1 else [0, 3])):
            if i >= self.n_heads:
                continue
            p, kind, az0, L = self.heads[i]
            d, inten, Lmax = self._fan(i, t)
            m = d.mean(axis=0); m /= np.linalg.norm(m)
            half = math.acos(float(np.clip(np.dot(d[0], m), -1, 1))) + math.radians(3.0)
            pos.append((*p, 260.0)); dirs.append((*m, math.cos(half))); cols.append((*(LASER_RGB * 1.6 * inten), 0.0))
        return (np.array(pos, np.float32).reshape(-1, 4), np.array(dirs, np.float32).reshape(-1, 4),
                np.array(cols, np.float32).reshape(-1, 4))

    def describe(self, t=0.0):
        A, B, hit, I, hid = self.beams(t)
        L = np.linalg.norm(B - A, axis=1)
        lp, lc = self.lights(t)
        sp = self.spotlights(t)
        print(f"[rave] stage static verts {len(self.static)}, {self.n_heads} heads x {self.nb} beams = {len(A)} beams "
              f"({int(hit.sum())} hit the ground), beam length {L.min():.0f}..{L.max():.0f} m, beam box width {self.beam_w:.2f} m "
              f"({self.beam_w/self.px_m:.2f} ss px at {self.px_m:.3f} m/px)")
        print(f"[rave] lights {len(lp)} (ring {self.n_ring} + centre + hits<=4 + strobes), spots {len(sp[0])} (mode {self.spot_mode}), strobe now {strobe_level(t):.0f}")
