"""Layer 3 - machinery. The armour column idling and crawling across the lower band,
radial-engine bombers and a fighter vic crossing far behind the tower, the gull-wing
jet flight, the airship's engines, the surveillance drones, and a distant mechanical
air-raid siren on the far left bank.

Aircraft are rendered in *emission* time and heard through space.retarded_pass, so the
propagation delay (4-5 s at 1.5 km), the Doppler shift and the 1/r / air roll-off all
follow from the same flight paths as the picture (cfg dieselpunk.paths, the ones with a "sound" entry; drones:
the cfg drones entries with "sound": true, heard along their world start -> end segment).
"""
from __future__ import annotations

import math

import numpy as np

from . import dsp, space
from .dsp import SR, N, XF, db, TWO_PI


def _flight_paths(cfg):
    """The picture's flight paths (cfg dieselpunk.paths, in order) that are enabled (dieselpunk.flights)."""
    dp = (cfg or {}).get("dieselpunk", {}) or {}
    paths = dp.get("paths") or {}
    on = set(dp.get("flights", list(paths)))
    return [(k, p) for k, p in paths.items() if k in on]


# ------------------------------------------------------------------ armour
def tanks(r, cfg, scene):
    """Three tanks within earshot on the transverse avenue (~750 m): a 25-35 Hz diesel pulse with
    exhaust chuff, a resonant body, sporadic track squeal and a periodic sprocket clank."""
    n = N + XF
    t = dsp.time_axis(n)
    out = np.zeros((N, 2), np.float32)
    dist = 750.0
    fc_air = space.air_cutoff(dist)
    for i, (f_e, pan) in enumerate([(27.5, -0.45), (31.0, 0.05), (29.2, 0.5)]):
        wob = 1.0 + 0.04 * dsp.periodic_lfo(r, n, harmonics=6, lo_k=1 + i, slope=1.0) \
            + 0.012 * np.clip(dsp.lp(dsp.white(r, n), 1.5), -2, 2)
        ph = dsp.phase_from_freq(f_e * wob)
        pulses = dsp.pulse_train(ph, 0.06)
        chuff = dsp.lp(dsp.white(r, n), 600.0) * (0.25 + pulses) * 0.6
        body = dsp.tv_filter(pulses + chuff, 95.0 + 10 * i, 2.2, "low") * 1.6 \
            + dsp.tv_filter(pulses + chuff, 210.0 + 25 * i, 3.0, "band") * 0.5
        load = 0.75 + 0.25 * dsp.periodic_walk(r, n, knots=10 + i, smooth=2)
        eng = (body * load).astype(np.float32)
        eng = dsp.lp(eng, fc_air)
        eng /= (np.std(eng) + 1e-9)
        # track squeal: narrow noise bands that come and go
        sq = np.zeros(n, np.float32)
        sq_env = np.clip(dsp.periodic_walk(r, n, knots=30 + 4 * i, smooth=1) - 0.7, 0, 1) ** 1.5 * 3.5
        sq_env = dsp.lp(sq_env.astype(np.float32), 4.0)
        for fq in (r.uniform(1500, 2000), r.uniform(2300, 3000)):
            sq += dsp.tv_filter(dsp.white(r, n), fq * (1 + 0.08 * dsp.periodic_lfo(r, n, 8, 2)), 18.0, "band")
        sq = dsp.lp(sq * sq_env, fc_air)
        sq /= (np.std(sq) + 1e-9)
        # sprocket clank: a dull struck plate every 0.6-0.9 s with jitter, loop-periodic count
        clank = np.zeros(n, np.float32)
        period = 15.0 / round(15.0 / r.uniform(0.62, 0.9))
        for k in range(int(round(15.0 / period))):
            L = int(0.25 * SR)
            m = dsp.modal([r.uniform(180, 260), r.uniform(600, 820), r.uniform(1400, 1900)],
                          [0.12, 0.06, 0.03], [1.0, 0.5, 0.25], L, r, strike_ms=2.5)
            dsp.place(clank, m, k * period + r.normal(0, 0.02), r.uniform(0.5, 1.0))
        clank = dsp.lp(clank, fc_air)
        clank /= (np.abs(clank).max() + 1e-9)
        src = eng * db(-10.0) + sq * db(-33.0) + clank * db(-22.0)
        out += space.binaural(dsp.fold(src), pan * space.AZ_MAX_DEG, r, er=True) * db(-33.0)
    return out.astype(np.float32)


