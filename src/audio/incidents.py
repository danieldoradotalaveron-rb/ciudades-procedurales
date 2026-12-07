"""Layer 4 - events. Tear-gas launches and canisters, Molotov impacts, the water cannon,
the flare, the mains hum that the blackout kills, the explosion heard 4.5 s after its
flash, the glass and alarms that follow.

Heard times = picture time + distance / 340 m/s (the constant src.events uses for the
shock wave). The street fronts are ~2 s away, the flare launch 2.8 s, the explosion
4.47 s, so the big flash at 8.6 s is silent and the blast lands at ~13.07 s; its long
tail wraps through the loop seam into the opening seconds.
"""
from __future__ import annotations

import math

import numpy as np

from src.timeline import timeline
from src import events
from src.events import GAS_TIMES, MOLOTOV_TIMES
from . import dsp, space
from .dsp import SR, N, XF, db, TWO_PI
from .human import front_geo

GAS_ALL = tuple(GAS_TIMES) + (13.0,)             # the press layer adds a fourth canister at 13.0 s
GAS_FLIGHT_S = 1.6                               # launch precedes the canister landing by this much
MOLOTOV_FLIGHT_S = 1.45                          # src.crowds.clash: tf


def blast_arrival(scene):
    d = float(np.linalg.norm(np.array([events.EXPLOSION_POS[0], events.EXPLOSION_POS[1], 12.0]) - scene.cam))
    return events.EXPLOSION_T + d / dsp.C_SOUND, d


# ------------------------------------------------------------------ street-level incidents
def tear_gas(r, cfg, scene):
    """Launcher thump (soft tube resonance, 40 mm) heard ~0.4 s after the canister is seen landing
    (launch 1.6 s earlier, 2 s of travel), then the canister's hiss drifting for a few seconds."""
    geo = front_geo(scene, cfg)
    out = np.zeros((N, 2), np.float32)
    for k, tg in enumerate(GAS_ALL):
        fid = k % 3
        dist, pan, dl = geo[fid]
        t_thump = tg - GAS_FLIGHT_S + dl
        L = int(0.5 * SR)
        t = dsp.time_axis(L)
        tube = np.sin(TWO_PI * dsp.phase_from_freq(118.0 + 60.0 * np.exp(-t / 0.03))) * np.exp(-t / 0.09)
        puff = dsp.lp(dsp.white(r, L), 420.0) * np.exp(-t / 0.07)
        thump = dsp.lp((tube * 0.8 + puff * 0.9).astype(np.float32), space.air_cutoff(dist)) * dsp.smooth01(t, 0, 0.004)
        thump /= (np.abs(thump).max() + 1e-9)
        dsp.place(out, dsp.pan2(thump, pan), t_thump, db(-19.0) * r.uniform(0.8, 1.0))
        # canister hiss: 2.5-3.5 s, a slow boil with a little crackle
        Lh = int(r.uniform(1.8, 2.6) * SR)
        th = dsp.time_axis(Lh)
        hiss = dsp.bp(dsp.white(r, Lh), 1200.0, 5000.0) * dsp.flutter(r, Lh, 14.0, 0.5)
        hiss *= dsp.smooth01(th, 0.0, 0.25) * (1 - dsp.smooth01(th, Lh / SR - 1.2, Lh / SR))
        hiss = dsp.lp(hiss, space.air_cutoff(dist))
        hiss /= (np.std(hiss) + 1e-9)
        dsp.place(out, dsp.pan2(hiss, pan + r.uniform(-0.15, 0.15)), tg + dl, db(-43.0))
    return out


