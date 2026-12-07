"""Numeric listen-check and previews for the soundtrack.

    python -m src.audio.analyze [--wav output/<basename>_audio.wav] [--previews previews]

Prints: duration, clipping, DC offset, integrated loudness (BS.1770-4), true peak, the seam
check (two copies concatenated: step / click / level continuity across the join) and the
tonal balance. Writes previews/audio_spectrogram.png (log-frequency, with picture-time and
heard-time event markers) and previews/audio_waveform.png.
"""
from __future__ import annotations

import argparse
import math
import wave
from pathlib import Path

import numpy as np

from src.core.common import load_config
from src.core.scene import add_scene_arg, paths, use_scene_arg
from src.timeline import timeline
from src.events import GAS_TIMES, MOLOTOV_TIMES, CHARGE_TIMES
from . import master, space
from .dsp import SR
from .incidents import blast_arrival, GAS_ALL, GAS_FLIGHT_S, MOLOTOV_FLIGHT_S, lightning_events
from .machines import hero_cue
from .human import front_geo


def read_wav(path):
    with wave.open(str(path)) as w:
        n, sw, ch, sr = w.getnframes(), w.getsampwidth(), w.getnchannels(), w.getframerate()
        b = w.readframes(n)
    if sw == 3:
        a = np.frombuffer(b, np.uint8).reshape(-1, 3).astype(np.int32)
        x = (a[:, 0] | (a[:, 1] << 8) | (a[:, 2].astype(np.int8).astype(np.int32) << 16)) / 8388608.0
    elif sw == 2:
        x = np.frombuffer(b, "<i2") / 32768.0
    else:
        raise ValueError(sw)
    return x.reshape(-1, ch).astype(np.float64), sr


def seam_check(x):
    """Concatenate two copies and compare the join with the rest of the track."""
    n = len(x)
    y = np.concatenate([x, x], axis=0)
    d = np.abs(np.diff(y, axis=0)).max(axis=1)
    seam = d[n - 1]                                      # the step between the last and the first sample
    typical = np.percentile(d, 99.9)
    # click energy: high-passed signal in a 5 ms window around the seam vs the distribution elsewhere
    from scipy.signal import butter, sosfilt
    sos = butter(2, 2000.0, btype="high", fs=SR, output="sos")
    h = sosfilt(sos, y, axis=0)
    w = int(0.005 * SR)
    e = np.sqrt(np.convolve(np.mean(h ** 2, axis=1), np.ones(w) / w, mode="same"))
    click_seam = e[n - w:n + w].max()
    click_ref = np.percentile(e[w:n - w], 99.9)
    # level continuity: RMS of one rave beat (469 ms at 128 BPM) before vs after the join, so the
    # four-on-the-floor itself does not read as a level step
    k = int(round(60.0 / 128.0 * SR))
    before = 20 * math.log10(np.sqrt(np.mean(y[n - k:n] ** 2)) + 1e-12)
    after = 20 * math.log10(np.sqrt(np.mean(y[n:n + k] ** 2)) + 1e-12)
    # short-term loudness across the seam vs its spread elsewhere
    ts, st = master.short_term_lufs(x, 0.1)
    return {"seam_step": float(seam), "step_p99.9": float(typical), "click_seam_hf_rms": float(click_seam),
            "click_ref_p99.9": float(click_ref), "rms_before_dB": before, "rms_after_dB": after,
            "level_step_dB": after - before, "st_lufs_at_seam": float(st[0]), "st_lufs_min": float(st.min()),
            "st_lufs_max": float(st.max())}