# ------------------------------------------------------------------ aircraft sources
def _radial_engine(te, r, rps, engines, cyl, seed_detune, close=False):
    """Radial-engine aircraft heard from the ground: crank + firing-pulse harmonics per engine
    (slightly detuned, so the engines beat), the propeller's blade-pass harmonics, and
    blade-pass-modulated slipstream noise."""
    n = len(te)
    out = np.zeros(n, np.float64)
    for e in range(engines):
        det = 1.0 + seed_detune[e]
        f_crank = rps * det * (1 + 0.003 * dsp.lp(dsp.white(r, n), 0.7))
        ph = dsp.phase_from_freq(f_crank)
        fire = dsp.pulse_train(ph * (cyl / 2.0), 0.03 if close else 0.045)                     # 4-stroke: cyl/2 firings per turn
        prop = dsp.harmonics(ph * 3.0, [1.0, 0.55, 0.32, 0.2, 0.12, 0.08, 0.05], r.uniform(0, TWO_PI, 7))
        wash = dsp.bp(dsp.white(r, n), 250.0, 1600.0) * (0.4 + 0.6 * dsp.pulse_train(ph * 3.0, 0.2))
        out += 1.0 * fire + 0.45 * prop + 0.07 * wash
    out = dsp.lp(out.astype(np.float32), 5000.0 if close else 2600.0)
    out *= dsp.flutter(r, n, 3.0, 0.15)
    return out / (np.std(out) + 1e-9)


def _jet(te, r):
    """Early jet: broadband turbulent exhaust (shaped noise, darker when receding is handled by the
    air filter) with a buried compressor whine at ~2.9 kHz."""
    n = len(te)
    rough = dsp.bp(dsp.white(r, n), 120.0, 2500.0) * dsp.flutter(r, n, 25.0, 0.5)
    low = dsp.lp(dsp.brown(r, n), 300.0) * 0.6
    whine_f = 2900.0 * (1 + 0.004 * dsp.lp(dsp.white(r, n), 2.0))
    whine = np.sin(TWO_PI * dsp.phase_from_freq(whine_f)) * 0.06 * dsp.flutter(r, n, 8.0, 0.3)
    out = (rough + low + whine).astype(np.float32)
    return out / (np.std(out) + 1e-9)


def aircraft(r, cfg, scene):
    """Every flight of FlightSystem that makes a noise, heard with delay and Doppler."""
    out = np.zeros((N, 2), np.float32)
    for name, path in _flight_paths(cfg):
        fl = path.get("sound")
        if not fl or path.get("closed"):
            continue
        (t0, sx0, sy0, d0), (t1, sx1, sy1, d1) = path["pts"]
        p0 = scene.screen_to_world(sx0, sy0, d0)
        p1 = scene.screen_to_world(sx1, sy1, d1)
        rr = np.random.default_rng(r.integers(0, 2 ** 31))
        if fl.get("jet"):
            clip, ta, pan = space.retarded_pass(scene, lambda te: _jet(te, rr), p0, p1, t0, t1, extend_s=5.0, ref_gain_m=500.0)
            gain = db(-33.0)
        else:
            det = rr.uniform(-0.008, 0.008, fl["engines"])
            clip, ta, pan = space.retarded_pass(scene, lambda te: _radial_engine(te, rr, path["rps"], fl["engines"], fl["cyl"], det),
                                                p0, p1, t0, t1, extend_s=3.5, ref_gain_m=500.0)
            gain = db(-35.0) * float(fl.get("gain", 1.0))
        # taper the extrapolated ends so nothing starts or stops abruptly
        L = len(clip)
        tap = dsp.smooth01(np.arange(L) / SR, 0.0, 2.5) * (1 - dsp.smooth01(np.arange(L) / SR, L / SR - 2.5, L / SR))
        az = np.clip(pan / 2.2 * 2.0, -1.2, 1.2) * space.AZ_MAX_DEG
        dsp.place(out, space.binaural(clip * tap * gain, az, rr, er=True, circular=False), ta)
    return out