def molotovs(r, cfg, scene):
    """Molotov impacts: the bottle's glass (a few tiny bright grains) and the whoomp of the petrol
    catching - a fast low-passed burst that opens and dies in half a second."""
    geo = front_geo(scene, cfg)
    out = np.zeros((N, 2), np.float32)
    for t_throw, fid in MOLOTOV_TIMES:
        dist, pan, dl = geo[fid]
        t_hit = t_throw + MOLOTOV_FLIGHT_S + dl
        L = int(1.2 * SR)
        t = dsp.time_axis(L)
        fc = 900.0 * np.exp(-t / 0.25) + 180.0
        wh = dsp.tv_filter(dsp.white(r, L), fc, 0.8, "low") * dsp.flutter(r, L, 20.0, 0.4)
        wh *= dsp.smooth01(t, 0.0, 0.035) * np.exp(-t / 0.32)
        wh = dsp.lp(wh, space.air_cutoff(dist))
        wh /= (np.abs(wh).max() + 1e-9)
        glass = np.zeros(L, np.float32)
        for _ in range(r.integers(4, 9)):
            Lg = int(r.uniform(0.02, 0.06) * SR)
            g = dsp.modal([r.uniform(2800, 5200), r.uniform(5500, 7500)], [0.012, 0.008], [1.0, 0.5], Lg, r, 0.5)
            dsp.place(glass, g, r.uniform(0.0, 0.05), r.uniform(0.3, 1.0))
        glass = dsp.lp(glass, space.air_cutoff(dist))
        glass /= (np.abs(glass).max() + 1e-9)
        src = wh + glass * 0.35
        dsp.place(out, dsp.pan2(src, pan + r.uniform(-0.1, 0.1)), t_hit, db(-14.0) * r.uniform(0.8, 1.0))
    return out


def water_cannon(r, cfg, scene):
    """Water cannon at the statue (seen 5-9 s, heard 7-11 s): pump rumble, jet hiss and the
    irregular spatter of water on cobbles, 650 m away."""
    geo = front_geo(scene, cfg)
    dist, pan, dl = geo[0]
    pan -= 0.3                                             # the statue sits left of the centre front
    L = int(5.0 * SR)
    t = dsp.time_axis(L)
    env = dsp.smooth01(t, 0.0, 0.9) * (1 - dsp.smooth01(t, 3.6, 4.8))
    pump = dsp.lp(dsp.brown(r, L), 90.0) * dsp.flutter(r, L, 6.0, 0.3)
    jet = dsp.bp(dsp.white(r, L), 400.0, 5000.0) * dsp.flutter(r, L, 11.0, 0.45)
    spat = dsp.bp(dsp.white(r, L), 900.0, 4000.0) * np.clip(dsp.flutter(r, L, 30.0, 1.0) - 0.9, 0, None) * 2
    src = (0.5 * pump + jet + 0.6 * spat).astype(np.float32) * env
    src = dsp.lp(src, space.air_cutoff(dist))
    src /= (np.std(src[int(1.5 * SR):int(3.5 * SR)]) + 1e-9)
    out = np.zeros((N, 2), np.float32)
    dsp.place(out, space.binaural(src, pan * space.AZ_MAX_DEG, r, er=True, circular=False), 5.0 + dl, db(-38.0))
    return out


def flare(r, cfg, scene):
    """Flare: the launch thump (seen 3.0 s, heard 5.8 s), the candle ejecting at the top of the
    climb (a small pop, heard 7.2 s) and the faint hiss of the magnesium while it drifts. Silent without a flare."""
    if timeline(cfg).first("flare") is None:
        return np.zeros((N, 2), np.float32)
    dist, sx = scene.rel(float(events.FLARE_LAUNCH[0]), float(events.FLARE_LAUNCH[1]), 90.0)
    pan = dsp.sx_to_pan(sx); dl = dist / dsp.C_SOUND
    out = np.zeros((N, 2), np.float32)
    L = int(0.3 * SR); t = dsp.time_axis(L)
    pop = dsp.lp(dsp.white(r, L), 1500.0) * np.exp(-t / 0.03) * dsp.smooth01(t, 0, 0.002)
    pop = dsp.lp(pop, space.air_cutoff(dist)); pop /= (np.abs(pop).max() + 1e-9)
    dsp.place(out, dsp.pan2(pop, pan), events.FLARE_T0 + dl, db(-23.0))
    pop2 = dsp.lp(dsp.white(r, L), 2500.0) * np.exp(-t / 0.02) * dsp.smooth01(t, 0, 0.002)
    pop2 = dsp.lp(pop2, space.air_cutoff(dist)); pop2 /= (np.abs(pop2).max() + 1e-9)
    dsp.place(out, dsp.pan2(pop2, pan), events.FLARE_T0 + events.FLARE_RISE + dl, db(-26.0))
    Lh = int((events.FLARE_END - events.FLARE_T0) * SR); th = dsp.time_axis(Lh)
    hiss = dsp.bp(dsp.white(r, Lh), 2000.0, 6000.0) * dsp.flutter(r, Lh, 18.0, 0.5)
    hiss *= dsp.smooth01(th, 0.0, 0.5) * (1 - dsp.smooth01(th, Lh / SR - 1.2, Lh / SR))
    hiss = dsp.lp(hiss, space.air_cutoff(dist)); hiss /= (np.std(hiss) + 1e-9)
    dsp.place(out, dsp.pan2(hiss, pan), events.FLARE_T0 + dl, db(-46.0))
    return out


