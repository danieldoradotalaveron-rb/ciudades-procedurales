"""Sub-generators shared by the kits (spires, shafts, buttresses, tanks, pipe runs, cranes, walls...). Each one draws
into a ``Builder`` at a given integrity (1 intact .. 0 gone), draws its randomness from the ``rng`` it is given (kits
pass one salted by part id, so a part's noise does not change with the state) and reports lost volume to the ledger."""
from __future__ import annotations

import math

import numpy as np

from . import geom
from .base import DebrisLedger, ragged_slab


def supported(top_integ: float, support_integ: float) -> float:
    """A part resting on another one is only as good as long as its support is still whole (no floating remnants)."""
    return top_integ if support_integ >= 0.999 else 0.0


def survives(integ: float, u: float) -> bool:
    """Discrete elements fall one by one: element with threshold ``u`` stays while integrity > u."""
    return integ > u or integ >= 0.999


def ragged_shaft(b, led: DebrisLedger, material, part, cx, cy, z0, r0, r1, h, integ, rng, sectors=8, rough=0.6, lod="near",
                 phase_deg=0.0) -> float:
    """A tapered round shaft (radius r0 at the base, r1 at height h) that breaks into jagged sectors. Returns the
    height of the highest surviving sector."""
    n = max(4, sectors // (2 if lod == "far" else 1))
    noise = rng.uniform(-1, 1, n)
    amp = rough * 2.0 * min(integ, 1.0 - integ)
    hs = h * np.clip(integ + amp * noise, 0.0, 1.0) if integ < 0.999 else np.full(n, h)
    hs = np.maximum(hs, h * 0.03 * (1.0 - integ))
    top = 0.0
    for i in range(n):
        hi = float(hs[i])
        a0 = math.radians(phase_deg) + i * 2 * math.pi / n
        a1 = math.radians(phase_deg) + (i + 1) * 2 * math.pi / n
        rt = r0 + (r1 - r0) * hi / h
        bot = np.array([[0, 0, 0], [r0 * math.cos(a0), r0 * math.sin(a0), 0], [r0 * math.cos(a1), r0 * math.sin(a1), 0]])
        tp = np.array([[0, 0, hi], [rt * math.cos(a0), rt * math.sin(a0), hi], [rt * math.cos(a1), rt * math.sin(a1), hi]])
        if hi > 0.02:
            b.add(material, geom.prism_between(bot, tp, cx, cy, z0), part)
        top = max(top, hi)
        full = math.pi * h * (r0 * r0 + r0 * r1 + r1 * r1) / 3 / n
        kept = math.pi * hi * (r0 * r0 + r0 * rt + rt * rt) / 3 / n
        led.lose(material, full - kept)
    return top


def pyramid_cap(b, led, material, part, cx, cy, z0, r, h, integ, rng, u=None, sides=8, lod="near") -> bool:
    """A conical/pyramidal cap (spire tip, tank lid, conical roof). Present while integ > its threshold."""
    u = rng.uniform(0.0, 0.9) if u is None else u
    sides = max(4, sides // (2 if lod == "far" else 1))
    if survives(integ, u):
        b.add(material, geom.cone(cx, cy, z0, r, h, sides), part)
        return True
    led.lose(material, math.pi * r * r * h / 3)
    return False


def wedge(cx, cy, z0, depth, thick, h, yaw_deg=0.0, top_frac=0.15) -> np.ndarray:
    """Buttress profile: depth at the foot, narrowing to ``top_frac`` of it at the top, starting at the origin and
    pointing along +X (then yawed about (cx, cy))."""
    bot = np.array([[0, -thick / 2, 0], [depth, -thick / 2, 0], [depth, thick / 2, 0], [0, thick / 2, 0]], float)
    top = np.array([[0, -thick / 2, h], [depth * top_frac, -thick / 2, h], [depth * top_frac, thick / 2, h],
                    [0, thick / 2, h]], float)
    return geom.prism_between(bot, top, cx, cy, z0, yaw_deg)


def buttress(b, led, material, part, x, y, z0, yaw_deg, depth, thick, h, integ, rng) -> None:
    """A sloped buttress against a wall at (x, y) pointing outward along yaw."""
    hh = h * (integ if integ < 0.999 else 1.0) * (1.0 - 0.3 * rng.uniform() * (1.0 - integ))
    vol_full = 0.5 * depth * thick * h
    if hh > 0.3:
        t = wedge(0, 0, 0, depth * (hh / h) ** 0.5 if hh < h else depth, thick, hh, 0.0)
        b.add(material, geom.translate(geom.yaw_about(t, yaw_deg), x, y, z0), part)
    led.lose(material, max(0.0, vol_full - 0.5 * depth * thick * hh))


def wall(b, led, material, part, x0, y0, x1, y1, z0, h, thick, integ, rng, cell_m=2.0, lod="near", rough=0.6) -> None:
    """A straight wall between two points that breaks into a ragged stump."""
    L = math.hypot(x1 - x0, y1 - y0)
    yaw = math.degrees(math.atan2(y1 - y0, x1 - x0))
    lost = ragged_slab(b, material, part, (x0 + x1) / 2, (y0 + y1) / 2, z0, L, thick, h, integ, rng, cell_m, rough, yaw=yaw,
                       lod=lod)
    led.lose(material, lost)


def slab(b, led, material, part, cx, cy, z0, w, d, h, integ, rng, cell_m=2.5, yaw=0.0, lod="near", rough=0.6, stub=0.04) -> None:
    """``stub=0`` for elevated slabs: when broken they leave nothing hanging at their nominal height."""
    led.lose(material, ragged_slab(b, material, part, cx, cy, z0, w, d, h, integ, rng, cell_m, rough, stub=stub, yaw=yaw, lod=lod))


def rings(b, material, part, cx, cy, z0, r, h, n_bands, band_h=0.35, grow=0.25, sides=10) -> None:
    """Thin reinforcing bands around a shaft (chimneys, tanks): visible rust-coloured rings."""
    for k in range(n_bands):
        zz = z0 + h * (k + 1) / (n_bands + 1)
        b.add(material, geom.frustum(cx, cy, zz, r + grow, r + grow, band_h, sides), part)


def chimney(b, led, material, part, cx, cy, z0, r0, r1, h, integ, rng, bands=4, lod="near") -> tuple[float, float]:
    """Tapered chimney with bands. Returns (top z, top radius) of the tallest surviving sector for the smoke socket."""
    top = ragged_shaft(b, led, material, part, cx, cy, z0, r0, r1, h, integ, rng, sectors=10, rough=0.5, lod=lod)
    if integ >= 0.999:
        rings(b, material, part + "_bands", cx, cy, z0, (r0 + r1) / 2, h, bands, sides=10 if lod == "near" else 6)
    return z0 + top, r0 + (r1 - r0) * top / h


def tank(b, led, material, part, cx, cy, z0, r, h, integ, rng, lod="near", roof="cone") -> float:
    """Storage tank: shell + roof + a ladder. Roof goes first, then the shell opens up. Returns the roof/rim height."""
    sides = 14 if lod == "near" else 8
    if integ >= 0.999:
        b.add(material, geom.cylinder(cx, cy, z0, r, h, sides), part)
    else:
        top = ragged_shaft(b, led, material, part, cx, cy, z0, r, r, h, 0.15 + 0.85 * integ, rng, sectors=sides, rough=0.4,
                           lod=lod)
        h_eff = top
    h_eff = h if integ >= 0.999 else max(0.5, h_eff)
    u = rng.uniform(0.2, 0.6)
    if roof == "cone" and integ >= 0.9:
        pyramid_cap(b, led, material, part + "_roof", cx, cy, z0 + h, r * 1.02, r * 0.18, integ, rng, u=u, sides=sides)
    if integ >= 0.999:
        b.add("metal_burnt", geom.tube((cx + r, cy, z0), (cx + r, cy, z0 + h), 0.06, 4), part + "_ladder")
    return z0 + h_eff


def pipe_run(b, led, material, part, pts, r, integ, rng, support_every=6.0, support_h=None, lod="near") -> None:
    """A pipe along a polyline of (x, y, z) points, with supports and elbow collars. Segments drop out one by one as the
    integrity falls and the free end sags."""
    sink = min(1.0, 2.0 * integ)                      # below half integrity the run settles onto the ground
    pts = [np.asarray(p, float) * np.array([1.0, 1.0, sink]) for p in pts]
    sides = 6 if lod == "near" else 4
    for i in range(len(pts) - 1):
        p0, p1 = pts[i], pts[i + 1]
        u = rng.uniform(0.0, 0.85)
        vol = math.pi * r * r * float(np.linalg.norm(p1 - p0))
        if survives(integ, u):
            if integ < 0.999 and i == len(pts) - 2 or (integ < 0.6 and rng.uniform() < 0.4):
                p1 = p1 - np.array([0.0, 0.0, (1.0 - integ) * float(np.linalg.norm(p1 - p0)) * 0.6])
                p1[2] = max(p1[2], r * 1.5)                 # never below the ground
            b.add(material, geom.tube(p0, p1, r, sides), part)
            b.add(material, geom.cylinder(p1[0], p1[1], p1[2] - r * 1.6, r * 1.4, r * 0.6, sides), part + "_collar")
        else:
            led.lose(material, vol)
        L = float(np.linalg.norm(p1 - p0))
        n = int(L // support_every)
        for k in range(1, n + 1):
            q = p0 + (p1 - p0) * (k * support_every / L)
            if q[2] > 0.5 and survives(integ, rng.uniform(0.0, 0.5)):
                b.add("concrete_broken", geom.box(q[0], q[1], 0, 0.5, 0.5, q[2] - r))


def crane(b, led, material, part, cx, cy, z0, mast_h, jib_len, counter_len, integ, rng, lod="near") -> dict:
    """Tower crane: mast (square, tapered) + jib + counter-jib + hook line. The jib is its own part (``part``+"_jib") so the
    rotate behaviour can target it; it hangs from the mast top when the crane is damaged. Returns pivot and jib tip."""
    sides = 4
    top = ragged_shaft(b, led, material, part + "_mast", cx, cy, z0, 1.4, 1.0, mast_h, integ, rng, sectors=8, rough=0.35,
                       lod=lod, phase_deg=45)
    pivot = np.array([cx, cy, z0 + top])
    jib_ok = survives(integ, rng.uniform(0.1, 0.5))
    droop = 0.0 if integ >= 0.999 else (1.0 - integ) * 55.0
    tris = np.concatenate([geom.tube((0, 0, 0.8), (jib_len, 0, 0.8), 0.22, sides + 2),
                           geom.tube((0, 0, 0.8), (-counter_len, 0, 0.8), 0.22, sides + 2),
                           geom.box(-counter_len * 0.8, 0, 0, 2.2, 1.2, 1.4),
                           geom.tube((jib_len * 0.7, 0, 0.7), (jib_len * 0.7, 0, -mast_h * 0.25), 0.04, 3)])
    if not jib_ok:
        led.lose(material, 6.0)
    else:
        if droop:
            tris = geom.tilt(tris, (0, 0, 0), 90.0, -droop)
        yaw = rng.uniform(0, 360)
        tris = geom.translate(geom.yaw_about(tris, yaw), *pivot)
        b.add(material, tris, part + "_jib")
    return {"pivot": tuple(pivot), "jib_len": jib_len, "ok": jib_ok}


def battlements(b, led, material, part, cx, cy, z0, r, integ, rng, count=10, size=0.8) -> None:
    for k in range(count):
        if survives(integ, rng.uniform(0.0, 0.8)):
            a = 2 * math.pi * k / count
            b.add(material, geom.box(cx + r * math.cos(a), cy + r * math.sin(a), z0, size, size * 0.6, size * 1.1,
                                     math.degrees(a)), part)
        else:
            led.lose(material, size * size * 0.6 * size * 1.1)