def event_markers(cfg):
    scene = space.Scene(cfg)
    geo = front_geo(scene, cfg)
    tl = timeline(cfg)
    flare, wave, dark, blast = (tl.first(k) for k in ("flare", "blackout_wave", "landmark_lights_fail", "explosion"))
    seen, heard = [], []
    if flare:
        seen.append((flare["t_s"], "flare")); heard.append((flare["t_s"] + 2.8, "flare pop"))
    if wave:
        seen.append((wave["t_s"], "blackout"))
    if dark:
        seen.append((dark["t_s"], "tower dark"))
    if blast:
        t_b, _ = blast_arrival(scene)
        seen.append((blast["t_s"], "flash (silent)")); heard.insert(0, (t_b, "BLAST heard"))
    seen += [(t, f"gas {i + 1}") for i, t in enumerate(GAS_ALL)]
    seen += [(t, "molotov") for t, _ in MOLOTOV_TIMES]
    heard += [(t - GAS_FLIGHT_S + geo[i % 3][2], "gas thump") for i, t in enumerate(GAS_ALL)]
    heard += [((t + MOLOTOV_FLIGHT_S + geo[f][2]) % 15.0, "whoomp") for t, f in MOLOTOV_TIMES]
    heard += [(t + geo[f][2], "clash") for t, f in CHARGE_TIMES]
    for ev in lightning_events(cfg, scene):
        seen.append((ev["t_seen"], f"lightning {ev['name']} ({ev['dist'] / 1000:.1f} km)"))
        heard.append((ev["t_heard"] % 15.0, f"thunder {ev['name']}" + (" (duck)" if ev["kind"] == "strike" else "")))
    try:
        _, _, t0, t1, d_open, _, _ = hero_cue(cfg, scene)
        seen.append((t0, "hero bomber in")); seen.append((d_open, "leaflets"))
    except Exception:
        pass
    return seen, heard


def phone_sim(x, sr=SR):
    """Small-speaker simulation: 4th-order Butterworth high-pass at 300 Hz (a phone's bass roll-off) and a
    2nd-order low-pass at 7 kHz, plus a +2 dB bump around 1.2 kHz where tiny drivers resonate. Linear only -
    a worst-case 'what survives' filter, not a loudspeaker model."""
    from scipy.signal import butter, sosfiltfilt
    y = sosfiltfilt(butter(4, 300.0, btype="high", fs=sr, output="sos"), x, axis=0)
    y = sosfiltfilt(butter(2, 7000.0, btype="low", fs=sr, output="sos"), y, axis=0)
    y = y + sosfiltfilt(butter(2, [900.0, 1600.0], btype="band", fs=sr, output="sos"), y, axis=0) * 0.26
    return y.astype(np.float32)


def beat_depth(x, bpm=128.0, sr=SR):
    """How audible the four-on-the-floor is in a signal: the amplitude envelope (|x| low-passed at 20 Hz,
    mean removed) is correlated with itself one beat later (circular). 1 = perfectly periodic pulse at the
    tempo, 0 = no beat; the 'kick band' share (250-800 Hz) is reported alongside."""
    from scipy.signal import butter, sosfiltfilt
    m = np.abs(np.asarray(x, np.float64)).mean(axis=1) if np.ndim(x) == 2 else np.abs(x)
    env = sosfiltfilt(butter(2, 20.0, btype="low", fs=sr, output="sos"), m)
    env = env - env.mean()
    lag = int(round(60.0 / bpm * sr))
    c = float(np.dot(env, np.roll(env, lag)) / (np.dot(env, env) + 1e-12))
    return c


def band_rms_db(x, lo, hi, sr=SR):
    from scipy.signal import butter, sosfiltfilt
    y = sosfiltfilt(butter(2, [lo, hi], btype="band", fs=sr, output="sos"), x, axis=0)
    return 20 * math.log10(np.sqrt(np.mean(y ** 2)) + 1e-12)


def phone_report(x, stems_dir=None, sr=SR):
    """Full-range vs phone-simulated numbers for the mix (and the key stems if a stems directory is given)."""
    rep = {}
    p = phone_sim(x, sr)
    rep["mix_rms_dbfs"] = 20 * math.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)
    rep["mix_phone_rms_dbfs"] = 20 * math.log10(np.sqrt(np.mean(p ** 2)) + 1e-12)
    rep["mix_beat_depth_full"] = beat_depth(x, sr=sr)
    rep["mix_beat_depth_phone"] = beat_depth(p, sr=sr)
    q = slice(int(3.0 * sr), int(9.5 * sr))            # between thunder A's roll and the hero pass / thunder B / blast
    rep["mix_beat_depth_phone_3_9.5s"] = beat_depth(p[q], sr=sr)
    rep["mix_beat_depth_full_3_9.5s"] = beat_depth(x[q], sr=sr)
    rep["mix_kickband_250_800_db"] = band_rms_db(x, 250.0, 800.0, sr)
    rep["mix_presence_1500_4000_db"] = band_rms_db(x, 1500.0, 4000.0, sr)
    if stems_dir:
        stems = {}
        for name in ("rave_music", "_rave_kick", "_rave_stab", "_rave_melody", "air_raid", "thunder", "explosion_direct",
                     "fire_columns", "city_rumble", "rain", "crowd", "hero_pass"):
            f = Path(stems_dir) / f"{name}.wav"
            if not f.exists():
                continue
            s, _ = read_wav(f)
            sp = phone_sim(s, sr)
            stems[name] = {"rms_db": 20 * math.log10(np.sqrt(np.mean(s ** 2)) + 1e-12),
                           "phone_rms_db": 20 * math.log10(np.sqrt(np.mean(sp ** 2)) + 1e-12),
                           "phone_beat_depth": beat_depth(sp, sr=sr)}
        rep["stems"] = stems
    return rep