# ------------------------------------------------------------------ the grid
def mains_hum(r, cfg, scene):
    """The electrical layer: a quiet 50 Hz transformer hum (100 Hz dominant, with harmonics) spread
    across the city. 5.6-7.0 s the blackout wave takes it away district by district (level and
    width recede, relays trip), it dies at 7.0 s with the tower; a third of it comes back at 8.6 s
    (events.blackout), and full power returns across the seam with a 0.8 s rise."""
    n = N
    t = dsp.time_axis(n)
    freqs = [(50.0, 0.35), (100.0, 1.0), (150.0, 0.45), (200.0, 0.3), (250.0, 0.2), (300.0, 0.12)]
    hum_l = np.zeros(n, np.float64); hum_r = np.zeros(n, np.float64)
    for f, a in freqs:
        wob = 1 + 0.0006 * np.sin(TWO_PI * (1.0 / 15.0) * 3 * t)
        hum_l += a * np.sin(TWO_PI * f * wob * t + r.uniform(0, TWO_PI))
        hum_r += a * np.sin(TWO_PI * f * wob * t + r.uniform(0, TWO_PI))
    rough = dsp.lp(dsp.white(r, n), 20.0, 2); rough = 1 + 0.08 * rough / (np.std(rough) + 1e-9)
    hum_l *= rough; hum_r *= np.roll(rough, 9001)
    # blackout: the wave closes from 3.2 km to the tower - far districts (wide, reverberant) go first
    wave = timeline(cfg).first("blackout_wave")
    if wave is None:                                       # no blackout: the hum just runs, steady, all loop
        st = np.stack([hum_l, hum_r], axis=1).astype(np.float32)
        st /= (np.std(st[int(1 * SR):int(5 * SR)]) + 1e-9)
        return st * db(-41.0)
    w0, w1, wd, ret = wave["t_s"], wave["end_s"], wave["dur_s"], wave["return_s"]
    u = dsp.smooth01(t, w0, w1)
    level = (1.0 - u) ** 1.6
    width = 1.0 - 0.8 * u
    mid = (hum_l + hum_r) * 0.5; side = (hum_l - hum_r) * 0.5
    L = (mid + side * width); R = (mid - side * width)
    on = level * (t < w1)
    # partial return at 8.6 s (a third of the windows), stuttering in like the tower lights
    back = 0.33 * dsp.smooth01(t, ret, ret + 0.15) * np.where((t > ret) & (t < ret + 0.6), (np.floor(t * 11) % 3 != 0), 1.0)
    # full power over the seam: ramps up in the first 0.8 s of the loop
    rise = dsp.smooth01(t, 0.0, 0.8)
    gate = np.where(t < w0, 0.33 + 0.67 * rise, on) + back
    L *= gate; R *= gate
    st = np.stack([L, R], axis=1).astype(np.float32)
    st /= (np.std(st[int(1 * SR):int(5 * SR)]) + 1e-9)
    st *= db(-41.0)
    # relay / transformer trips during the wave: dull thuds scattered around the stereo field
    trips = np.zeros((n, 2), np.float32)
    for k in range(9):
        tt = w0 + wd * (k + r.uniform(0.1, 0.9)) / 9.0
        Lk = int(0.5 * SR); tk = dsp.time_axis(Lk)
        th = dsp.lp(dsp.white(r, Lk), 180.0 - 8 * k) * np.exp(-tk / 0.12) * dsp.smooth01(tk, 0, 0.005)
        th /= (np.abs(th).max() + 1e-9)
        dsp.place(trips, dsp.pan2(th, r.uniform(-0.9, 0.9) * (1 - 0.6 * k / 9)), tt, db(-40.0) * (1 - 0.5 * k / 9))
    # the last one at 7.0 s: the tower's own feed drops - a soft deep thud and then nothing
    Lk = int(1.0 * SR); tk = dsp.time_axis(Lk)
    th = dsp.lp(dsp.white(r, Lk), 110.0) * np.exp(-tk / 0.25) * dsp.smooth01(tk, 0, 0.006)
    th /= (np.abs(th).max() + 1e-9)
    dsp.place(trips, dsp.pan2(th, 0.0), w1, db(-33.0))
    return st + trips