def airship(r, cfg, scene):
    """The airship's engines (the first enabled closed path of cfg dieselpunk.paths; in the Paris scene over the
    Trocadero, 1.75 km away): a faint steady two-engine hum with a 4.8 Hz blade 'whop' (1.2 rps x 4 blades =
    18 turns per loop, so it is exactly periodic). No closed path, silence."""
    n = N + XF
    ships = [p for _, p in _flight_paths(cfg) if p.get("closed")]
    if not ships:
        return np.zeros((N, 2), np.float32)
    sx, sy, d = ships[0]["centre"]
    p = scene.screen_to_world(sx, sy, d)
    dist = float(np.linalg.norm(p - scene.cam))
    pan = dsp.sx_to_pan(sx)
    out = np.zeros(n, np.float64)
    for f_e, g in ((30.0, 1.0), (30.4, 0.9)):
        ph = dsp.phase_from_freq(np.full(n, f_e))
        out += g * (dsp.pulse_train(ph, 0.1) + 0.3 * dsp.lp(dsp.white(r, n), 400.0) * dsp.pulse_train(ph, 0.2))
    t = dsp.time_axis(n)
    whop = 0.75 + 0.25 * np.sin(TWO_PI * 4.8 * t)
    out = dsp.lp((out * whop).astype(np.float32), space.air_cutoff(dist))
    out /= (np.std(out) + 1e-9)
    st = dsp.pan2(out, pan) * db(-54.0)
    return dsp.fold(st).astype(np.float32)


def drones(r, cfg, scene):
    """Surveillance quadrotors: four slightly detuned rotors each (blade-pass ~200 Hz and its
    harmonics, a wobble as the controller trims them) plus rotor hiss, approaching from 8.4 s;
    drone B further and to the right, drone C nearer to the left. Both fade in the last second
    because the loop's first frames have no drones."""
    n = N
    t = dsp.time_axis(n)
    out = np.zeros((n, 2), np.float32)
    audible = [(k, v) for k, v in (cfg.get("drones", {}) or {}).items() if isinstance(v, dict) and v.get("sound")]
    for name, dr in audible:
        p0, p1, t0, t1 = dr["start"], dr["end"], dr["t0"], dr["t1"]
        p0 = np.array(p0, np.float64); p1 = np.array(p1, np.float64)
        u = np.clip((t - t0) / (t1 - t0), 0, 1)
        pos = p0[None, :] + (p1 - p0)[None, :] * u[:, None]
        rel = pos - scene.cam[None, :]
        dist = np.linalg.norm(rel, axis=1)
        ang = np.arctan2(rel[:, 1], rel[:, 0]) - scene.yaw
        ang = (ang + math.pi) % (2 * math.pi) - math.pi
        pan = np.clip((0.5 - 0.5 * np.tan(np.clip(ang, -1.2, 1.2)) / scene.tan_h - 0.5) * 2.2, -1, 1)
        base = r.uniform(185.0, 215.0)
        sig = np.zeros(n, np.float64)
        for k in range(4):
            slow = dsp.lp(dsp.white(r, n), r.uniform(0.4, 1.2)); slow /= (np.std(slow) + 1e-9)
            fast = dsp.lp(dsp.white(r, n), r.uniform(3.0, 7.0)); fast /= (np.std(fast) + 1e-9)
            wob = 1 + 0.05 * np.clip(slow, -2, 2) / 2 + 0.012 * np.clip(fast, -2, 2) / 2
            f = base * r.uniform(0.97, 1.03) * wob
            ph = dsp.phase_from_freq(f)
            sig += dsp.harmonics(ph, [1.0, 0.45, 0.25, 0.15, 0.09, 0.06], r.uniform(0, TWO_PI, 6)) * dsp.flutter(r, n, 9.0, 0.35)
        hiss = dsp.bp(dsp.white(r, n), 800.0, 5000.0) * 0.9 * dsp.flutter(r, n, 12.0, 0.4)
        sig = (sig / 4 + hiss).astype(np.float32)
        fc = np.array([space.air_cutoff(d) * 0.45 for d in dist[::2400]])
        fc = np.interp(np.arange(n), np.arange(0, n, 2400), fc)
        sig = dsp.tv_filter(sig, fc, 0.6, "low")        # fades are zero at both loop ends, so causal is fine
        sig /= (np.std(sig) + 1e-9)
        g = 500.0 / dist
        fade = dsp.smooth01(t, max(t0, 8.4), max(t0, 8.4) + 1.6) * (1 - dsp.smooth01(t, 14.1, 14.95))
        sig = (sig * g * fade).astype(np.float32)
        az = np.clip(pan / 2.2 * 2.0, -1.2, 1.2) * space.AZ_MAX_DEG
        out += space.binaural(sig, az, r, er=True)
    return (out * db(-45.0)).astype(np.float32)


