"""THE HERO PROP: the Marianne of the Monument a la Republique, draped by protesters in a
hi-vis yellow vest with a hand-painted slogan (press photo of the 2018-19 movement),
plus the crowd at its base, figures climbing the pedestal, torches and a tricolour.

    statue_verts(pos_xy, yaw, scale=1.0)           -> static vertex array (pedestal + figure + vest + decals)
    statue_height(scale)                           -> metres, pedestal + figure + branch
    flag_verts(pos_xy, yaw, t, seed)               -> pole + waving tricolour (material 56), rebuilt per frame
    StatueCrowd(pos_xy, yaw, scale, seed)
        .vertices(t, right, fwd)                   -> billboard quads: people (9), yellow vests (55), torches (10),
                                                      climbers on the pedestal, the flag
        .lights(t)                                 -> aggregated torch light

Proportions at scale 1 (metres): pedestal 7.0 (3 steps, shaft, cornice), figure 9.5 to the
tip of the cap, olive branch to ~10.6 above the pedestal -> 16.5 m to the cap, 17.6 m overall.
Local frame: figure faces +y, statue's right hand at +x (the viewer's left), feet at z = 0.
`yaw` is the world direction the figure faces (radians, x east, CCW).
"""
from __future__ import annotations

import math

import numpy as np

from src.architecture.city import STRIDE, MATERIALS, beam, box
from src.core.common import rng
from src.core.ground import ground_height as terrain_height   # the shared rendered ground (src/core/ground.py)
from src.press.geom import EMPTY, billboards, cat, cylinder, ellipsoid, frustum, oriented_box, quad, rot_x, rot_y, rot_z, transform
from src.press.materials import PRESS_MATERIALS as M

PEDESTAL_H = 7.0
FIGURE_H = 9.5
BRANCH_TOP = 10.6
# pedestal footprint helpers used for the climbers / crowd ring
STEP_HALF = (4.5, 3.7, 3.0)
STEP_Z = (0.45, 0.85, 1.25)
SHAFT_HALF = 2.2


# --------------------------------------------------------------------------- pedestal
def _pedestal(seed: float):
    P = M["pedestal"]
    parts = [
        box(0, 0, 0.00, 9.0, 9.0, 0.45, P, seed, p1=0.9),                 # sooty bottom step
        box(0, 0, 0.45, 7.4, 7.4, 0.40, P, seed, p1=0.7),
        box(0, 0, 0.85, 6.0, 6.0, 0.40, P, seed, p1=0.5),
        frustum(0, 0, 1.25, (5.2, 5.2), (4.6, 4.6), 0.50, P, seed, p1=0.35),   # base moulding
        box(0, 0, 1.75, 4.4, 4.4, 4.00, P, seed, p1=0.25),                 # the shaft (die)
        frustum(0, 0, 5.75, (4.6, 4.6), (5.6, 5.6), 0.55, P, seed, p1=0.0),    # flaring cornice
        box(0, 0, 6.30, 5.8, 5.8, 0.30, P, seed, p1=0.0),                  # abacus
        box(0, 0, 6.60, 4.0, 4.0, 0.40, P, seed, p1=0.0),                  # top block (statue base)
    ]
    # two seated allegorical figures at the front corners of the second step (as on the real monument)
    B = M["bronze"]
    for sx in (-1, 1):
        cx, cy = sx * 2.75, 2.75
        parts.append(box(cx, cy, 0.85, 1.4, 1.3, 0.9, P, seed, p1=0.3))                       # seat block
        parts.append(box(cx, cy - 0.15, 1.75, 0.9, 0.75, 1.1, B, seed, p1=0.3))               # torso
        parts.append(box(cx, cy + 0.35, 1.75, 0.95, 0.5, 0.45, B, seed, p1=0.3))              # knees
        parts.append(ellipsoid((cx, cy - 0.1, 3.15), (0.26, 0.25, 0.3), B, seed, n_lon=8, n_lat=4))
    # graffiti decals on the shaft faces (2.2 x 1.1 m, 3 cm proud of the stone); seed selects the tile
    G = M["graffiti"]
    for k, (nx, ny) in enumerate(((0, 1), (1, 0), (0, -1), (-1, 0))):
        row = k % 3
        tx, ty = -ny, nx
        half = SHAFT_HALF + 0.03
        zc = 2.9 + 0.35 * (k % 2)
        c = np.array([nx * half + tx * 0.3 * (k - 1.5), ny * half + ty * 0.3 * (k - 1.5), zc])
        w, h = 1.1, 0.55
        a = c + np.array([-tx * w, -ty * w, -h]); b = c + np.array([tx * w, ty * w, -h])
        cc = c + np.array([tx * w, ty * w, h]); d = c + np.array([-tx * w, -ty * w, h])
        parts.append(quad(a, b, cc, d, G, (row + 0.5) / 3.0, 0.0, 0.0, normal=(nx, ny, 0)))
    return cat(parts)