# ------------------------------------------------------------------ lightning and thunder
def lightning_events(cfg, scene):
    """The strikes as the picture has them (src.weather.lightning.Lightning, from cfg weather.lightning.strikes; none
    if it cannot be built): dicts with t_seen, kind, distance, azimuth and the thunder's arrival t_seen + d / 340."""
    out = []
    try:
        from src.weather.lightning import Lightning
        evs = [(e["name"], e["t_frame"], e["dist"], e["xy"], e["kind"], e["main"]) for e in Lightning(cfg).events]
    except Exception:
        return out
    for name, t, d, xy, kind, main in evs:
        d3 = float(np.hypot(d, 600.0 - scene.cam[2]))            # the channel base sits at ~600 m
        dist, sx = scene.rel(float(xy[0]), float(xy[1]), 400.0)
        out.append({"name": name, "t_seen": float(t), "kind": kind, "main": main, "dist": d3, "az": space.azimuth_deg(sx),
                    "t_heard": float(t) + d3 / dsp.C_SOUND})
    return out


def _thunder_clip(r, dist, kind, L_s):
    """One thunder: a tearing onset (dense grains sweeping down in pitch) and a long rolling body made of
    overlapping humps, everything darkened by 3-6 km of air. Mono, normalised to peak 1."""
    L = int(L_s * SR); t = dsp.time_axis(L)
    fc_air = space.air_cutoff(dist)
    # tear: 0.9 s of dense grains, bright -> dark
    tear = np.zeros(L, np.float32)
    if kind == "strike":
        for t0 in np.sort(r.uniform(0.0, 0.9, 520)):
            Lg = int(r.uniform(0.002, 0.012) * SR)
            g = r.standard_normal(Lg).astype(np.float32) * np.exp(-np.arange(Lg) / (Lg * 0.3))
            dsp.place(tear, g, t0, (1.0 - 0.6 * t0 / 0.9) * r.uniform(0.4, 1.0))
        tear = dsp.tv_filter(tear, 1800.0 * np.exp(-t / 0.35) + 180.0, 0.8, "low")
        tear *= dsp.smooth01(t, 0.0, 0.12) * (1 - dsp.smooth01(t, 0.6, 1.2))
        tear /= (np.std(tear[:int(0.5 * SR)]) + 1e-9)
    # roll: brown noise under a train of humps, each a facade / cloud return, decaying overall
    humps = np.zeros(L)
    n_h = int(r.integers(6, 10))
    for k in range(n_h):
        c = r.uniform(0.2, L_s * 0.75) if k else r.uniform(0.15, 0.5)
        w = r.uniform(0.5, 1.8)
        humps += np.exp(-0.5 * ((t - c) / (w / 2.355)) ** 2) * r.uniform(0.5, 1.0) * math.exp(-c / (L_s * 0.45))
    humps /= (humps.max() + 1e-9)
    body = dsp.lp(dsp.brown(r, L), 160.0, 2) * dsp.flutter(r, L, 11.0, 0.55) * dsp.flutter(r, L, 1.7, 0.4)
    body = body / (np.std(body) + 1e-9) * humps * dsp.smooth01(t, 0.0, 0.08) * (1 - dsp.smooth01(t, L_s - 1.5, L_s))
    mid = dsp.bp(dsp.white(r, L), 120.0, 700.0) * dsp.flutter(r, L, 16.0, 0.7) * humps ** 1.5 * 0.5
    out = (0.9 * tear + 1.0 * body + 0.35 * mid).astype(np.float32)
    out = dsp.lp(out, fc_air)
    return out / (np.abs(out).max() + 1e-9)


def thunder(r, cfg, scene):
    """Thunder for every lightning event, arriving at t_seen + d / 340 (strike A seen 4.47 s -> 13.9 s; strike B
    seen 11.87 s -> 25.7 s, i.e. 10.7 s in the loop; the 13.6 s flicker -> a very low mumble at 0.07 s).
    Long tearing rolls rather than booms, given the city's long IR for the echoes. Returns (stereo, onsets)."""
    out = np.zeros((N, 2), np.float32)
    onsets = []
    ir = space.blast_ir(np.random.default_rng(r.integers(0, 2 ** 31)), length_s=6.0)
    for ev in lightning_events(cfg, scene):
        strike = ev["kind"] == "strike"
        L_s = 6.5 if ev["main"] else (7.0 if strike else 3.0)
        clip = _thunder_clip(r, ev["dist"], ev["kind"], L_s)
        lvl = db(-6.0) if ev["main"] else (db(-10.0) if strike else db(-26.0))
        st = space.binaural(clip, ev["az"], r, er=True, circular=False)
        send = np.zeros((N, 2), np.float32)
        dsp.place(send, st, ev["t_heard"], lvl)
        wet = dsp.circ_conv(send, ir)
        wet = dsp.circ(lambda v: dsp.lp(v, 900.0), wet)
        wet *= db(-9.0) * lvl / (np.abs(wet).max() + 1e-9)
        out += send + wet
        if strike:
            onsets.append(ev["t_heard"] % 15.0)
    return out, onsets


