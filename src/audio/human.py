"""Layer 2 - people, far away. A crowd that is a texture rather than voices (granular
clouds of formant-coloured noise), surges at the clashes, sporadic shouts and whistles,
the odd shield / barricade clang, dogs across the river, and the rave's kick drum
muffled by 620 m of night air.

Street-level sound reaches the camera ~2 s after the picture shows it (fronts at
635-680 m); the heard times below include that delay.
"""
from __future__ import annotations

import math

import numpy as np

from src.events import GAS_TIMES, CHARGE_TIMES, MOLOTOV_TIMES
from src.crowds.flow import arena_frame, front_specs
from . import dsp, space
from .dsp import SR, N, XF, db, TWO_PI


def front_geo(scene, cfg):
    """{front id: (distance m, pan, travel delay s)} of the police lines in scene.json crowds.fronts (the same
    fronts src.crowds.agents builds, in the crowds.arena frame)."""
    specs = front_specs(cfg)
    A = arena_frame(cfg, "fronts") if specs else None
    geo = {}
    for fid, (s, l, _) in enumerate(specs):
        x, y = A.to_world(s, l)
        d, sx = scene.rel(float(x), float(y), 6.0)
        geo[fid] = (d, dsp.sx_to_pan(sx), d / dsp.C_SOUND)
    return geo


# ------------------------------------------------------------------ formant sources
def _formant_bank(r, count=18, seconds=3.0, voiced=False):
    """Pre-rendered 'voice-like' streams: noise (or a buzz) through three formant resonators with
    a syllabic amplitude wobble. Never intelligible: no articulation, no pitch contour."""
    n = int(seconds * SR)
    bank = []
    for _ in range(count):
        if voiced:
            f0 = r.uniform(150.0, 320.0)
            ph = dsp.phase_from_freq(np.full(n, f0) * (1 + 0.01 * dsp.lp(dsp.white(r, n), 6.0)))
            src = dsp.pulse_train(ph, 0.12) * 0.7 + dsp.white(r, n) * 0.3
        else:
            src = dsp.white(r, n)
        F = (r.uniform(260, 1050), r.uniform(900, 2100), r.uniform(2200, 3400))
        Q = (r.uniform(6, 11), r.uniform(7, 12), r.uniform(8, 14))
        A = (1.0, r.uniform(0.35, 0.7), r.uniform(0.12, 0.3))
        y = sum(a * dsp.resonate(src, f, q) for f, q, a in zip(F, Q, A))
        syl = dsp.lp(dsp.white(r, n), r.uniform(2.5, 5.5), 2)
        syl = 0.55 + 0.45 * np.clip(syl / (np.std(syl) + 1e-9), -1, 1)
        y = (y * syl).astype(np.float32)
        bank.append(y / (np.std(y) + 1e-9))
    return bank


