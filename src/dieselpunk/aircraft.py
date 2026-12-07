"""Procedural 1930s / retro-futurist aircraft and a surveillance airship.

Every generator returns an (N,12) float32 vertex array in the project layout
(pos3 nrm3 uv2 mat seed p0 p1) placed in the WORLD frame:

    east_bomber(pos, yaw, pitch, roll, scale, faction, prop_phase, throttle, seed)
    west_gull(...)  west_flying_wing(...)  east_fighter(...)  airship(...)

Templates are authored once in the body frame (x forward, y port, z up, metres)
and cached; placing one is a single matrix multiply, cheap enough per frame.
Material ids come from materials.MATERIALS_DP (40..49, prop disc 61). Insignia decals carry
uv in 0..1 on wing tops AND undersides (the film camera looks up at them),
fuselage sides and fins. Prop discs carry the spin phase in p0 (turns) and the
spin direction in p1; engine-glow / exhaust intensity rides in p1.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

from . import geom as G
from .materials import (MATERIALS_DP as M, EAST, WEST, HULL, INSIGNIA, PAINT, GLAZING, METAL,
                        RADIAL, JET, NAV_RED, NAV_GREEN, NAV_STROBE, NAV_LENS)

SPANS = {"east_bomber": 35.0, "west_gull": 16.0, "west_flying_wing": 20.0, "east_fighter": 11.0, "airship": 90.0}


# ------------------------------------------------------------------ helpers
def _nav(pos, size, which):
    return G.box(pos, (size, size, size * 0.7), M["nav_light"], which)


def _glow(pos, size, kind, intensity=1.0):
    return G.box(pos, size if isinstance(size, tuple) else (size, size, size), M["engine_glow"], kind, 0.0, intensity)


def _exhaust(x_nozzle, y, z, length, radius, kind, intensity=1.0):
    """Short emissive streak behind a nozzle, tapering; uv.x along the streak (metres), p0 = length."""
    secs = [G.ring_x(x_nozzle, radius, radius, 6, y, z), G.ring_x(x_nozzle - length * 0.5, radius * 0.75, radius * 0.75, 6, y, z),
            G.ring_x(x_nozzle - length, radius * 0.3, radius * 0.3, 6, y, z)]
    return G.loft(secs, M["exhaust"], kind, length, intensity, cap_start=False, cap_end=True)


def _wing_decals(stations, y_frac, size, mat, seed, both_sides=True, lift=0.05):
    """Insignia on top and bottom of a lofted wing at span fraction y_frac (0 root .. 1 tip)."""
    (x0, y0, z0, c0, t0), (x1, y1, z1, c1, t1) = stations[0], stations[-1]
    if len(stations) > 2:  # piecewise: find the segment
        ys = [s[1] for s in stations]
        yt = ys[0] + (ys[-1] - ys[0]) * y_frac
        for a, b in zip(stations[:-1], stations[1:]):
            if min(a[1], b[1]) - 1e-6 <= yt <= max(a[1], b[1]) + 1e-6:
                (x0, y0, z0, c0, t0), (x1, y1, z1, c1, t1) = a, b
                y_frac = (yt - y0) / (y1 - y0 + 1e-9)
                break
    f = y_frac
    x_le = x0 + (x1 - x0) * f; y = y0 + (y1 - y0) * f; z = z0 + (z1 - z0) * f
    c = c0 + (c1 - c0) * f; t = t0 + (t1 - t0) * f
    xc = x_le - 0.5 * c
    # local dihedral so the decal follows the panel
    dz = (z1 - z0) / (abs(y1 - y0) + 1e-9) * np.sign(y1 - y0)
    up = np.array([0.0, -dz, 1.0]); up /= np.linalg.norm(up)
    fwd = np.array([1.0, 0.0, 0.0])
    side = np.cross(up, fwd)         # ~ +y
    sz = min(size, 0.55 * c)
    parts = [G.decal(np.array([xc, y, z + 0.41 * t]) + up * lift, -side, fwd, sz, sz, mat, seed)]
    if both_sides:
        parts.append(G.decal(np.array([xc, y, z - 0.39 * t]) - up * lift, side, fwd, sz, sz, mat, seed))
    return G.cat(parts)


def _side_decals(x, y_half, z, size, mat, seed, lift=0.06):
    """Insignia on both sides of a fuselage / fin (surfaces at y = +-y_half)."""
    return G.cat([G.decal((x, y_half + lift, z), (-1, 0, 0), (0, 0, 1), size, size, mat, seed),
                  G.decal((x, -y_half - lift, z), (1, 0, 0), (0, 0, 1), size, size, mat, seed)])


def _mirror_pair(part):
    return G.cat([part, G.mirror_y(part)])


# ------------------------------------------------------------- (a) EAST bomber
def _tpl_east_bomber(faction, seed):
    hull, ins = HULL[faction], INSIGNIA[faction]
    P = []
    # stubby fuselage, glazed nose (variant 1) + painted body
    nose = [(12.6, 0.30, 0.30, 0.15), (11.2, 1.00, 1.00, 0.10), (9.0, 1.35, 1.40, 0.0)]
    bodyst = [(9.0, 1.35, 1.40, 0.0), (2.0, 1.45, 1.55, 0.0), (-4.5, 1.30, 1.40, 0.05), (-9.5, 0.75, 0.90, 0.35), (-12.8, 0.30, 0.45, 0.70)]
    P.append(G.body(nose, hull, seed, GLAZING, n=8, cap_start=True, cap_end=False))
    P.append(G.body(bodyst, hull, seed, PAINT, n=8, cap_start=False, cap_end=True))
    # cockpit greenhouse + dorsal turret
    P.append(G.loft([G.rect_x(8.6, 1.2, 0.05, 0, 1.40), G.rect_x(7.6, 1.3, 0.75, 0, 1.75), G.rect_x(5.2, 1.3, 0.75, 0, 1.80), G.rect_x(4.2, 1.1, 0.05, 0, 1.55)],
                    hull, seed, 0.0, GLAZING))
    P.append(G.loft([G.ring_x(-1.0, 0.75, 0.75, 8, 0, 1.45), G.ring_x(-1.0, 0.45, 0.45, 8, 0, 1.95)], hull, seed, 0.0, GLAZING, cap_start=False))
    # thick straight wings, slight dihedral
    wing_st = [(3.2, 1.3, -0.25, 5.8, 1.00), (2.3, 17.5, 0.75, 2.6, 0.30)]
    port_wing = G.wing(wing_st, hull, seed)
    P.append(_mirror_pair(port_wing))
    P.append(_mirror_pair(_wing_decals(wing_st, 0.70, 2.6, ins, seed)))
    P.append(_side_decals(-5.5, 1.36, 0.25, 1.9, ins, seed))
    # four nacelles with contra-rotating prop pairs
    for yy in (4.7, 9.9):
        nac = G.cat([G.cylinder(5.6, -1.4, 0.95, 0.65, hull, seed, 0.0, PAINT, cy=yy, cz=-0.15, n=8),
                     G.cylinder(5.6, 6.7, 0.40, 0.06, hull, seed, 0.0, METAL, cy=yy, cz=-0.15, n=6),
                     G.disc((5.85, yy, -0.15), 2.05, 0.08, M["prop_disc"], seed, 0.0, 1.0),
                     G.disc((6.25, yy, -0.15), 1.90, 0.08, M["prop_disc"], seed + 0.37, 0.0, -1.0),
                     _glow((1.4, yy + 1.0, -0.35), (0.6, 0.22, 0.22), RADIAL), _glow((1.4, yy - 1.0, -0.35), (0.6, 0.22, 0.22), RADIAL)])
        P.append(_mirror_pair(nac))
    # twin tails
    tail_st = [(-8.6, 0.0, 0.85, 2.8, 0.28), (-9.3, 5.6, 0.95, 1.9, 0.16)]
    P.append(_mirror_pair(G.wing(tail_st, hull, seed)))
    fin_st = [(-8.3, 5.4, 0.2, 3.0, 0.26), (-9.8, 5.4, 3.6, 1.7, 0.14)]
    fin = G.wing(fin_st, hull, seed, axis="z")
    fin_dec = _side_decals(-9.5, 5.4 + 0.10, 1.9, 1.3, ins, seed)
    P.append(_mirror_pair(G.cat([fin, fin_dec])))
    # antenna mast + wire to the fins
    P.append(G.beam((6.0, 0, 1.9), (5.8, 0, 3.3), 0.09, hull, seed, 0.0, METAL))
    P.append(G.beam((5.8, 0, 3.3), (-9.3, 5.4, 3.6), 0.05, hull, seed, 0.0, METAL))
    P.append(G.beam((5.8, 0, 3.3), (-9.3, -5.4, 3.6), 0.05, hull, seed, 0.0, METAL))
    # nav lights
    P.append(_nav((2.3, 17.6, 0.75), 0.28, NAV_RED))
    P.append(_nav((2.3, -17.6, 0.75), 0.28, NAV_GREEN))
    P.append(_nav((-12.9, 0.0, 0.75), 0.28, NAV_STROBE))
    return G.cat(P)


# -------------------------------------------- (b) WEST gull-wing dive bomber / jet
def _tpl_west_gull(faction, seed):
    hull, ins = HULL[faction], INSIGNIA[faction]
    P = []
    fus = [(6.6, 0.10, 0.10, 0.0), (5.6, 0.42, 0.48, 0.0), (3.6, 0.62, 0.74, 0.0), (0.0, 0.62, 0.78, 0.0), (-3.4, 0.46, 0.58, 0.15), (-6.4, 0.18, 0.28, 0.40)]
    P.append(G.body(fus, hull, seed, PAINT, n=8))
    # long greenhouse canopy
    P.append(G.loft([G.rect_x(3.2, 0.7, 0.05, 0, 0.75), G.rect_x(2.4, 0.74, 0.55, 0, 1.00), G.rect_x(-1.0, 0.70, 0.52, 0, 1.00), G.rect_x(-2.2, 0.5, 0.05, 0, 0.80)],
                    hull, seed, 0.0, GLAZING))
    # inverted gull wing: root -> kink (down) -> tip (up)
    wing_st = [(1.7, 0.6, -0.30, 3.1, 0.46), (1.35, 3.0, -1.50, 2.7, 0.40), (0.9, 8.0, -0.55, 1.3, 0.14)]
    P.append(_mirror_pair(G.wing(wing_st, hull, seed)))
    P.append(_mirror_pair(_wing_decals(wing_st, 0.72, 1.5, ins, seed)))
    P.append(_side_decals(-2.4, 0.62, 0.05, 1.1, ins, seed))
    # underslung jet pods at the kinks, with exhaust glow + streak
    pod = G.cat([G.cylinder(2.8, -1.2, 0.46, 0.38, hull, seed, 0.0, PAINT, cy=3.0, cz=-2.05, n=8),
                 G.cylinder(2.8, 2.5, 0.40, 0.46, hull, seed, 0.0, GLAZING, cy=3.0, cz=-2.05, n=8, caps=True),  # dark intake face
                 _glow((-1.25, 3.0, -2.05), (0.15, 0.6, 0.6), JET), _exhaust(-1.3, 3.0, -2.05, 2.6, 0.3, JET, 0.9)])
    P.append(_mirror_pair(pod))
    # fixed spatted undercarriage (dive-bomber signature)
    spat = G.loft([G.rect_x(1.6, 0.34, 0.5, 1.5, -1.05), G.rect_x(0.4, 0.34, 0.9, 1.5, -1.6), G.rect_x(-0.3, 0.3, 0.6, 1.5, -2.05)], hull, seed, 0.0, PAINT)
    P.append(_mirror_pair(spat))
    # single tall fin + tailplane
    fin_st = [(-4.2, 0.0, 0.35, 2.3, 0.22), (-5.6, 0.0, 3.1, 1.2, 0.10)]
    P.append(G.wing(fin_st, hull, seed, axis="z"))
    P.append(_side_decals(-5.0, 0.08, 1.9, 1.0, ins, seed))
    tail_st = [(-4.6, 0.0, 0.45, 1.7, 0.18), (-4.9, 2.7, 0.55, 1.0, 0.10)]
    P.append(_mirror_pair(G.wing(tail_st, hull, seed)))
    # antenna mast
    P.append(G.beam((1.0, 0, 1.0), (0.9, 0, 1.8), 0.06, hull, seed, 0.0, METAL))
    P.append(G.beam((0.9, 0, 1.8), (-5.4, 0, 3.0), 0.04, hull, seed, 0.0, METAL))
    P.append(_nav((0.9, 8.05, -0.55), 0.22, NAV_RED))
    P.append(_nav((0.9, -8.05, -0.55), 0.22, NAV_GREEN))
    P.append(_nav((-6.5, 0.0, 0.45), 0.22, NAV_STROBE))
    return G.cat(P)


# ------------------------------------------------------- (c) WEST flying wing
def _tpl_west_flying_wing(faction, seed):
    hull, ins = HULL[faction], INSIGNIA[faction]
    P = []
    # single loft from tip to tip, swept leading edge, nearly straight trailing edge
    st = [(-5.2, 10.0, 0.45, 1.6, 0.18), (-1.9, 4.2, 0.15, 4.4, 0.62), (0.6, 0.0, 0.0, 7.0, 1.15),
          (-1.9, -4.2, 0.15, 4.4, 0.62), (-5.2, -10.0, 0.45, 1.6, 0.18)]
    P.append(G.wing(st, hull, seed))
    # central canopy bulge
    P.append(G.loft([G.rect_x(-0.2, 0.6, 0.05, 0, 0.55), G.rect_x(-1.0, 0.8, 0.5, 0, 0.75), G.rect_x(-2.6, 0.7, 0.45, 0, 0.72), G.rect_x(-3.6, 0.4, 0.05, 0, 0.5)],
                    hull, seed, 0.0, GLAZING))
    # intakes on the leading edge (dark glazing-variant quads) and the two jets at the trailing edge
    for yy in (1.4, -1.4):
        x_le = 0.6 - 2.5 * abs(yy) / 4.2
        P.append(G.decal((x_le - 0.05, yy, 0.15), (0, 1, 0), (0, 0, 1), 0.9, 0.45, hull, seed, 0.0, GLAZING))
        x_te = x_le - (7.0 - 2.6 * abs(yy) / 4.2) + 0.1
        P.append(_glow((x_te, yy, 0.05), (0.15, 0.6, 0.55), JET))
        P.append(_exhaust(x_te - 0.05, yy, 0.05, 3.0, 0.3, JET, 0.9))
    # outer wing decals top + bottom
    half = [(0.6, 0.0, 0.0, 7.0, 1.15), (-1.9, 4.2, 0.15, 4.4, 0.62), (-5.2, 10.0, 0.45, 1.6, 0.18)]
    P.append(_mirror_pair(_wing_decals(half, 0.62, 1.7, ins, seed)))
    # small downward wingtip fins (drag rudders)
    for yy in (9.6, -9.6):
        P.append(G.wing([(-5.0, yy, 0.42, 1.5, 0.12), (-5.4, yy, -0.5, 1.0, 0.08)], hull, seed, axis="z"))
    P.append(_nav((-5.2, 10.05, 0.45), 0.2, NAV_RED))
    P.append(_nav((-5.2, -10.05, 0.45), 0.2, NAV_GREEN))
    P.append(_nav((-6.45, 0.0, 0.1), 0.2, NAV_STROBE))
    return G.cat(P)


# ------------------------------------------------------------ (d) EAST fighter
def _tpl_east_fighter(faction, seed):
    hull, ins = HULL[faction], INSIGNIA[faction]
    P = []
    fus = [(4.7, 0.18, 0.18, 0.05), (4.3, 0.64, 0.64, 0.0), (2.6, 0.66, 0.70, 0.0), (0.0, 0.56, 0.64, 0.05), (-2.8, 0.32, 0.42, 0.22), (-4.7, 0.10, 0.22, 0.40)]
    P.append(G.body(fus, hull, seed, PAINT, n=8))
    P.append(G.cylinder(4.75, 5.45, 0.30, 0.05, hull, seed, 0.0, METAL, n=6))
    P.append(G.disc((4.85, 0.0, 0.0), 1.55, 0.07, M["prop_disc"], seed, 0.0, 1.0))
    # bubble canopy
    P.append(G.loft([G.rect_x(1.6, 0.6, 0.05, 0, 0.68), G.rect_x(0.9, 0.62, 0.5, 0, 0.95), G.rect_x(-0.6, 0.55, 0.42, 0, 0.9), G.rect_x(-1.4, 0.3, 0.05, 0, 0.7)],
                    hull, seed, 0.0, GLAZING))
    wing_st = [(1.7, 0.6, -0.35, 2.4, 0.36), (1.15, 5.5, 0.15, 1.2, 0.12)]
    P.append(_mirror_pair(G.wing(wing_st, hull, seed)))
    P.append(_mirror_pair(_wing_decals(wing_st, 0.62, 1.25, ins, seed)))
    P.append(_side_decals(-1.8, 0.46, 0.15, 0.85, ins, seed))
    # exhaust stubs either side of the cowling
    P.append(_mirror_pair(_glow((3.3, 0.70, -0.15), (0.5, 0.14, 0.18), RADIAL)))
    fin_st = [(-3.3, 0.0, 0.35, 1.6, 0.16), (-4.2, 0.0, 2.0, 0.9, 0.08)]
    P.append(G.wing(fin_st, hull, seed, axis="z"))
    tail_st = [(-3.5, 0.0, 0.35, 1.3, 0.14), (-3.7, 1.9, 0.4, 0.8, 0.08)]
    P.append(_mirror_pair(G.wing(tail_st, hull, seed)))
    P.append(G.beam((0.6, 0, 0.9), (0.5, 0, 1.6), 0.05, hull, seed, 0.0, METAL))
    P.append(_nav((1.15, 5.55, 0.15), 0.18, NAV_RED))
    P.append(_nav((1.15, -5.55, 0.15), 0.18, NAV_GREEN))
    P.append(_nav((-4.8, 0.0, 0.45), 0.18, NAV_STROBE))
    return G.cat(P)


# ------------------------------------------------------------- (e) AIRSHIP
def _hull_radius(x, L=45.0, R=11.0):
    if x >= 0:
        return R * math.sqrt(max(0.0, 1 - (x / L) ** 2.2))
    return R * max(0.0, 1 - (abs(x) / L) ** 1.8) ** 0.65


def _tpl_airship(faction, seed):
    hull, ins = HULL[faction], INSIGNIA[faction]
    skin = M["airship_skin"]
    P = []
    xs = [45.0, 44.2, 42.0, 38.0, 32.0, 24.0, 14.0, 4.0, -6.0, -16.0, -25.0, -32.0, -38.0, -42.0, -44.5, -45.0]
    rings = [G.ring_x(x, _hull_radius(x), _hull_radius(x), 16) for x in xs]
    P.append(G.loft(rings, skin, seed, 0.0, 0.0, cap_start=True, cap_end=True))
    # gondola (control car) under the forward hull
    gz = -_hull_radius(8.0)
    P.append(G.loft([G.rect_x(15.0, 1.6, 1.2, 0, gz - 0.9), G.rect_x(13.0, 3.0, 2.6, 0, gz - 1.25), G.rect_x(3.0, 3.0, 2.6, 0, gz - 1.25), G.rect_x(1.0, 2.0, 1.4, 0, gz - 0.9)],
                    hull, seed, 0.0, PAINT))
    # window band around the gondola (glazing-variant decals)
    for sgn in (1, -1):
        P.append(G.decal((8.0, sgn * 1.56, gz - 0.75), (-sgn, 0, 0), (0, 0, 1), 9.0, 0.7, hull, seed, 0.0, GLAZING))
    P.append(G.decal((14.3, 0.0, gz - 0.85), (0, -1, 0), (0, 0, 1), 1.6, 0.7, hull, seed, 0.0, GLAZING))
    # engine cars (pusher props) on both flanks
    for sgn in (1, -1):
        yy = sgn * 12.4
        car = G.cat([G.cylinder(-3.0, -8.4, 1.0, 0.75, hull, seed, 0.0, PAINT, cy=yy, cz=-3.5, n=8),
                     G.disc((-8.8, yy, -3.5), 2.4, 0.08, M["prop_disc"], seed + 0.1 * sgn, 0.0, float(sgn)),
                     _glow((-4.0, yy, -4.6), (0.6, 0.3, 0.2), RADIAL, 0.6)])
        hr = _hull_radius(-5.5)
        for dx in (-4.0, -7.5):
            car = G.cat([car, G.beam((dx, yy, -3.3), (dx, sgn * hr * 0.92, -hr * 0.38), 0.18, hull, seed, 0.0, METAL),
                         G.beam((dx, yy, -3.3), (dx, sgn * hr * 0.75, -hr * 0.65), 0.18, hull, seed, 0.0, METAL)])
        P.append(car)
    # cruciform tail fins (top, bottom, port, starboard); insignia on the vertical ones
    fin_top = [(-23.0, 0.0, 5.0, 17.0, 1.0), (-32.5, 0.0, 15.5, 8.0, 0.30)]
    fin_bot = [(-23.0, 0.0, -5.0, 17.0, 1.0), (-32.0, 0.0, -13.0, 8.0, 0.30)]
    P.append(G.wing(fin_top, skin, seed, axis="z"))
    P.append(G.wing(fin_bot, skin, seed, axis="z"))
    P.append(_side_decals(-33.0, 0.28, 10.5, 5.0, ins, seed))
    P.append(_side_decals(-32.5, 0.28, -9.5, 4.0, ins, seed))
    fin_side = [(-23.0, 5.0, 0.0, 17.0, 1.0), (-32.5, 15.5, 0.0, 8.0, 0.30)]
    P.append(_mirror_pair(G.wing(fin_side, skin, seed)))
    # big insignia wrapped on both hull flanks
    hr = _hull_radius(18.0)
    P.append(G.curved_decal(18.0, 0.0, hr + 0.08, 7.0, ins, seed))
    P.append(G.curved_decal(18.0, math.pi, hr + 0.08, 7.0, ins, seed))
    # antenna array: mast, whip aerials along the spine, frame aerial, wire
    top = lambda x: _hull_radius(x)  # noqa: E731
    P.append(G.beam((30.0, 0, top(30.0) - 0.2), (30.0, 0, top(30.0) + 5.0), 0.16, hull, seed, 0.0, METAL))
    for x in (12.0, 2.0, -8.0, -18.0):
        P.append(G.beam((x, 0, top(x) - 0.2), (x, 0, top(x) + 3.0 + 0.6 * math.sin(x)), 0.08, hull, seed, 0.0, METAL))
    fz = top(-4.0) + 0.5
    for a, b in (((0.0, -2.5, fz), (0.0, 2.5, fz)), ((0.0, 2.5, fz), (0.0, 2.5, fz + 3.0)), ((0.0, 2.5, fz + 3.0), (0.0, -2.5, fz + 3.0)), ((0.0, -2.5, fz + 3.0), (0.0, -2.5, fz))):
        P.append(G.beam(a, b, 0.08, hull, seed, 0.0, METAL))
    P.append(G.beam((30.0, 0, top(30.0) + 5.0), (-32.5, 0, 15.6), 0.05, hull, seed, 0.0, METAL))
    # nose dish (ventral), slightly tilted
    P.append(G.disc((36.0, 0.0, -_hull_radius(36.0) - 1.4), 1.6, 0.12, hull, seed, 0.0, METAL, axis="z"))
    P.append(G.beam((36.0, 0.0, -_hull_radius(36.0)), (36.0, 0.0, -_hull_radius(36.0) - 1.4), 0.2, hull, seed, 0.0, METAL))
    # two searchlight housings under the hull with steady white lenses
    for x in (24.0, -10.0):
        zb = -_hull_radius(x)
        P.append(G.loft([G.rect_z(zb + 0.2, 1.8, 1.8, x, 0), G.rect_z(zb - 1.6, 1.8, 1.8, x, 0)], hull, seed, 0.0, PAINT))
        P.append(G.box((x, 0.0, zb - 1.75), (1.5, 1.5, 0.25), M["nav_light"], NAV_LENS))
    # nav lights: red port / green starboard amidships, white steady nose, white strobe tail
    P.append(_nav((4.0, 11.25, 0.0), 0.5, NAV_RED))
    P.append(_nav((4.0, -11.25, 0.0), 0.5, NAV_GREEN))
    P.append(_nav((45.3, 0.0, 0.0), 0.5, NAV_LENS))
    P.append(_nav((-45.3, 0.0, 0.0), 0.5, NAV_STROBE))
    return G.cat(P)


_TEMPLATES = {"east_bomber": _tpl_east_bomber, "west_gull": _tpl_west_gull, "west_flying_wing": _tpl_west_flying_wing,
              "east_fighter": _tpl_east_fighter, "airship": _tpl_airship}


@lru_cache(maxsize=32)
def template(kind: str, faction: int, seed: float = 0.0) -> np.ndarray:
    """Body-frame template (cached). seed is quantised to 1/64 so the cache stays small."""
    return _TEMPLATES[kind](faction, round(seed * 64) / 64)


def place(kind: str, pos, yaw=0.0, pitch=0.0, roll=0.0, scale=1.0, faction=None, prop_phase=0.0,
          throttle=1.0, seed=0.0) -> np.ndarray:
    """Place a vehicle in the world. prop_phase in turns (p0 of prop discs), throttle scales
    engine-glow / exhaust intensity (p1 of materials 44 / 47)."""
    if faction is None:
        faction = EAST if kind.startswith("east") else WEST
    v = template(kind, faction, seed).copy()
    mat = v[:, 8]
    pm = mat == M["prop_disc"]
    v[pm, 10] = (prop_phase + v[pm, 9]) % 1.0          # per-disc offset via seed so pairs differ
    gm = (mat == M["engine_glow"]) | (mat == M["exhaust"])
    v[gm, 11] *= throttle
    return G.transform(v, pos, G.rot_matrix(yaw, pitch, roll), scale)


def east_bomber(pos, yaw=0.0, pitch=0.0, roll=0.0, scale=1.0, faction=EAST, prop_phase=0.0, throttle=1.0, seed=0.0):
    return place("east_bomber", pos, yaw, pitch, roll, scale, faction, prop_phase, throttle, seed)


def west_gull(pos, yaw=0.0, pitch=0.0, roll=0.0, scale=1.0, faction=WEST, prop_phase=0.0, throttle=1.0, seed=0.0):
    return place("west_gull", pos, yaw, pitch, roll, scale, faction, prop_phase, throttle, seed)


def west_flying_wing(pos, yaw=0.0, pitch=0.0, roll=0.0, scale=1.0, faction=WEST, prop_phase=0.0, throttle=1.0, seed=0.0):
    return place("west_flying_wing", pos, yaw, pitch, roll, scale, faction, prop_phase, throttle, seed)


def east_fighter(pos, yaw=0.0, pitch=0.0, roll=0.0, scale=1.0, faction=EAST, prop_phase=0.0, throttle=1.0, seed=0.0):
    return place("east_fighter", pos, yaw, pitch, roll, scale, faction, prop_phase, throttle, seed)


def airship(pos, yaw=0.0, pitch=0.0, roll=0.0, scale=1.0, faction=WEST, prop_phase=0.0, throttle=1.0, seed=0.0):
    return place("airship", pos, yaw, pitch, roll, scale, faction, prop_phase, throttle, seed)


if __name__ == "__main__":
    for k in _TEMPLATES:
        v = template(k, EAST if k.startswith("east") else WEST)
        ext = v[:, :3].max(axis=0) - v[:, :3].min(axis=0)
        print(f"{k:18s} {len(v):6d} verts  extent L={ext[0]:.1f} span={ext[1]:.1f} h={ext[2]:.1f}")