# --------------------------------------------------------------------------- figure
def _figure(seed: float):
    """Marianne facing +y, feet at z = 0 (on her own 0.4 m plinth). Bronze, vest shell over the torso."""
    B, Y, R = M["bronze"], M["hivis"], M["reflective"]
    parts = [box(0, 0, 0.0, 3.2, 3.2, 0.4, M["pedestal"], seed, p1=0.1)]           # small plinth
    # drapery: four stacked tapered folds, each slightly rotated, the lower rim overhanging the next
    folds = [(0.4, (2.6, 2.0), (2.2, 1.7), 1.5, -0.04), (1.9, (2.35, 1.8), (2.0, 1.5), 1.4, 0.05),
             (3.3, (2.15, 1.65), (1.8, 1.35), 1.3, -0.03), (4.6, (1.95, 1.5), (1.65, 1.2), 1.1, 0.04)]
    for z0, s0, s1, h, rot in folds:
        parts.append(frustum(0, 0, z0, s0, s1, h, B, seed, p1=0.6, rot=rot))
    # vertical drapery ribs on the front/left fold so the skirt does not read as a box
    for ang in (-1.25, -0.75, -0.2, 0.3, 0.8, 1.25, 2.1, 2.6, 3.6):
        rx, ry = 1.28 * math.cos(ang + math.pi / 2), 0.98 * math.sin(ang + math.pi / 2)
        parts.append(frustum(rx, ry, 0.45, (0.26, 0.22), (0.16, 0.14), 4.5, B, seed + 0.1, p1=0.8, rot=ang))
    parts.append(box(0.55, 0.95, 0.4, 0.7, 0.55, 0.25, B, seed, p1=0.4))         # stepping foot
    # torso under the vest, shoulders
    parts.append(frustum(0, 0, 5.7, (1.6, 1.1), (1.9, 1.15), 1.9, B, seed, p1=0.3))
    for sx in (-1, 1):
        parts.append(ellipsoid((sx * 0.82, 0.0, 7.45), (0.34, 0.42, 0.3), B, seed, n_lon=8, n_lat=4))
    # ---- THE YELLOW VEST: loose shell, textured front panel (p0 = 1 -> t_vest), bands, shoulder straps
    parts.append(frustum(0, 0, 5.55, (2.3, 1.5), (2.15, 1.40), 2.0, Y, seed, cap_top=False,
                         face_p0=(1.0, 0.0, 0.0, 0.0)))
    for z in (5.95, 6.55):                                                        # retro-reflective bands (sides/back)
        parts.append(frustum(0, 0, z, (2.27, 1.48), (2.25, 1.47), 0.14, R, seed, cap_top=False, face_p0=(-1.0, 0.0, 0.0, 0.0)))
    for sx in (-1, 1):                                                            # shoulder straps
        parts.append(frustum(sx * 0.62, 0.0, 7.4, (0.62, 1.5), (0.58, 1.46), 0.28, Y, seed, cap_top=True))
        parts.append(box(sx * 0.62, 0.0, 7.68, 0.64, 1.52, 0.05, R, seed))
    # neck, head, Phrygian cap folding forward over the brow
    parts.append(cylinder(0, 0, 7.6, 0.3, 0.28, 0.35, B, seed, n=8))
    parts.append(ellipsoid((0.0, 0.05, 8.35), (0.45, 0.42, 0.52), B, seed, p1=0.2))
    parts.append(ellipsoid((0.0, -0.08, 8.9), (0.5, 0.48, 0.36), B, seed, p1=0.5))                 # cap crown
    parts.append(ellipsoid((0.0, 0.25, 9.12), (0.4, 0.36, 0.28), B, seed, p1=0.5, R=rot_x(-0.5)))   # cap folding forward
    parts.append(ellipsoid((0.0, 0.62, 9.0), (0.24, 0.3, 0.2), B, seed, p1=0.5, R=rot_x(-0.9)))     # drooping tip
    # right arm raised (statue's right = +x), hand holding the olive branch high
    sh_r = np.array([0.85, 0.05, 7.4]); el_r = np.array([1.2, 0.3, 8.35]); hd_r = np.array([1.15, 0.35, 9.3])
    parts.append(beam(sh_r, el_r, 0.36, B, seed, p1=0.3)); parts.append(beam(el_r, hd_r, 0.32, B, seed, p1=0.3))
    parts.append(ellipsoid(hd_r, (0.2, 0.18, 0.22), B, seed, n_lat=4, n_lon=6))
    # olive branch: thin stem + leaf pairs
    tip = np.array([1.25, 0.45, BRANCH_TOP])
    parts.append(beam(hd_r + (0, 0, -0.1), tip, 0.08, B, seed, p1=0.0))
    for i in range(6):
        u = 0.2 + 0.13 * i
        p = hd_r + (tip - hd_r) * u
        for side in (-1, 1):
            leaf = oriented_box(p + np.array([side * 0.16, 0.05 * side, 0.03]), (0.3, 0.07, 0.11),
                                rot_z(0.4 * side) @ rot_y(-0.5 * side), B, seed, p1=0.0)
            parts.append(leaf)
    # left arm down (-x), hand holding the tablet against the hip
    sh_l = np.array([-0.85, 0.05, 7.35]); el_l = np.array([-1.1, 0.15, 6.5]); hd_l = np.array([-0.95, 0.55, 5.9])
    parts.append(beam(sh_l, el_l, 0.36, B, seed, p1=0.3)); parts.append(beam(el_l, hd_l, 0.32, B, seed, p1=0.3))
    parts.append(ellipsoid(hd_l, (0.2, 0.18, 0.22), B, seed, n_lat=4, n_lon=6))
    parts.append(oriented_box((-1.05, 0.75, 5.55), (0.85, 0.16, 1.05), rot_y(0.12) @ rot_x(-0.1), B, seed, p1=0.1))  # tablet
    return cat(parts)