def mono_compatibility(x, sr=SR):
    """Mono fold-down check: per 1/3-octave band, energy of (L+R)/2 vs the mean energy of L and R, in dB.
    0 dB = fully correlated, -3 dB = uncorrelated, below ~-6 dB = comb-filter hollowness. Returns the
    per-band list and the min / max over 100 Hz - 10 kHz (the range the ITD / head shadow act on)."""
    n = len(x)
    F = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(n, 1.0 / sr)
    M = np.abs(F[:, 0] + F[:, 1]) ** 2 * 0.25
    E = 0.5 * (np.abs(F[:, 0]) ** 2 + np.abs(F[:, 1]) ** 2)
    bands = []
    fc = 100.0
    while fc < 12000:
        lo, hi = fc / 2 ** (1 / 6), fc * 2 ** (1 / 6)
        m = (f >= lo) & (f < hi)
        bands.append((fc, 10 * math.log10(M[m].sum() / (E[m].sum() + 1e-20) + 1e-20)))
        fc *= 2 ** (1 / 3)
    vals = [v for fc, v in bands if 100 <= fc <= 10000]
    return bands, min(vals), max(vals)


def previews(x, cfg, out_dir):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from scipy.signal import stft
    out_dir.mkdir(parents=True, exist_ok=True)
    seen, heard = event_markers(cfg)
    mono = x.mean(axis=1)
    f, t, Z = stft(mono, fs=SR, nperseg=4096, noverlap=4096 - 512, window="hann")
    S = 20 * np.log10(np.abs(Z) + 1e-9)
    fl = np.geomspace(20, 20000, 480)
    Sl = np.empty((len(fl), S.shape[1]))
    for j in range(S.shape[1]):
        Sl[:, j] = np.interp(fl, f, S[:, j])
    vmax = np.percentile(Sl, 99.7)
    fig, ax = plt.subplots(figsize=(16, 7.5), dpi=110)
    im = ax.pcolormesh(t, fl, Sl, vmin=vmax - 80, vmax=vmax, cmap="magma", shading="auto")
    ax.set_yscale("log"); ax.set_ylim(20, 20000); ax.set_xlim(0, 15)
    ax.set_xlabel("time (s)"); ax.set_ylabel("frequency (Hz, log)")
    ax.set_title("soundtrack - log-frequency spectrogram (mono sum). "
                 "dashed = seen in picture, solid = heard (sound at 340 m/s)")
    for tt, lab in seen:
        ax.axvline(tt, color="#8fd3ff", ls="--", lw=0.9, alpha=0.85)
        ax.text(tt + 0.03, 15500, lab, color="#8fd3ff", fontsize=7, rotation=90, va="top")
    for tt, lab in heard:
        ax.axvline(tt, color="#ffffff", ls="-", lw=1.0, alpha=0.9)
        ax.text(tt + 0.03, 24, lab, color="white", fontsize=7, rotation=90, va="bottom")
    fig.colorbar(im, ax=ax, pad=0.01, label="dB")
    fig.tight_layout()
    fig.savefig(out_dir / "audio_spectrogram.png"); plt.close(fig)

    ts, st = master.short_term_lufs(x, 0.05)
    fig, axs = plt.subplots(3, 1, figsize=(16, 8), dpi=110, sharex=True, gridspec_kw={"height_ratios": [2, 2, 1.2]})
    tt = np.arange(len(x)) / SR
    step = 10
    for i, (ax, name, col) in enumerate(zip(axs[:2], ("left", "right"), ("#d8c8a0", "#a0c8d8"))):
        ax.fill_between(tt[::step], x[::step, i], 0, color=col, lw=0)
        ax.set_ylim(-1, 1); ax.set_ylabel(name); ax.axhline(0, color="k", lw=0.3)
        ax.axhline(master.db(-1.0), color="r", lw=0.5, ls=":"); ax.axhline(-master.db(-1.0), color="r", lw=0.5, ls=":")
    axs[2].plot(ts, st, color="#444", lw=1.2); axs[2].axhline(-16, color="g", lw=0.6, ls="--")
    axs[2].set_ylabel("short-term LUFS"); axs[2].set_ylim(-40, -5); axs[2].set_xlim(0, 15); axs[2].set_xlabel("time (s)")
    for ax in axs:
        for t0, lab in seen:
            ax.axvline(t0, color="#3a7fbf", ls="--", lw=0.8, alpha=0.8)
        for t0, lab in heard:
            ax.axvline(t0, color="#222", ls="-", lw=0.8, alpha=0.8)
    for t0, lab in heard:
        axs[0].text(t0 + 0.03, 0.9, lab, fontsize=7, rotation=90, va="top")
    for t0, lab in seen:
        axs[1].text(t0 + 0.03, -0.95, lab, fontsize=7, rotation=90, va="bottom", color="#3a7fbf")
    axs[0].set_title("waveform (24-bit, 48 kHz) and short-term loudness; dashed = seen, solid = heard")
    fig.tight_layout()
    fig.savefig(out_dir / "audio_waveform.png"); plt.close(fig)

    # stereo image over time: windowed L/R correlation, mid / side energy, mono-compatibility per band
    win = int(0.1 * SR); hop = win // 2
    idx = np.arange(0, len(x) - win, hop)
    corr = np.empty(len(idx)); mid = np.empty(len(idx)); side = np.empty(len(idx))
    for k, i in enumerate(idx):
        seg = x[i:i + win]
        c = np.corrcoef(seg[:, 0], seg[:, 1])[0, 1]
        corr[k] = 0.0 if not np.isfinite(c) else c
        m = (seg[:, 0] + seg[:, 1]) * 0.5; s = (seg[:, 0] - seg[:, 1]) * 0.5
        mid[k] = 10 * np.log10(np.mean(m ** 2) + 1e-12); side[k] = 10 * np.log10(np.mean(s ** 2) + 1e-12)
    tc = (idx + win / 2) / SR
    bands, mn, mx = mono_compatibility(x)
    fig, axs = plt.subplots(3, 1, figsize=(16, 8.5), dpi=110, gridspec_kw={"height_ratios": [1.4, 1.6, 1.2]})
    axs[0].plot(tc, corr, color="#7a4a9a", lw=1.1); axs[0].set_ylim(-1, 1); axs[0].set_xlim(0, 15)
    axs[0].axhline(0, color="k", lw=0.4); axs[0].set_ylabel("L/R correlation (100 ms)")
    axs[0].set_title("stereo image: windowed L/R correlation (top), mid / side energy (middle), mono fold-down per 1/3 octave (bottom)")
    axs[1].plot(tc, mid, color="#333", lw=1.1, label="mid (L+R)/2"); axs[1].plot(tc, side, color="#c0702a", lw=1.1, label="side (L-R)/2")
    axs[1].set_ylim(-70, -5); axs[1].set_xlim(0, 15); axs[1].set_ylabel("dB FS"); axs[1].legend(loc="upper right", fontsize=8)
    axs[1].set_xlabel("time (s)")
    for ax in axs[:2]:
        for t0, lab in seen:
            ax.axvline(t0, color="#3a7fbf", ls="--", lw=0.8, alpha=0.8)
        for t0, lab in heard:
            ax.axvline(t0, color="#222", ls="-", lw=0.8, alpha=0.8)
    for t0, lab in heard:
        axs[0].text(t0 + 0.03, 0.95, lab, fontsize=7, rotation=90, va="top")
    fcs = [b[0] for b in bands]; vals = [b[1] for b in bands]
    axs[2].bar(range(len(fcs)), vals, color=["#2a8a5a" if v > -3 else ("#c0a02a" if v > -6 else "#c03a2a") for v in vals])
    axs[2].set_xticks(range(len(fcs))); axs[2].set_xticklabels([f"{fc:.0f}" for fc in fcs], fontsize=7, rotation=60)
    axs[2].axhline(-3, color="#777", lw=0.6, ls=":"); axs[2].axhline(-6, color="r", lw=0.6, ls=":")
    axs[2].set_ylim(-9, 0.5); axs[2].set_ylabel("mono sum vs L/R (dB)"); axs[2].set_xlabel("1/3-octave band centre (Hz)")
    axs[2].set_title(f"mono compatibility 100 Hz - 10 kHz: min {mn:+.2f} dB, max {mx:+.2f} dB (0 = correlated, -3 = uncorrelated, < -6 = comb hollowness)", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_dir / "audio_stereo.png"); plt.close(fig)