def crowd(r, cfg, scene):
    """Murmur cloud + chant swells + clash surges, per front, each coloured by its distance."""
    geo = front_geo(scene, cfg)
    n = N
    t = dsp.time_axis(n)
    bank = _formant_bank(r, 18, 3.0)
    out = np.zeros((n, 2), np.float32)
    # loop-periodic base density per front and surges at the (delayed) clashes
    for fid, (dist, pan, dl) in geo.items():
        base = 0.3 + 0.7 * dsp.periodic_walk(r, n, knots=14, smooth=2) ** 1.5
        surge = np.zeros(n, np.float64)
        for tc, f in CHARGE_TIMES:
            if f == fid:
                surge += 1.6 * dsp.smooth01(t, tc + dl - 0.6, tc + dl + 0.3) * (1 - dsp.smooth01(t, tc + dl + 1.2, tc + dl + 3.4))
        for k, tg in enumerate(GAS_TIMES):
            if k % len(geo) == fid:
                surge += 0.9 * dsp.smooth01(t, tg + dl, tg + dl + 0.4) * (1 - dsp.smooth01(t, tg + dl + 0.8, tg + dl + 2.6))
        dens = base * (1.0 + surge)
        # chant cadence during surges: a 1.35-1.6 Hz swell on the density, never a pitch
        cad = 0.5 + 0.5 * np.sin(TWO_PI * (1.35 + 0.08 * fid) * t + fid)
        dens = dens * (1.0 + 0.55 * np.clip(surge, 0, 1) * cad)
        cloud = dsp.grain_cloud(r, n, bank, rate_hz=140.0 * (1.0 if fid == 0 else 0.6), dur_range=(0.045, 0.16),
                                density=dens.astype(np.float32))
        cloud = dsp.circ(lambda v: dsp.lp(dsp.hp(v, 180.0), space.air_cutoff(dist), 2), cloud)
        cloud *= dsp.fold(dsp.flutter(r, N + XF, 1.2, 0.45))                 # waves, like surf
        cloud /= (np.std(cloud) + 1e-9)
        lvl = db(-39.0) * space.distance_gain(dist, 650.0) * (1.0 if fid == 0 else 0.75)
        # the near front is wide; the flanking fronts sit at their edges
        if fid == 0:
            cloud_b = dsp.grain_cloud(r, n, bank, rate_hz=90.0, dur_range=(0.05, 0.16), density=dens.astype(np.float32))
            cloud_b = dsp.circ(lambda v: dsp.lp(dsp.hp(v, 180.0), space.air_cutoff(dist), 2), cloud_b)
            cloud_b /= (np.std(cloud_b) + 1e-9)
            out += dsp.spread2(cloud, cloud_b, pan, width=0.55) * lvl
        else:
            out += dsp.pan2(cloud, pan) * lvl
    return out


def shouts_and_whistles(r, cfg, scene):
    """Sporadic distant shouts (short voiced formant bursts with a falling contour), a few pea
    whistles (narrow-band noise with a 30 Hz trill), none of them intelligible or musical."""
    geo = front_geo(scene, cfg)
    n = N
    out = np.zeros((n, 2), np.float32)
    vb = _formant_bank(r, 10, 1.2, voiced=True)
    # shouts cluster around the clashes, a few scattered elsewhere
    times = []
    for tc, f in CHARGE_TIMES:
        dl = geo[f][2]
        times += [(tc + dl + r.uniform(-0.4, 2.2), f) for _ in range(r.integers(3, 6))]
    for tg in GAS_TIMES:
        times += [(tg + 2.0 + r.uniform(0.2, 1.8), int(r.integers(0, len(geo)))) for _ in range(2)]
    times += [(r.uniform(0, 15), int(r.integers(0, len(geo)))) for _ in range(5)]
    for t0, fid in times:
        dist, pan, _ = geo[fid]
        L = int(r.uniform(0.18, 0.55) * SR)
        src = vb[r.integers(len(vb))]
        s0 = r.integers(0, len(src) - L - 1)
        g = src[s0:s0 + L] * dsp.env(L, 0.02, L / SR * 0.35, L / SR * 0.22)
        g = dsp.lp(g, space.air_cutoff(dist) * 0.8)
        g /= (np.abs(g).max() + 1e-9)
        dsp.place(out, dsp.pan2(g, pan + r.uniform(-0.25, 0.25)), t0, db(-26.0) * r.uniform(0.35, 1.0) * space.distance_gain(dist, 650.0))
    # pea whistles
    for k in range(4):
        t0 = r.uniform(0, 15); fid = int(r.integers(0, len(geo)))
        dist, pan, _ = geo[fid]
        L = int(r.uniform(0.35, 0.9) * SR)
        fw = r.uniform(2300.0, 3100.0)
        w = dsp.resonate(dsp.white(r, L), fw, 45.0)
        trill = 0.6 + 0.4 * np.sin(TWO_PI * r.uniform(26.0, 38.0) * dsp.time_axis(L))
        g = w * trill * dsp.env(L, 0.03, L / SR * 0.55, L / SR * 0.12)
        g = dsp.lp(g, space.air_cutoff(dist))
        g /= (np.abs(g).max() + 1e-9)
        dsp.place(out, dsp.pan2(g, pan + r.uniform(-0.2, 0.2)), t0, db(-34.0) * r.uniform(0.5, 1.0))
    return out