def statue_verts(pos_xy, yaw: float, scale: float = 1.0, seed: float = 0.37, ground_z: float | None = None) -> np.ndarray:
    """Pedestal + figure at `pos_xy`, figure facing world direction `yaw` (radians), overall `scale`."""
    gz = float(terrain_height(pos_xy[0], pos_xy[1])) if ground_z is None else float(ground_z)
    ped = _pedestal(seed)
    fig = transform(_figure(seed), T=(0, 0, PEDESTAL_H))
    v = transform(cat([ped, fig]), R=rot_z(yaw - math.pi / 2), T=(pos_xy[0], pos_xy[1], gz), scale=scale)
    return v


def statue_height(scale: float = 1.0) -> float:
    return (PEDESTAL_H + BRANCH_TOP) * scale


# --------------------------------------------------------------------------- tricolour
def flag_verts(pos_xy, yaw: float, t: float = 0.0, seed: float = 0.5, pole_h: float = 9.0, size=(3.0, 2.0),
               ground_z=None, nseg: int = 8) -> np.ndarray:
    """Pole + two-sided tricolour (material 56) waving along `yaw` (the pole->fly direction;
    set it roughly perpendicular to the view so the flag is seen broadside). p0 = wave phase."""
    gz = float(terrain_height(pos_xy[0], pos_xy[1])) if ground_z is None else float(ground_z)
    x, y = pos_xy
    w, h = size
    parts = [beam((x, y, gz), (x, y, gz + pole_h), 0.14, MATERIALS["antenna"], seed)]
    dx, dy = math.cos(yaw), math.sin(yaw)
    nx, ny = -dy, dx
    top = np.array([x, y, gz + pole_h - 0.15])
    ph = seed * 6.283
    us = np.linspace(0, 1, nseg + 1)
    for i in range(nseg):
        u0, u1 = us[i], us[i + 1]
        def P(u, v):
            wave = 0.18 * w * u * math.sin(6.0 * u - 2.6 * t + ph) * (0.8 + 0.2 * v)
            sag = -0.08 * w * u * u
            return top + np.array([dx * w * u + nx * wave, dy * w * u + ny * wave, -h * (1 - v) + sag])
        a, b, c, d = P(u0, 0), P(u1, 0), P(u1, 1), P(u0, 1)
        parts.append(quad(a, b, c, d, M["tricolour"], seed, p0=ph + u0 * 6.0, p1=0.0,
                          uvs=((u0, 0), (u1, 0), (u1, 1), (u0, 1)), double_sided=True))
    return cat(parts)