def relay_click(r, cfg, scene):
    """Drone B's searchlight relay at 9.5 s: a tiny dry click, barely there."""
    out = np.zeros((N, 2), np.float32)
    L = int(0.05 * SR)
    m = dsp.modal([2100.0, 3400.0, 5200.0], [0.006, 0.004, 0.003], [1.0, 0.6, 0.3], L, r, strike_ms=0.6)
    m = dsp.hp(m, 900.0)
    m /= (np.abs(m).max() + 1e-9)
    dsp.place(out, dsp.pan2(m, 0.75), 9.5, db(-38.0))
    return out


# ------------------------------------------------------------------ air-raid siren
# Two full wails per 15 s loop. Cosine ease so pitch and pitch-velocity match at the
# bottom (the loop seam) and at the top of each glide.
SIREN_XYZ = (-690.6, 519.0, 28.0)     # far left bank, ~1.9 km, about -40 deg (rave is back-right)
SIREN_CYCLE = 7.5
SIREN_RISE = 4.5                       # fall is the remaining 3.0 s
SIREN_F_LO = 280.0
SIREN_F_HI = 560.0
SIREN_CENTS = 6.0                      # second rotor, a few cents sharp
SIREN_RMS_DB = -40.0                   # dry stem, before the city-reverb send


def _wail_hz(n, f_lo=SIREN_F_LO, f_hi=SIREN_F_HI):
    """280 -> 560 Hz over 4.5 s, back down in 3.0 s. Derivative is zero at both ends."""
    t = np.mod(dsp.time_axis(n), SIREN_CYCLE)
    fall = SIREN_CYCLE - SIREN_RISE
    rising = t <= SIREN_RISE
    u = np.empty(n, np.float64)
    u[rising] = 0.5 - 0.5 * np.cos(np.pi * t[rising] / SIREN_RISE)
    u[~rising] = 0.5 + 0.5 * np.cos(np.pi * (t[~rising] - SIREN_RISE) / fall)
    return f_lo + (f_hi - f_lo) * u


def _integer_cycles(f):
    """Scale a loop-length frequency track so it holds an integer number of cycles.
    The wail is already an integer to a fraction of a cycle; this removes the residual
    so the waveform value and slope agree across the seam."""
    f = np.asarray(f, np.float64).copy()
    target = max(1, int(round(float(np.sum(f) / SR))))
    f *= (target * SR) / np.sum(f)
    f += (target * SR - np.sum(f)) / len(f)
    return f


