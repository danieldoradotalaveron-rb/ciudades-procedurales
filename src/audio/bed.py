"""Layer 1 - the bed. A hollow city-at-night rumble, cold wind through the tower's steel
lattice, the roar and crackle of the distant fire columns and a few closer pops.

All beds are rendered N + XF samples long and folded onto the loop with the equal-power
seam crossfade (dsp.fold); every modulation is loop-periodic (k/15 Hz), so nothing
jumps at the seam.
"""
from __future__ import annotations

import numpy as np

from . import dsp, space
from .dsp import SR, N, XF, db


def city_rumble(r, cfg, scene):
    """Brown noise through a slowly breathing resonant low-pass; wide, mostly mono below 80 Hz."""
    n = N + XF
    t = dsp.time_axis(n)
    breath = dsp.periodic_lfo(r, n, harmonics=3, lo_k=1, slope=0.8)        # 0.067-0.2 Hz
    breath2 = dsp.periodic_lfo(r, n, harmonics=4, lo_k=2, slope=1.0)
    fc = 62.0 + 22.0 * breath + 8.0 * breath2                               # 32-92 Hz
    core = dsp.tv_filter(dsp.brown(r, n), fc, 1.6, "low")
    core /= (np.std(core) + 1e-9)
    air_l = dsp.lp(dsp.pink(r, n), 240.0, 2)
    air_r = dsp.lp(dsp.pink(r, n), 240.0, 2)
    amp = (0.80 + 0.20 * breath) * (0.9 + 0.1 * breath2)
    mid = core * amp
    st = np.stack([mid + 0.33 * air_l, mid + 0.33 * air_r], axis=1)
    st = dsp.fold(st) * db(-37.0)
    return st.astype(np.float32)


def wind_gust(r, n=N + XF):
    """The shared, loop-periodic gust envelope (0.35..1) that drives the wind, the rain and the fires."""
    g = dsp.periodic_walk(r, n, knots=22, smooth=3)
    return 0.35 + 0.65 * g ** 1.6


def lattice_wind(r, cfg, scene, gust):
    """Gusting wind: broadband hiss whose brightness follows the gust, plus five narrow steel
    resonances that only sing when the gust passes their threshold (the tower's lattice)."""
    n = N + XF
    fast = dsp.periodic_lfo(r, n, harmonics=14, lo_k=4, slope=0.9) * 0.5 + 0.5  # turbulence 0.27-1.1 Hz
    g = gust * (0.6 + 0.4 * fast)
    fc = 220.0 + 1100.0 * g ** 1.5
    body_l = dsp.tv_filter(dsp.hp(dsp.white(r, n), 90.0), fc, 0.9, "low") * g
    body_r = dsp.tv_filter(dsp.hp(dsp.white(r, n), 90.0), fc * 1.07, 0.9, "low") * np.roll(g, int(0.11 * SR))
    whistle = np.zeros((n, 2), np.float32)
    for i, (f0, thr, pan) in enumerate([(420.0, 0.62, -0.5), (610.0, 0.70, 0.3), (850.0, 0.78, -0.2),
                                        (1180.0, 0.84, 0.55), (1640.0, 0.90, -0.65)]):
        drift = dsp.periodic_lfo(r, n, harmonics=5, lo_k=1 + i, slope=1.0) * 0.025
        w = dsp.tv_filter(dsp.white(r, n), f0 * (1 + drift), 28.0, "band")
        w /= (np.std(w) + 1e-9)
        gate = np.clip((g - thr) / (1 - thr), 0, 1) ** 2
        gate = dsp.lp(gate.astype(np.float32), 3.0)
        whistle += dsp.pan2(w * gate, pan, itd=False) * db(-13.0 - 1.2 * i)
    st = np.stack([body_l, body_r], axis=1) * db(-24.0) + whistle * db(-27.0)
    return dsp.fold(st).astype(np.float32)