# --------------------------------------------------------------------------- crowd at the base
class StatueCrowd:
    """15-25 standing figures ringing the pedestal (about half in yellow vests, material 55), a few torches,
    3-4 figures climbing the pedestal, and the tricolour on a pole beside the monument."""

    def __init__(self, pos_xy, yaw: float = 0.0, scale: float = 1.0, seed: int = 1830, n: int | None = None,
                 ground_z=None, flag: bool = True):
        r = rng(seed, 61)
        self.pos = np.asarray(pos_xy, np.float64)
        self.yaw, self.s = yaw, scale
        self.gz = float(terrain_height(*self.pos)) if ground_z is None else float(ground_z)
        n = int(r.integers(16, 24)) if n is None else n
        R = rot_z(yaw - math.pi / 2)
        X, Y, Z, kind, torch = [], [], [], [], []
        # ring on the ground around the bottom step, denser on the front side
        for i in range(n):
            ang = r.normal(math.pi / 2, 1.3) if r.random() < 0.7 else r.uniform(0, 2 * math.pi)
            rad = (STEP_HALF[0] + r.uniform(0.6, 4.5)) * scale
            lx, ly = math.cos(ang) * rad, math.sin(ang) * rad
            wx, wy, _ = R @ np.array([lx, ly, 0.0])
            X.append(self.pos[0] + wx); Y.append(self.pos[1] + wy); Z.append(None)
            kind.append(M["person_vest"] if r.random() < 0.55 else MATERIALS["person"])
            torch.append(r.random() < 0.2)
        # climbers: on the steps, hanging on the shaft, one on the cornice at the figure's feet
        climbers = [((-STEP_HALF[2] + 0.5, STEP_HALF[2] - 0.2), STEP_Z[2], True),
                    ((STEP_HALF[1] - 0.4, STEP_HALF[1] - 0.3), STEP_Z[1], False),
                    ((SHAFT_HALF + 0.25, 0.6), 3.6, True),
                    ((-1.6, SHAFT_HALF + 0.9), PEDESTAL_H, True)]
        for (lx, ly), lz, vest in climbers:
            wx, wy, _ = R @ np.array([lx * scale, ly * scale, 0.0])
            X.append(self.pos[0] + wx); Y.append(self.pos[1] + wy); Z.append(self.gz + lz * scale)
            kind.append(M["person_vest"] if vest else MATERIALS["person"]); torch.append(False)
        self.x = np.array(X); self.y = np.array(Y)
        gz = terrain_height(self.x, self.y) if ground_z is None else np.full(len(X), float(ground_z))
        self.z = np.array([gz[i] if z is None else z for i, z in enumerate(Z)])
        self.kind = np.array(kind, np.float32)
        self.torch = np.array(torch)
        self.torch[:3] = True
        self.phase = r.uniform(0, 6.283, len(X))
        self.seed = r.random(len(X))
        # flag pole: beside the monument, viewer's right of the pedestal
        self.flag = flag
        wx, wy, _ = R @ np.array([-7.0 * scale, 2.0 * scale, 0.0])
        self.flag_xy = (self.pos[0] + wx, self.pos[1] + wy)
        self.flag_seed = float(r.random())

    def vertices(self, t: float, cam_right, cam_fwd=None) -> np.ndarray:
        rx, ry = float(cam_right[0]), float(cam_right[1])
        sway = np.sin(t * 0.7 + self.phase) * 0.06
        C = np.stack([self.x + rx * sway, self.y + ry * sway, self.z], axis=1)
        out = [billboards(C, 0.6, 1.8, cam_right, self.kind, self.seed, np.zeros(len(C)), np.zeros(len(C)))]
        ti = np.where(self.torch)[0]
        if len(ti):
            flick = 0.08 * np.sin(t * 6.0 + self.phase[ti] * 3.0)
            Ct = np.stack([self.x[ti] + rx * 0.25, self.y[ti] + ry * 0.25, self.z[ti] + 1.75 + flick], axis=1)
            # same uv trick as src/crowds/agents.py: torch quads carry the person uv range (0..0.6, 0..1.8)
            out.append(billboards(Ct, 0.35, 0.55, cam_right, [MATERIALS["torch"]] * len(ti), self.seed[ti],
                                  np.zeros(len(ti)), np.zeros(len(ti)), uv_metric=False))
            tq = out[-1]; tq[:, 6] *= 0.6; tq[:, 7] *= 1.8
        if self.flag:
            fy = math.atan2(ry, rx)        # fly along the camera's right vector: broadside to the view
            out.append(flag_verts(self.flag_xy, fy, t, self.flag_seed, pole_h=9.0 * max(1.0, self.s * 0.8),
                                  size=(3.0 * max(1.0, self.s * 0.8), 2.0 * max(1.0, self.s * 0.8))))
        return cat(out)

    def lights(self, t: float):
        """One aggregated warm torch light for the cluster (lighting-pass format)."""
        ti = np.where(self.torch)[0]
        if len(ti) == 0:
            return np.zeros((0, 4), np.float32), np.zeros((0, 4), np.float32)
        I = min(len(ti), 8) * 0.08 * (0.9 + 0.1 * math.sin(t * 5.1))
        pos = np.array([(self.x[ti].mean(), self.y[ti].mean(), self.z[ti].mean() + 2.0, 8.0)], np.float32)
        col = np.array([(1.0 * I, 0.5 * I, 0.18 * I, 0.0)], np.float32)
        return pos, col