def duck_envelope(onsets, attack=0.06, hold=0.35, release=0.55):
    """Side-chain envelope 0..1 on the loop: fast attack at each onset, short hold, exponential release
    (~1.5 s in all); onsets wrap."""
    t = dsp.time_axis(N)
    env = np.zeros(N)
    for t0 in onsets:
        for shift in (0.0, 15.0):          # let the release wrap through the seam
            x = t - (t0 - shift)
            e = np.where(x < 0, 0.0, np.where(x < attack, x / attack, np.where(x < attack + hold, 1.0, np.exp(-(x - attack - hold) / release))))
            env = np.maximum(env, e)
    return env.astype(np.float32)


def rain_swell(cfg, scene):
    """Rain gain multiplier (loop-periodic): a brief swell after each strike is seen, a smaller one when its
    thunder arrives."""
    t = dsp.time_axis(N)
    g = np.ones(N)
    for ev in lightning_events(cfg, scene):
        if ev["kind"] != "strike":
            continue
        for t0, amt in ((ev["t_seen"], 0.45), (ev["t_heard"] % 15.0, 0.25)):
            for shift in (0.0, 15.0):
                x = t - (t0 - shift)
                g += amt * dsp.smooth01(x, 0.0, 0.6) * (1 - dsp.smooth01(x, 1.6, 3.6)) * (x >= 0)
    return g.astype(np.float32)


# ------------------------------------------------------------------ the explosion
def explosion(r, cfg, scene):
    """The 8.6 s detonation heard 4.47 s later: a deep sub thump, a soft-fronted boom (the shock has
    become a pressure wave over 1.5 km), rumble, then the whole city answering - echo clusters
    off facades and a long low tail from blast_ir that rolls past the seam into the opening.
    Returns (dry stereo, wet stereo already convolved, arrival time)."""
    t_b, dist = blast_arrival(scene)
    pan = scene.pan(float(events.EXPLOSION_POS[0]), float(events.EXPLOSION_POS[1]), 12.0)
    L = int(3.0 * SR)
    t = dsp.time_axis(L)
    sub = np.sin(TWO_PI * dsp.phase_from_freq(24.0 + 38.0 * np.exp(-t / 0.22))) * np.exp(-t / 0.5) * dsp.smooth01(t, 0, 0.012)
    boom_fc = 220.0 + 700.0 * np.exp(-t / 0.35)
    boom = dsp.tv_filter(dsp.white(r, L), boom_fc, 0.9, "low") * dsp.smooth01(t, 0, 0.006) * np.exp(-t / 0.45)
    boom /= (np.std(boom[:int(0.2 * SR)]) + 1e-9)
    crack = dsp.bp(dsp.white(r, L), 600.0, 2500.0) * np.exp(-t / 0.045) * dsp.smooth01(t, 0, 0.003)
    crack /= (np.abs(crack).max() + 1e-9)
    rumble = dsp.lp(dsp.brown(r, L), 110.0) * dsp.smooth01(t, 0.0, 0.12) * np.exp(-t / 0.8) * dsp.flutter(r, L, 7.0, 0.5)
    rumble /= (np.std(rumble[int(0.2 * SR):int(0.6 * SR)]) + 1e-9)
    direct = (1.0 * sub + 0.6 * boom + 0.1 * crack + 0.2 * rumble).astype(np.float32)
    direct = dsp.lp(direct, space.air_cutoff(dist) * 1.3)
    direct /= (np.abs(direct).max() + 1e-9)
    dry = np.zeros((N, 2), np.float32)
    dsp.place(dry, dsp.pan2(direct, pan), t_b, db(6.0))
    # the city's answer: convolve the boom with the long IR (circular -> the tail wraps). Scaled so
    # the loudest 100 ms of the roll sits 7 dB under the loudest 100 ms of the direct blast.
    send = np.zeros((N, 2), np.float32)
    dsp.place(send, dsp.pan2(direct[:int(1.2 * SR)], pan * 0.6), t_b, 1.0)
    ir = space.blast_ir(np.random.default_rng(r.integers(0, 2 ** 31)))
    wet = dsp.circ_conv(send, ir)
    wet = dsp.circ(lambda v: dsp.lp(v, 1800.0), wet)
    w = int(0.1 * SR)
    e_dry = np.sqrt(np.convolve(np.mean(dry ** 2, axis=1), np.ones(w) / w, mode="same")).max()
    e_wet = np.sqrt(np.convolve(np.mean(wet ** 2, axis=1), np.ones(w) / w, mode="same")).max()
    wet *= e_dry / (e_wet + 1e-12) * db(-11.0)
    return dry, wet, t_b