def fire_columns(r, cfg, scene):
    """The large fires: a low-mid turbulent roar (fast flutter on band-passed brown noise) with
    a grain cloud of crackles, each coloured and panned by its distance / screen position; the rain
    adds steam hiss and sizzle. The fourth (the barricade / stage fire on the lawn) is a close point
    source and goes through the binaural spatialiser."""
    n = N + XF
    out = np.zeros((n, 2), np.float32)
    extra = np.zeros((N, 2), np.float32)           # already-circular sources, added after the fold
    fires = [f for f in cfg["fires"]["large"] if f.get("event") != "explosion"][:4]
    for i, f in enumerate(fires):
        dist, sx = scene.rel(f["x"], f["y"], f["height"] * 0.5)
        pan = dsp.sx_to_pan(sx)
        inten = float(f.get("intensity", 1.0)) * float(f.get("radius", 60)) / 60.0
        gain = space.distance_gain(dist, 700.0) * inten
        roar = dsp.bp(dsp.brown(r, n), 28.0, 360.0, 2)
        roar /= (np.std(roar) + 1e-9)
        roar *= dsp.flutter(r, n, 9.0 + 3 * i, 0.55) * dsp.flutter(r, n, 1.2, 0.35)
        roar *= 0.85 + 0.15 * dsp.periodic_lfo(r, n, harmonics=4, lo_k=1)
        # crackle grains: short decaying noise bursts, low-passed by the air
        crack = np.zeros(n, np.float32)
        rate = 18.0 * inten
        for t0 in dsp.poisson_times(r, rate, (N + XF) / SR):
            L = int(r.uniform(0.003, 0.018) * SR)
            g = r.standard_normal(L).astype(np.float32) * np.exp(-np.arange(L) / (L * r.uniform(0.15, 0.4)))
            dsp.place(crack, g, t0, r.uniform(0.3, 1.0) ** 2)
        crack = dsp.lp(dsp.hp(crack, 700.0), space.air_cutoff(dist)) * 1.2
        steam = dsp.bp(dsp.white(r, n), 2500.0, 7000.0) * dsp.flutter(r, n, 6.0, 0.6) * dsp.flutter(r, n, 0.4, 0.5)
        sizz = np.zeros(n, np.float32)
        for t0 in dsp.poisson_times(r, 6.0 * inten, (N + XF) / SR):
            L = int(r.uniform(0.015, 0.05) * SR)
            dsp.place(sizz, dsp.hp(r.standard_normal(L).astype(np.float32), 1500.0) * np.exp(-np.arange(L) / (L * 0.5)), t0, r.uniform(0.2, 0.7))
        wet = dsp.lp((steam * 0.35 + sizz).astype(np.float32), space.air_cutoff(dist)); wet /= (np.std(wet) + 1e-9)
        src = roar * db(-34.5) + crack * db(-33.0) + wet * db(-41.0)
        if i == 3:      # barricade fire: close, crackle-heavy, binaural
            mono = dsp.fold((roar * db(-40.0) + crack * db(-30.0) + wet * db(-39.0)) * gain * 1.5)
            extra += space.binaural(mono, space.azimuth_deg(sx), r, er=True)
            continue
        if i == 1:      # the big right-bank column reads wider: two decorrelated halves
            src_b = roar * np.roll(dsp.flutter(r, n, 11.0, 0.5), 977) * db(-34.5) + np.roll(crack, 3300) * db(-34.0)
            out += dsp.spread2(src, src_b, pan, width=0.45) * gain
        else:
            out += dsp.pan2(src, pan) * gain
    return dsp.fold(out).astype(np.float32) + extra