def air_raid_siren(r, cfg, scene, duck_env=None):
    """Classic rotor air-raid siren, heard from the far left bank.

    One octave glide (280 -> 560 Hz), 4.5 s up and 3.0 s down, twice per loop. Four
    harmonics falling off, a few-hertz rotor flutter (exact multiples of 1/15 Hz) and a
    second siren 6 cents sharp so the pair beats like two rotors over the city. Air
    absorption low-passes it; the caller puts it through the city reverb. Returned mono
    is the pre-duck, peak-normalised wail for a tempo-synced dub send. The stereo stem
    ducks up to about -13 dB under thunder and the blast, deeper than the rave.
    """
    n = N
    dist, sx = scene.rel(*SIREN_XYZ)
    az = space.azimuth_deg(sx)
    fc_air = float(min(space.air_cutoff(dist) * 0.85, 1500.0))
    t = dsp.time_axis(n)
    wob = 1.0 + 0.0018 * np.sin(TWO_PI * 3.2 * t + 0.4)          # 48 cycles / loop
    f1 = _integer_cycles(_wail_hz(n) * wob)
    f2 = _integer_cycles(_wail_hz(n) * wob * (2.0 ** (SIREN_CENTS / 1200.0)))
    amps = [1.0, 0.50, 0.24, 0.10]
    a = dsp.harmonics(dsp.phase_from_freq(f1), amps, [0.0, 0.35, 0.9, 1.7])
    b = dsp.harmonics(dsp.phase_from_freq(f2), amps, [0.62, 1.1, 2.0, 0.4])
    fl_a = 1.0 + 0.12 * np.sin(TWO_PI * 4.8 * t) + 0.04 * np.sin(TWO_PI * 9.6 * t + 0.8)
    fl_b = 1.0 + 0.10 * np.sin(TWO_PI * 4.8 * t + 1.7) + 0.035 * np.sin(TWO_PI * 2.4 * t + 0.4)
    tone = (a * fl_a + 0.38 * b * fl_b).astype(np.float32)
    tone = dsp.circ(lambda v: dsp.lp(v, fc_air, 2), tone)
    # a little air through the ports, folded across the seam like the other beds
    nn = N + XF
    tt = dsp.time_axis(nn)
    fluff = (0.85 + 0.15 * np.sin(TWO_PI * 4.8 * tt)).astype(np.float32)
    noise = dsp.bp(dsp.white(r, nn), 320.0, 1400.0, 2) * fluff
    noise = dsp.fold(noise)
    noise = dsp.circ(lambda v: dsp.lp(v, fc_air, 1), noise)
    noise *= (np.std(tone) + 1e-9) / (np.std(noise) + 1e-9) * db(-22.0)
    mono = (tone + noise).astype(np.float32)
    breath = dsp.db(1.5 * dsp.periodic_lfo(r, n, harmonics=3, lo_k=1, slope=1.0))
    mono = (mono * breath).astype(np.float32)
    send = mono / (np.max(np.abs(mono)) + 1e-9)
    if duck_env is not None:
        mono = mono * (1.0 - 0.78 * np.clip(np.asarray(duck_env, np.float32), 0.0, 1.0))
    mono = mono / (np.max(np.abs(mono)) + 1e-9)
    dry = space.binaural(mono.astype(np.float32), az, r, er=True)
    rms = float(np.sqrt(np.mean(dry ** 2))) + 1e-12
    st = (dry * (db(SIREN_RMS_DB) / rms)).astype(np.float32)
    info = {
        "dist_m": float(dist), "sx": float(sx), "az_deg": float(az), "fc_hz": fc_air,
        "cycle_s": SIREN_CYCLE, "rise_s": SIREN_RISE, "fall_s": SIREN_CYCLE - SIREN_RISE,
        "f_lo": SIREN_F_LO, "f_hi": SIREN_F_HI, "cents": SIREN_CENTS,
        "pos": [float(v) for v in SIREN_XYZ],
    }
    return st, send.astype(np.float32), info


# ------------------------------------------------------------------ the hero fly-by
HERO_DEFAULT = {"start_s": 11.0, "end_s": 13.8, "closest_s": 12.4, "from_side": "left-top", "to_side": "right-bottom"}
_SIDES = {"left-top": (-0.30, 0.02, 330.0), "right-top": (1.30, 0.02, 330.0), "left-bottom": (-0.30, 0.75, 190.0),
          "right-bottom": (1.30, 0.75, 190.0), "left": (-0.30, 0.35, 260.0), "right": (1.30, 0.35, 260.0)}


def hero_cue(cfg, scene):
    """World path of the close bomber: (p0, p1, t0, t1, drop_open, drop_close, source).
    Priority: src.dieselpunk.hero_pass.HeroPass.path_spec(cfg) (the picture's own waypoints, each converted with the
    camera at its own time, as the renderer does) -> config `hero.pass` {start_s, end_s, closest_s,
    from_side, to_side} -> HERO_DEFAULT. The integrator can set the final numbers in the config."""
    from src.core.common import camera_state, look_matrices
    try:
        from src.dieselpunk.hero_pass import HeroPass
        P, bay = HeroPass.path_spec(cfg)
        pts = [(float(P["t0"]), *P["a"]), (float(P["t1"]), *P["b"])]
        src = "src/dieselpunk/hero_pass.py::HeroPass.path_spec (cfg hero_pass.path)"
    except Exception:
        hp = dict(HERO_DEFAULT); hp.update((cfg.get("hero", {}) or {}).get("pass", {}) or {})
        a = _SIDES.get(hp["from_side"], _SIDES["left-top"]); b = _SIDES.get(hp["to_side"], _SIDES["right-bottom"])
        pts = [(float(hp["start_s"]), *a), (float(hp["end_s"]), *b)]
        bay = (0.25, 0.20)
        src = "config hero.pass / defaults"
    world = []
    for (t, sx, sy, d) in pts:
        cs = camera_state(cfg, (t % 15.0) / 15.0)
        _, _, fwd, right, up = look_matrices(cs["pos"], cs["yaw"], cs["pitch"], cs["vfov"], scene.aspect, cs["near"], cs["far"])
        ty = math.tan(cs["vfov"] / 2); tx = ty * scene.aspect
        dv = fwd + right * ((sx * 2 - 1) * tx) + up * ((1 - sy * 2) * ty)
        world.append(np.asarray(cs["pos"]) + dv / np.linalg.norm(dv) * d)
    t0, t1 = pts[0][0], pts[1][0]
    return world[0], world[1], t0, t1, t0 + bay[0], t1 - bay[1], src