def aftermath(r, cfg, scene, t_b):
    """After the blast: far glass coming down (0.6-2.8 s later), one car alarm on the right bank and
    one distant siren wandering across the far left with a little Doppler. Both are low-passed by
    the distance and wrap through the seam, so the opening seconds already carry the aftermath."""
    out = np.zeros((N, 2), np.float32)
    pan_x = scene.pan(float(events.EXPLOSION_POS[0]), float(events.EXPLOSION_POS[1]), 12.0)
    dist_x = blast_arrival(scene)[1]
    # glass: sparse bright modal grains, each a small pane ringing, through the air filter
    for _ in range(26):
        Lg = int(r.uniform(0.04, 0.14) * SR)
        f1 = r.uniform(2400, 5600)
        g = dsp.modal([f1, f1 * r.uniform(1.4, 1.9), f1 * r.uniform(2.1, 2.7)],
                      [r.uniform(0.02, 0.06), 0.02, 0.012], [1.0, 0.5, 0.25], Lg, r, 0.4)
        g = dsp.lp(g, space.air_cutoff(dist_x) * 1.4); g /= (np.abs(g).max() + 1e-9)
        dsp.place(out, dsp.pan2(g, pan_x + r.uniform(-0.45, 0.2)), t_b + 0.6 + r.exponential(0.7), db(-32.0) * r.uniform(0.3, 1.0))
    # car alarm: a two-tone horn cycling every 0.55 s for ~6 s, 1.3 km away on the right bank
    La = int(6.2 * SR); ta = dsp.time_axis(La)
    cyc = (np.floor(ta / 0.55) % 2).astype(np.float64)
    f = np.where(cyc > 0, 640.0, 820.0) * (1 + 0.002 * np.sin(TWO_PI * 5.3 * ta))
    ph = dsp.phase_from_freq(f)
    horn = dsp.harmonics(ph, [1.0, 0.55, 0.35, 0.22, 0.15, 0.1, 0.07])
    horn *= dsp.smooth01(ta, 0, 0.02) * (1 - dsp.smooth01(ta, 5.0, 6.1))
    horn = dsp.lp(horn, 1400.0) * dsp.flutter(r, La, 4.0, 0.2)
    horn /= (np.abs(horn).max() + 1e-9)
    dsp.place(out, dsp.pan2(horn, 0.72), t_b + 1.3, db(-36.0))
    # a far siren (wail 480-1050 Hz over 3.2 s cycles) on a vehicle moving slowly far left,
    # heard from 2.0 s after the blast for ~7 s (so it is still there across the seam)
    Ls = int(7.0 * SR); ts = dsp.time_axis(Ls)
    sweep = 0.5 - 0.5 * np.cos(TWO_PI * ts / 3.2)
    fs = (480.0 + 570.0 * sweep ** 1.3) * (1.0 + 0.03 * (1 - ts / 7.0))      # mild Doppler as it recedes
    ph = dsp.phase_from_freq(fs)
    sir = dsp.harmonics(ph, [1.0, 0.4, 0.2, 0.1, 0.05])
    sir *= dsp.smooth01(ts, 0, 0.8) * (1 - dsp.smooth01(ts, 5.4, 7.0))
    sir = dsp.lp(sir, 1200.0) * dsp.flutter(r, Ls, 3.0, 0.25)
    sir /= (np.abs(sir).max() + 1e-9)
    pan_s = np.linspace(-0.55, -0.9, Ls).astype(np.float32)
    space.place_panned(out, sir * db(-38.0), t_b + 2.0, pan_s)
    return out