def near_pops(r, cfg, scene):
    """Sparse closer pops and the odd collapse-crackle from the barricades / rooftop fire."""
    n = N
    out = np.zeros((n, 2), np.float32)
    dist = 600.0
    for t0 in dsp.poisson_times(r, 1.1):
        L = int(r.uniform(0.006, 0.03) * SR)
        g = r.standard_normal(L).astype(np.float32) * np.exp(-np.arange(L) / (L * 0.2))
        g = dsp.lp(dsp.hp(g, 900.0), space.air_cutoff(dist))
        st = dsp.pan2(g, r.uniform(-0.35, 0.5))
        dsp.place(out, st, t0, db(-13.0) * r.uniform(0.4, 1.0))
    for t0 in (1.9, 6.75, 10.9):                     # collapse crackles: a burst of a dozen pops
        pan = r.uniform(-0.3, 0.4)
        for k in range(r.integers(8, 16)):
            L = int(r.uniform(0.004, 0.02) * SR)
            g = r.standard_normal(L).astype(np.float32) * np.exp(-np.arange(L) / (L * 0.25))
            g = dsp.lp(dsp.hp(g, 700.0), space.air_cutoff(dist))
            dsp.place(out, dsp.pan2(g, pan + r.uniform(-0.08, 0.08)), t0 + r.exponential(0.18), db(-14.0) * r.uniform(0.4, 1.0))
    return out


def rain(r, cfg, scene, gust, swell):
    """Steady night rain: a dense granular patter on the hard surfaces near the camera (three decorrelated
    grain streams, left / centre / right), a hiss over the far city, drips and a trickle nearby; the density
    follows the shared wind gust and swells briefly after the lightning (`swell`). Sits under everything."""
    n = N + XF
    g = (0.55 + 0.45 * gust) * np.concatenate([swell, swell[:XF]])
    streams = []
    for k in range(3):
        s = np.zeros(n, np.float32)
        for t0 in dsp.poisson_times(r, 260.0, n / SR):
            L = int(r.uniform(0.0008, 0.004) * SR)
            dsp.place(s, r.standard_normal(L).astype(np.float32) * np.exp(-np.arange(L) / (L * 0.4)), t0, r.uniform(0.3, 1.0))
        s = dsp.bp(s[:n], 1200.0, 7500.0, 2)
        s *= g * dsp.flutter(r, n, 4.0, 0.25)
        s /= (np.std(s) + 1e-9)
        streams.append(s)
    patter = np.stack([streams[0] * 0.8 + streams[1] * 0.5, streams[2] * 0.8 + streams[1] * 0.5], axis=1)
    hiss_l = dsp.bp(dsp.white(r, n), 1500.0, 6000.0, 2) * (0.7 + 0.3 * gust) * g
    hiss_r = dsp.bp(dsp.white(r, n), 1500.0, 6000.0, 2) * (0.7 + 0.3 * np.roll(gust, 3001)) * g
    hiss = np.stack([hiss_l, hiss_r], axis=1); hiss /= (np.std(hiss) + 1e-9)
    bed_rain = dsp.fold(patter * db(-33.0) + hiss * db(-40.0))
    # drips: short rising plinks on hard metal / stone close by, each with its own position
    drips = np.zeros(N, np.float32)
    drip_az = np.zeros(N, np.float32)
    for t0 in dsp.poisson_times(r, 2.2):
        L = int(0.05 * SR); t = dsp.time_axis(L)
        f = r.uniform(1400.0, 3200.0) * (1 + 0.25 * dsp.smooth01(t, 0.0, 0.012))
        d = np.sin(dsp.TWO_PI * dsp.phase_from_freq(f)) * np.exp(-t / 0.011) * dsp.smooth01(t, 0, 0.0015)
        dsp.place(drips, d.astype(np.float32), t0, r.uniform(0.3, 1.0))
    drips_st = space.binaural(drips, r.uniform(-50.0, 50.0), r, er=True)
    # a trickle down a gutter off to one side
    trick = dsp.bp(dsp.white(r, n), 700.0, 2200.0, 2) * dsp.flutter(r, n, 13.0, 0.8) * np.clip(dsp.flutter(r, n, 2.5, 1.2) - 0.4, 0, None)
    trick = dsp.fold(trick); trick /= (np.std(trick) + 1e-9)
    trick_st = space.binaural(trick, -38.0, r, er=True)
    return ((bed_rain + drips_st * db(-44.0) + trick_st * db(-46.0)) * db(-6.0)).astype(np.float32)