def clangs(r, cfg, scene):
    """A far metallic clang now and then: a struck inharmonic resonator (shield / barricade steel)."""
    geo = front_geo(scene, cfg)
    n = N
    out = np.zeros((n, 2), np.float32)
    for k in range(6):
        fid = int(r.integers(0, len(geo))); dist, pan, _ = geo[fid]
        base = r.uniform(300.0, 520.0)
        ratios = (1.0, 1.58, 2.31, 3.02, 3.94, 5.11)
        L = int(0.6 * SR)
        m = dsp.modal([base * q * r.uniform(0.98, 1.02) for q in ratios],
                      [r.uniform(0.07, 0.22) / (1 + 0.6 * i) for i in range(6)],
                      [1.0, 0.7, 0.5, 0.35, 0.22, 0.12], L, r, strike_ms=3.0,
                      phases=r.uniform(0, TWO_PI, 6))
        m = dsp.lp(m, space.air_cutoff(dist))
        m /= (np.abs(m).max() + 1e-9)
        dsp.place(out, dsp.pan2(m, pan + r.uniform(-0.3, 0.3)), r.uniform(0, 15), db(-27.0) * r.uniform(0.4, 1.0))
    return out


def dog_bark(r, dist):
    """One bark: a glottal buzz gliding down through three formants, 90-170 ms."""
    L = int(r.uniform(0.09, 0.17) * SR)
    t = dsp.time_axis(L)
    f0 = r.uniform(520.0, 720.0) * np.exp(-t * r.uniform(2.5, 5.0))
    ph = dsp.phase_from_freq(f0)
    src = dsp.pulse_train(ph, 0.10) * 0.8 + dsp.white(r, L) * 0.35
    F = (r.uniform(650, 900), r.uniform(1250, 1700), r.uniform(2400, 3000))
    y = dsp.resonate(src, F[0], 7) + 0.5 * dsp.resonate(src, F[1], 8) + 0.2 * dsp.resonate(src, F[2], 9)
    y = y * dsp.env(L, 0.012, L / SR * 0.3, L / SR * 0.22)
    y = dsp.lp(y, space.air_cutoff(dist) * 0.9)
    return y / (np.abs(y).max() + 1e-9)


def dogs(r, cfg, scene, extra_times=()):
    """Dogs barking very far away: 2-3 bouts of 2-5 barks, plus any bouts triggered by the blast."""
    n = N
    out = np.zeros((n, 2), np.float32)
    bouts = [(9.05, 1150.0, 0.75)] + [(t0, d, p) for t0, d, p in extra_times]
    for t0, dist, pan in bouts:
        k = int(r.integers(2, 6))
        tt = t0
        for _ in range(k):
            b = dog_bark(r, dist)
            dsp.place(out, dsp.pan2(b, pan + r.uniform(-0.05, 0.05)), tt, db(-23.0) * r.uniform(0.6, 1.0) * space.distance_gain(dist, 900.0))
            tt += r.uniform(0.22, 0.42)
    return out


BPM = 128.0
BEAT_S = 60.0 / BPM                      # 0.46875 s; 32 beats per 15 s loop, exactly
BASS_PATTERN = (1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 1)      # 2 bars of 8ths, one note, no melody
# Siren dub-echo RMS under the (peak-normalised) music. The taps only shape the repeats.
SIREN_DUB_UNDER_DB = -16.0
RAVE_OUT_DB = -5.0          # the techno is the protagonist of the mix; the beds are pulled down under it (synth.py)
RAVE_DUCK = 0.30
# 'Where Is My Mind' lead motif (Pixies, Black Francis), adapted: the original pedals a major third (E4/G#4)
# over E, drops to the leading tone (D#4) and slides back; here it is transposed to C major - the relative
# major of the stab's A minor, so every note (C, E, B) sits inside / against Am consonantly - an octave up,
# in quarter notes at 128 BPM (half-time against the kick, close to the original's 8ths at ~80 BPM).
# One phrase = 16 beats; it plays twice per loop, the second time quieter, like a memory fading.
MELODY_PHRASE = [("C5", 1), ("E5", 1), ("C5", 1), ("E5", 1), ("C5", 1), ("E5", 1), ("C5", 1), ("E5", 1),
                 ("B4", 1), ("E5", 1), ("B4", 1), ("E5", 1), ("C5", 1), ("B4", 1), ("C5", 2)]