def report(x, sr):
    n = len(x)
    rep = {
        "duration_s": n / sr, "samples": n, "sample_rate": sr,
        "peak_dbfs": 20 * math.log10(np.abs(x).max() + 1e-12),
        "clipped_samples": int((np.abs(x) >= 0.999).sum()),
        "dc_offset": [float(v) for v in x.mean(axis=0)],
        "rms_dbfs": 20 * math.log10(np.sqrt(np.mean(x ** 2)) + 1e-12),
        "integrated_lufs": master.integrated_lufs(x),
        "true_peak_dbtp": master.true_peak_dbtp(x),
        "stereo_correlation": float(np.corrcoef(x[:, 0], x[:, 1])[0, 1]),
    }
    rep.update(seam_check(x))
    _, mn, mx = mono_compatibility(x, sr)
    rep["mono_compat_min_dB"] = float(mn); rep["mono_compat_max_dB"] = float(mx)
    X = np.abs(np.fft.rfft(x.mean(axis=1))) ** 2
    f = np.fft.rfftfreq(n, 1.0 / sr)
    bands = {}
    for lo, hi in [(20, 60), (60, 150), (150, 400), (400, 1000), (1000, 2500), (2500, 6000), (6000, 12000), (12000, 24000)]:
        m = (f >= lo) & (f < hi)
        bands[f"{lo}-{hi}"] = 10 * math.log10(X[m].sum() / X.sum() + 1e-20)
    rep["band_share_db"] = bands
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default=None, help="default output/<basename>_audio.wav")
    ap.add_argument("--previews", default="previews")
    ap.add_argument("--config", default=None)
    ap.add_argument("--no-previews", action="store_true")
    ap.add_argument("--stems", default=None, help="stems directory (from synth --stems) for the phone-simulation report")
    add_scene_arg(ap)
    a = ap.parse_args()
    use_scene_arg(a)
    cfg = load_config(a.config)
    x, sr = read_wav(paths().resolve(a.wav or f"output/{paths().basename}_audio.wav"))
    rep = report(x, sr)
    for k, v in rep.items():
        if isinstance(v, float):
            print(f"  {k:22s} {v:10.4f}")
        else:
            print(f"  {k:22s} {v}")
    ok = (rep["clipped_samples"] == 0 and rep["true_peak_dbtp"] <= -1.0 and abs(rep["duration_s"] - 15.0) < 1e-6
          and abs(rep["level_step_dB"]) < 1.0 and rep["click_seam_hf_rms"] <= rep["click_ref_p99.9"]
          and max(abs(v) for v in rep["dc_offset"]) < 1e-3 and rep["mono_compat_min_dB"] > -6.0)
    print("  listen-check:", "OK" if ok else "FAIL")
    pr = phone_report(x, a.stems, sr)
    print("  phone simulation (HP 300 Hz 4th order, LP 7 kHz, +2 dB @ 1.2 kHz):")
    for k, v in pr.items():
        if k != "stems":
            print(f"    {k:28s} {v:8.3f}")
    for name, d in pr.get("stems", {}).items():
        print(f"    {name:18s} rms {d['rms_db']:6.1f} dB  phone {d['phone_rms_db']:6.1f} dB  (loss {d['phone_rms_db'] - d['rms_db']:+5.1f})  beat {d['phone_beat_depth']:.2f}")
    if not a.no_previews:
        previews(x, cfg, paths().resolve(a.previews))
        print(f"  previews -> {paths().resolve(a.previews)}/audio_spectrogram.png, audio_waveform.png, audio_stereo.png")


if __name__ == "__main__":
    main()