def hero_pass(r, cfg, scene):
    """ONE close radial-engine fly-by per loop (the leaflet bomber): two detuned engines with a sharp exhaust
    pulse, the propeller beat, heard with propagation delay and strong Doppler at ~200 m, spatialised with
    the moving azimuth; plus the paper flutter of the leaflets as the drop tumbles past the camera."""
    p0, p1, t0, t1, d_open, d_close, src = hero_cue(cfg, scene)
    rr = np.random.default_rng(r.integers(0, 2 ** 31))
    det = rr.uniform(-0.02, 0.02, 2)
    clip, ta, pan = space.retarded_pass(scene, lambda te: _radial_engine(te, rr, 15.0, 2, 9, det, close=True),
                                        p0, p1, t0, t1, extend_s=2.2, ref_gain_m=400.0)
    L = len(clip)
    # approach / recede shaping: the exhaust is directional and the airframe wash grows with proximity,
    # so the fly-by swells into the closest point and falls away faster than 1/r alone
    tl = np.arange(L) / SR
    tap = dsp.smooth01(tl, 0.0, 2.6) * (1 - dsp.smooth01(tl, L / SR - 2.6, L / SR))
    clip = clip * tap ** 1.5
    clip /= (np.abs(clip).max() + 1e-9)
    az = np.clip(pan / 2.2 * 2.0, -1.2, 1.2) * space.AZ_MAX_DEG
    out = np.zeros((N, 2), np.float32)
    dsp.place(out, space.binaural(clip, az, rr, er=True, circular=False), ta, db(-10.0))
    # leaflets: a brief paper-flutter hiss near the camera while the drop tumbles past (fast AM on band noise,
    # a few individual flaps), drifting from the aircraft's side towards the centre
    Lf = int((d_close - d_open + 2.2) * SR); tf = dsp.time_axis(Lf)
    flut = dsp.bp(dsp.white(rr, Lf), 1500.0, 6500.0) * (0.3 + 0.7 * np.clip(dsp.flutter(rr, Lf, 28.0, 1.0) - 0.5, 0, None))
    flut *= dsp.flutter(rr, Lf, 1.5, 0.6) * dsp.smooth01(tf, 0.0, 0.8) * (1 - dsp.smooth01(tf, Lf / SR - 1.2, Lf / SR))
    flaps = np.zeros(Lf, np.float32)
    for tt in dsp.poisson_times(rr, 3.0, Lf / SR):
        Lp = int(0.03 * SR)
        dsp.place(flaps, dsp.bp(rr.standard_normal(Lp).astype(np.float32), 800.0, 4000.0) * np.exp(-np.arange(Lp) / (Lp * 0.3)), tt, rr.uniform(0.3, 1.0))
    paper = (flut + flaps * 0.6).astype(np.float32); paper /= (np.abs(paper).max() + 1e-9)
    i_az = int(np.clip((d_open + 0.6 - ta) * SR, 0, L - 1))
    az_p = np.linspace(float(az[i_az]), -10.0, Lf)
    dsp.place(out, space.binaural(paper, az_p, rr, er=True, circular=False), d_open + 0.6, db(-30.0))
    return out, {"source": src, "t0": t0, "t1": t1, "heard_from": ta, "heard_len": L / SR}