MELODY_DB = -10.0          # under the kick (0 dB) and the stab (-9 dB): background, but recognisable
_NOTE_HZ = {"B4": 493.88, "C5": 523.25, "E5": 659.26}            # max duck under thunder / blast: 1 - 0.30 -> about -3 dB (was -5.5 dB)


def rave_position(cfg, scene):
    """(distance m, screen x, azimuth deg, travel delay s, centre) of the rave; `rave.centre` is read from the
    config at render time (crowds.rave_default_centre if the rave has none)."""
    rc = (cfg.get("rave", {}) or {}).get("centre", (cfg.get("crowds", {}) or {}).get("rave_default_centre"))
    if rc is None:
        raise ValueError("the rave's sound needs scene.json rave.centre (or crowds.rave_default_centre)")
    cx, cy = rc
    dist, sx = scene.rel(float(cx), float(cy), 5.0)
    return dist, sx, space.azimuth_deg(sx), dist / dsp.C_SOUND, (float(cx), float(cy))


def _siren_dub_echo(src):
    """Dotted-eighth taps, same grid as the rave dub, darker on each repeat. `src` is loop-length."""
    n = len(src)
    D = int(round(0.75 * BEAT_S * SR))          # 16875 samples, exactly 0.75 beat
    echo = np.zeros(n, np.float32)
    for k, (g, fc) in enumerate([(db(-7.0), 900.0), (db(-13.0), 560.0), (db(-19.0), 360.0)], start=1):
        echo += np.roll(dsp.circ(lambda v, fc=fc: dsp.lp(v, fc, 1), src), k * D) * g
    return echo


def rave_music(r, cfg, scene, duck_env=None, siren_mono=None, parts=None):
    """The hidden rave's four-on-the-floor at 128 BPM (32 beats per loop), heard from a few hundred metres:
    kick on every beat (sine thump, body kept under ~300 Hz), a dull clap on 2 and 4 and off-beat hats that
    only survive as a dusty hiss, a hypnotic two-bar bass pulse (filtered square-ish sub, a single note), all
    low-passed by the air and bounced off the facades by a tempo-synced dub echo (dotted eighth, three
    darkening repeats). The grid is offset by the sound-travel time, drifts +-6 ms over the loop with a
    little jitter, and breathes slowly as the wind carries it. `duck_env` (0..1, per sample) is the
    side-chain from thunder / blast: the music drops up to 5.5 dB and pumps back.

    `siren_mono`, when given, is not mixed into the drums. A filtered, kick-pulsed copy is sent through
    the same dotted-eighth dub and added after the music is normalised, so the drum / bass balance stays
    put and a trace of the air-raid wail answers on the echo."""
    n = N
    dist, sx, az, delay, _ = rave_position(cfg, scene)
    fc_air = space.air_cutoff(dist)
    kick_bus = np.zeros(n, np.float32); hat_bus = np.zeros(n, np.float32)
    clap_bus = np.zeros(n, np.float32); bass_bus = np.zeros(n, np.float32)

    def tgrid(step16):                      # 128 sixteenths per loop; slow periodic drift + jitter
        k = step16 / 4.0
        drift = 0.006 * math.sin(TWO_PI * (k / 32.0) * 2 + 0.7) + r.normal(0, 0.0012)
        return k * BEAT_S + delay + drift
    # kick on every beat
    Lk = int(0.45 * SR); tk = dsp.time_axis(Lk)
    for b in range(32):
        f = 46.0 + 95.0 * np.exp(-tk / 0.05)
        kick = np.sin(TWO_PI * dsp.phase_from_freq(f)) * np.exp(-tk / 0.19) * dsp.smooth01(tk, 0.0, 0.003)
        knock = dsp.bp(dsp.white(r, Lk), 150.0, 900.0) * np.exp(-tk / 0.018) * 0.7
        dsp.place(kick_bus, (kick + knock).astype(np.float32), tgrid(4 * b), r.uniform(0.9, 1.0))
    # clap on 2 and 4 (three 9 ms pre-hits, then a tail), dull with distance
    Lc = int(0.25 * SR); tc = dsp.time_axis(Lc)
    for b in range(1, 32, 2):
        env_c = np.zeros(Lc)
        for j in range(3):
            env_c += np.exp(-np.maximum(tc - j * 0.009, 0) / 0.004) * (tc >= j * 0.009)
        env_c += np.exp(-np.maximum(tc - 0.027, 0) / 0.05) * (tc >= 0.027) * 0.9
        clap = dsp.bp(dsp.white(r, Lc), 700.0, 2800.0) * env_c
        dsp.place(clap_bus, clap.astype(np.float32), tgrid(4 * b), r.uniform(0.8, 1.0))
    # hats: off-beat 8ths and quiet 16ths
    Lh = int(0.09 * SR); th = dsp.time_axis(Lh)
    for s16 in range(128):
        if s16 % 4 == 2:
            g, dec = 1.0, 0.045
        elif s16 % 2 == 1:
            g, dec = 0.35, 0.018
        else:
            continue
        hat = dsp.bp(dsp.white(r, Lh), 3500.0, 11000.0) * np.exp(-th / dec)
        dsp.place(hat_bus, hat.astype(np.float32), tgrid(s16), g * r.uniform(0.8, 1.0))
    # bass: filtered square-ish sub, one note (~41 Hz), gated 8th pattern over 2 bars, filter envelope
    Lb = int(0.26 * SR); tb = dsp.time_axis(Lb)
    for e in range(64):
        if not BASS_PATTERN[e % 16]:
            continue
        ph = dsp.phase_from_freq(np.full(Lb, 41.2))
        sq = dsp.harmonics(ph, [1.0, 0.0, 0.33, 0.0, 0.2, 0.0, 0.14, 0.0, 0.11])
        fc_b = 110.0 + 260.0 * np.exp(-tb / 0.07)
        note = dsp.tv_filter(sq, fc_b, 1.4, "low") * dsp.smooth01(tb, 0.0, 0.006) * (1 - dsp.smooth01(tb, 0.17, 0.24))
        dsp.place(bass_bus, note.astype(np.float32), tgrid(2 * e), r.uniform(0.9, 1.0))
    # stab: one hypnotic minor chord (A1 root, 5th, minor 3rd + octave) on detuned saws, filter envelope,
    # on the off-beat 8ths and the '-a' of 2 and 4 - a texture, not a melody; it is what says 'music'
    stab_bus = np.zeros(n, np.float32)
    Ls = int(0.22 * SR); ts = dsp.time_axis(Ls)
    for s16 in range(128):
        if s16 % 4 == 2:
            g = 1.0
        elif s16 % 16 in (7, 15):
            g = 0.55
        else:
            continue
        chord = np.zeros(Ls, np.float32)
        for f0 in (110.0, 164.8, 130.8, 220.0):
            for det in (-0.004, 0.004):
                ph = dsp.phase_from_freq(np.full(Ls, f0 * (1 + det)))
                chord += dsp.harmonics(ph, [1 / k for k in range(1, 13)]).astype(np.float32)
        fc_s = 500.0 + 1700.0 * np.exp(-ts / 0.06)
        stab = dsp.tv_filter(chord, fc_s, 2.2, "low") * np.exp(-ts / 0.075) * dsp.smooth01(ts, 0.0, 0.004)
        dsp.place(stab_bus, stab.astype(np.float32), tgrid(s16), g * r.uniform(0.85, 1.0))
    # the melancholic ghost over the techno: a lo-fi whistle / soft voice (triangle-ish partials + a sine,
    # 'ooh' formant colour, slow vibrato, breath), washed in its own short reverb and sent to the dub echo
    mel_bus = np.zeros(n, np.float32)
    for rep, rep_db in ((0, 0.0), (1, -4.0)):
        beat = rep * 16
        for name, beats in MELODY_PHRASE:
            f0 = _NOTE_HZ[name]
            dur = beats * BEAT_S
            Lm = int((dur + 0.2) * SR); tm = dsp.time_axis(Lm)
            vib = 1 + 0.004 * np.sin(TWO_PI * 5.3 * tm + r.uniform(0, 6.28)) * dsp.smooth01(tm, 0.12, 0.4)
            glide = 1 - 0.012 * np.exp(-tm / 0.03)                     # tiny scoop into each note
            ph = dsp.phase_from_freq(f0 * vib * glide)
            tone = dsp.harmonics(ph, [1.0, 0.05, 0.11, 0.0, 0.04, 0.0, 0.02])
            breath = dsp.bp(dsp.white(r, Lm), 900.0, 2600.0) * 0.08
            env_m = dsp.smooth01(tm, 0.0, 0.045) * (1 - dsp.smooth01(tm, dur - 0.10, dur + 0.10))
            note = (tone + breath) * env_m * (0.9 + 0.1 * np.sin(TWO_PI * 0.7 * tm))
            dsp.place(mel_bus, note.astype(np.float32), tgrid(4 * beat), db(rep_db) * r.uniform(0.9, 1.0))
            beat += beats
    mel_bus = dsp.circ(lambda v: dsp.bp(v, 220.0, 3200.0, 2), mel_bus)
    mel_bus += dsp.circ(lambda v: dsp.bp(v, 900.0, 1500.0, 2), mel_bus) * 0.35          # 'ooh' formant
    # its own short wash: a flat-magnitude / random-phase (not plain noise) impulse response, so sustained
    # notes do not land on random comb peaks and notches of the reverb spectrum
    Lir = int(1.2 * SR)
    ir_m = np.fft.irfft(np.exp(1j * r.uniform(0, TWO_PI, Lir // 2 + 1)), Lir).astype(np.float32)
    ir_m = dsp.lp(ir_m, 2500.0) * np.exp(-dsp.time_axis(Lir) / 0.3)
    ir_m[:int(0.02 * SR)] = 0.0
    mel_bus = mel_bus + dsp.circ_conv(mel_bus, ir_m / (np.sqrt(np.sum(ir_m ** 2)) + 1e-9))[:, 0] * db(-9.0)
    mel_bus = mel_bus.astype(np.float32); mel_bus /= (np.abs(mel_bus).max() + 1e-9)
    # ---- what the distance leaves of it (opened up: presence over realism, a little air roll-off kept)
    kick_bus = dsp.circ(lambda v: dsp.lp(v, 700.0, 2), kick_bus); kick_bus /= (np.abs(kick_bus).max() + 1e-9)
    clap_bus = dsp.circ(lambda v: dsp.lp(v, min(fc_air, 3500.0), 2), clap_bus); clap_bus /= (np.abs(clap_bus).max() + 1e-9)
    hat_bus = dsp.circ(lambda v: dsp.lp(dsp.hp(v, 2000.0), min(fc_air, 9000.0), 2), hat_bus); hat_bus /= (np.abs(hat_bus).max() + 1e-9)
    bass_bus = dsp.circ(lambda v: dsp.lp(v, 400.0, 2), bass_bus); bass_bus /= (np.abs(bass_bus).max() + 1e-9)
    stab_bus = dsp.circ(lambda v: dsp.lp(v, min(fc_air, 3000.0), 2), stab_bus); stab_bus /= (np.abs(stab_bus).max() + 1e-9)
    # phone body: the kick / bass fundamentals waveshaped into their 2nd / 3rd harmonics, kept to 250-800 Hz -
    # what a phone speaker (nothing below ~250 Hz) will carry of the beat; small on headphones
    low = (kick_bus + bass_bus * db(-3.0)).astype(np.float32)
    body = dsp.circ(lambda v: dsp.lp(dsp.hp(v, 250.0, 4), 800.0, 2), (0.6 * low * np.abs(low) + 0.4 * low ** 3).astype(np.float32))
    body /= (np.abs(body).max() + 1e-9)
    drums = kick_bus + clap_bus * db(-8.0) + hat_bus * db(-8.0) + stab_bus * db(-9.0) + body * db(-5.0)
    # ---- dub echo: dotted-eighth delay (0.75 beat), three repeats, each darker and thinner (facades)
    D = int(round(0.75 * BEAT_S * SR))
    echo = np.zeros(n, np.float32)
    src_e = dsp.circ(lambda v: dsp.hp(v, 140.0, 2), drums + mel_bus * db(MELODY_DB - 6.0))   # the melody echoes less, so its notes stay distinct
    for k, (g, fc) in enumerate([(db(-7.0), 1400.0), (db(-13.0), 800.0), (db(-19.0), 450.0)], start=1):
        echo += np.roll(dsp.circ(lambda v, fc=fc: dsp.lp(v, fc, 1), src_e), k * D) * g
    core = drums + bass_bus * db(-3.0) + echo
    mel = mel_bus * db(MELODY_DB)
    # slow breathing: the wind carries distant music in and out (+-2 dB, loop-periodic)
    breath = dsp.db(2.0 * dsp.periodic_lfo(r, n, harmonics=4, lo_k=1, slope=1.0))
    gain_env = breath.astype(np.float32)
    if duck_env is not None:
        gain_env = gain_env * (1.0 - RAVE_DUCK * np.clip(duck_env, 0, 1))  # about -3 dB under thunder / blast: felt, not buried
    music = ((core + mel) * gain_env).astype(np.float32)
    norm = 1.0 / (np.abs(music).max() + 1e-9)
    music = music * norm
    core = (core * gain_env * norm).astype(np.float32); mel = (mel * gain_env * norm).astype(np.float32)
    if parts is not None:       # solo parts at mix scale, for analysis (not mixed)
        for nm, b, g, er in (("kick", kick_bus + body * db(-5.0), 1.0, True), ("stab", stab_bus, db(-9.0), True), ("melody", mel_bus, db(MELODY_DB), False)):
            parts[nm] = space.binaural((b * g * gain_env * norm).astype(np.float32), az, np.random.default_rng(1), er=er) * db(RAVE_OUT_DB)
    # the sustained melody notes would sit on the comb peaks / notches of the early-reflection pattern, so the
    # melody is spatialised without it (its wash comes from its own reverb and the dub echo on the core bus)
    st = space.binaural(core, az, r, er=True) + space.binaural(mel, az, r, er=False)
    st = (st * db(RAVE_OUT_DB)).astype(np.float32)
    if siren_mono is None:
        return st
    # pulse the wail with the kick, then let the dub echo it a dotted eighth later
    env = np.abs(kick_bus).astype(np.float32)
    env = dsp.circ(lambda v: dsp.lp(v, 40.0, 1), env)
    env /= (np.max(env) + 1e-9)
    sir = dsp.circ(lambda v: dsp.bp(v, 260.0, 950.0, 2), np.asarray(siren_mono, np.float32))
    sir = sir * (0.18 + 0.82 * env)
    echo = _siren_dub_echo(sir.astype(np.float32))
    if duck_env is not None:
        echo = echo * (1.0 - RAVE_DUCK * np.clip(duck_env, 0, 1))
    e_rms = math.sqrt(float(np.mean(echo ** 2))) + 1e-12
    m_rms = math.sqrt(float(np.mean(music ** 2))) + 1e-12
    echo = (echo * (m_rms / e_rms) * db(SIREN_DUB_UNDER_DB)).astype(np.float32)
    bleed = space.binaural(echo, az, r, er=False)
    return (st + bleed * db(RAVE_OUT_DB)).astype(np.float32)   # the bleed scales with the music (stays ~17 dB under)


def kick_pump(cfg, scene, depth_db=1.5, release_s=0.22):
    """Gentle side-chain pump for the ambience beds under the rave kick: a loop-periodic dip of `depth_db`
    on every beat (as heard, i.e. shifted by the rave's travel time), 8 ms attack, exponential recovery."""
    _, _, _, delay, _ = rave_position(cfg, scene)
    t = dsp.time_axis(N)
    env = np.zeros(N)
    for k in range(32):
        for shift in (0.0, 15.0):
            x = t - (k * BEAT_S + delay - shift)
            e = np.where(x < 0, 0.0, np.where(x < 0.008, x / 0.008, np.exp(-(x - 0.008) / release_s)))
            env = np.maximum(env, e)
    return (1.0 - (1.0 - db(-depth_db)) * env).astype(np.float32)[:, None]
