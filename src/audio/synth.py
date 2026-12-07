"""Procedural soundtrack - realistic, bleak, documentary. No samples, no recordings, no AI:
everything is shaped noise, grains, resonators and small physical models, placed in a
synthetic city reverb, on the same timeline as the picture (src/events.py) and the same
geometry as the camera (src/core/common.py).

    python -m src.audio.synth [--out output/<basename>_audio.wav] [--stems DIR]

Design notes
  * Circular timeline: every bed is rendered 150 ms long and folded back with an equal-power
    crossfade; events are placed modulo the loop; reverbs are circular convolutions, so the
    explosion's tail rolls through the seam into the opening seconds.
  * Sound travels at 340 m/s: street-level events arrive ~2 s after they are seen, the flare
    2.8 s, the aircraft 3-5 s (with Doppler), and the 8.6 s flash is silent until the blast
    arrives at ~13.07 s (1.52 km). The two lightning strikes (seen 4.47 s / 3.2 km and 11.87 s /
    4.7 km, src/weather/lightning.py) thunder ~9.5 and ~13.9 s later, i.e. the second one wraps round
    the loop; each thunder onset ducks the rave 4-6 dB and the rain swells for a moment.
  * The rave is a real four-on-the-floor at 128 BPM (exactly 32 beats per loop) with a tempo-synced
    dotted-eighth dub echo, heard from `rave.centre` (scenes/<slug>/scene.json) far back-right, low-passed
    by the distance. Kick, hats, clap, bass: all synthesised, no song, no sample.
  * Spatial: the main point sources go through a light binaural spatialiser (space.binaural): ITD up
    to 0.65 ms above 300 Hz, head-shadow low-pass on the far ear, a short per-source early-reflection
    pattern. Mono-compatible (no comb hollowness) - see src/audio/analyze.py.
  * A mechanical air-raid siren sits on the far left bank (~1.9 km, about -40 deg): two 7.5 s
    wails per loop (280 -> 560 Hz, 4.5 s up, 3.0 s down), ducked harder than the rave under
    thunder and the blast. A filtered, kick-pulsed copy is sent through the rave's dotted-eighth
    dub so a trace of the wail answers inside the music.
  * Mastering: night-air high shelf above 9 kHz, slow stereo width, subtle tape saturation,
    look-ahead limiter; -16 LUFS integrated (BS.1770-4 meter in master.py), true peak <= -1.4 dBTP.

Layers (module -> function):
  bed        city_rumble, lattice_wind, rain, fire_columns (incl. the barricade fire), near_pops
  human      crowd, shouts_and_whistles, clangs, dogs, rave_music (128 BPM four-on-the-floor + dub echo)
  machines   tanks, aircraft (bombers / fighters / jet), hero_pass (close bomber + leaflets), airship, drones, relay_click, air_raid
  incidents  tear_gas, molotovs, water_cannon, flare, mains_hum (blackout), thunder, explosion, aftermath
"""
from __future__ import annotations

import argparse
import math
import time
import wave
from pathlib import Path

import numpy as np

from src.core.common import load_config, rng
from src.timeline import timeline
from src.core.scene import add_scene_arg, paths, use_scene_arg
from . import bed, dsp, human, incidents, machines, master, space
from .dsp import SR, N, db

LAYER_SEND = {       # reverb send per layer (how much of it is heard through the city)
    "city_rumble": 0.0, "lattice_wind": 0.08, "rain": 0.05, "fire_columns": 0.25, "near_pops": 0.3,
    "crowd": 0.55, "shouts_whistles": 0.7, "clangs": 0.8, "dogs": 0.85, "rave_music": 0.3,
    "tanks": 0.35, "aircraft": 0.2, "hero_pass": 0.15, "airship": 0.3, "drones": 0.15, "relay_click": 0.1,
    "air_raid": 0.85,
    "tear_gas": 0.6, "molotovs": 0.6, "water_cannon": 0.45, "flare": 0.5, "mains_hum": 0.2, "thunder": 0.0,
    "explosion_direct": 0.0, "explosion_city": 0.0, "aftermath": 0.75,
}


BED_DB = -3.0        # ambience beds (rumble, wind, rain, fires, crowd, drones; tanks -2) relative to the first mix


class Bus:
    def __init__(self):
        self.stems = {}
        self.dry = np.zeros((N, 2), np.float32)
        self.send = np.zeros((N, 2), np.float32)

    def add(self, name, st, gain_db=0.0):
        st = (np.asarray(st, np.float32) * db(gain_db))
        assert st.shape == (N, 2), (name, st.shape)
        self.stems[name] = st
        self.dry += st
        self.send += st * LAYER_SEND.get(name, 0.3)


def build(cfg, seed=1830, stems_dir=None, verbose=True):
    t_start = time.time()
    scene = space.Scene(cfg)
    bus = Bus()
    R = lambda k: rng(seed, 77, k)              # one independent, deterministic stream per layer

    def log(msg):
        if verbose:
            print(f"[audio] {msg}", flush=True)

    # ---- 0. weather timing: thunder arrivals (physical delays), music duck, rain swell
    thunder_st, thunder_onsets = incidents.thunder(R(37), cfg, scene)
    duck = incidents.duck_envelope(sorted(thunder_onsets))          # 0..1, wraps round the loop
    swell = incidents.rain_swell(cfg, scene)
    gust = bed.wind_gust(R(60))
    # the techno is the protagonist: the ambience beds sit lower (BED_DB) and pump gently (-1.5 dB) under
    # its kick, as heard from here
    pump = human.kick_pump(cfg, scene)
    # ---- 1. bed
    bus.add("city_rumble", bed.city_rumble(R(1), cfg, scene) * pump, BED_DB)
    bus.add("lattice_wind", bed.lattice_wind(R(2), cfg, scene, gust) * pump, BED_DB)
    bus.add("rain", bed.rain(R(5), cfg, scene, gust, swell) * pump, BED_DB + 1.0)
    bus.add("fire_columns", bed.fire_columns(R(3), cfg, scene) * pump, BED_DB)
    bus.add("near_pops", bed.near_pops(R(4), cfg, scene))
    log(f"bed done ({time.time() - t_start:.1f}s)")
    # ---- 2. human
    bus.add("crowd", human.crowd(R(10), cfg, scene) * pump, BED_DB)
    bus.add("shouts_whistles", human.shouts_and_whistles(R(11), cfg, scene))
    bus.add("clangs", human.clangs(R(12), cfg, scene))
    log(f"human done ({time.time() - t_start:.1f}s)")
    # ---- 3. machinery
    bus.add("tanks", machines.tanks(R(20), cfg, scene), BED_DB + 1.0)
    bus.add("aircraft", machines.aircraft(R(21), cfg, scene))
    hero_st, hero_info = machines.hero_pass(R(25), cfg, scene)
    bus.add("hero_pass", hero_st)
    bus.add("airship", machines.airship(R(22), cfg, scene))
    bus.add("drones", machines.drones(R(23), cfg, scene), BED_DB)
    bus.add("relay_click", machines.relay_click(R(24), cfg, scene))
    log(f"machinery done ({time.time() - t_start:.1f}s)")
    # ---- 4. events
    bus.add("tear_gas", incidents.tear_gas(R(30), cfg, scene))
    bus.add("molotovs", incidents.molotovs(R(31), cfg, scene))
    bus.add("water_cannon", incidents.water_cannon(R(32), cfg, scene))
    bus.add("flare", incidents.flare(R(33), cfg, scene))
    bus.add("mains_hum", incidents.mains_hum(R(34), cfg, scene))
    if timeline(cfg).first("explosion") is not None:
        x_dry, x_wet, t_blast = incidents.explosion(R(35), cfg, scene)
    else:                                                  # no explosion in this scene's timeline
        x_dry = x_wet = np.zeros((N, 2), np.float32)
        t_blast = None
    blast_duck = (lambda **kw: incidents.duck_envelope([t_blast], **kw)) if t_blast is not None else (lambda **kw: 0.0)
    bus.add("explosion_direct", x_dry)
    bus.add("explosion_city", x_wet)
    bus.add("thunder", thunder_st)
    from src.event_types import has_effects
    if has_effects(cfg):                                   # sounds of the scene's effects (A22)
        from src.architecture.city import load_features
        from src.rendering.effects_runtime import EffectsRuntime
        bus.add("effects", EffectsRuntime(cfg, load_features()).audio(scene, R(38), N, SR))
    # the rave, ducked under the thunder and the blast (side-chain pump, 1.5 s).
    # The air-raid siren uses the same envelope but ducks further (~-13 dB) so it stays behind both.
    duck = np.maximum(duck, blast_duck(attack=0.02, hold=0.6, release=0.9))
    siren_st, siren_mono, siren_info = machines.air_raid_siren(R(26), cfg, scene, duck_env=duck)
    bus.add("air_raid", siren_st)
    # the rave itself ducks less and recovers faster (~-3 dB, ~0.8 s): it must stay audible through the thunder
    duck_rave = np.maximum(incidents.duck_envelope(sorted(thunder_onsets), attack=0.06, hold=0.2, release=0.3),
                           blast_duck(attack=0.02, hold=0.35, release=0.45))
    rave_pos = human.rave_position(cfg, scene)
    parts = {}
    bus.add("rave_music", human.rave_music(R(14), cfg, scene, duck_env=duck_rave, siren_mono=siren_mono, parts=parts))
    for k, v in parts.items():
        bus.stems[f"_rave_{k}"] = v.astype(np.float32)          # solo parts for analysis only (not in the mix)
    if t_blast is not None:
        bus.add("aftermath", incidents.aftermath(R(36), cfg, scene, t_blast))
    # dogs: two bouts on their own + the ones the blast sets off (one wraps past the seam)
    extra = [(t_blast + 2.6, 1300.0, 0.55), (t_blast + 6.5, 1700.0, -0.6)] if t_blast is not None else []
    bus.add("dogs", human.dogs(R(13), cfg, scene, extra_times=extra))
    log(f"events done ({time.time() - t_start:.1f}s); blast heard at {t_blast if t_blast is None else round(t_blast, 2)}s; "
        f"thunder at {', '.join(f'{t:.2f}' for t in sorted(thunder_onsets))}s; "
        f"rave at {rave_pos[0]:.0f} m, sx={rave_pos[1]:.2f}, az={rave_pos[2]:+.0f} deg; "
        f"air-raid at {siren_info['dist_m']:.0f} m, az={siren_info['az_deg']:+.0f} deg, "
        f"fc={siren_info['fc_hz']:.0f} Hz; "
        f"hero pass heard {hero_info['heard_from']:.2f}-{(hero_info['heard_from'] + hero_info['heard_len']) % 15:.2f}s ({hero_info['source']})")

    # ---- city reverb (circular convolution of the send bus with a synthetic IR)
    ir = space.city_ir(R(40))
    wet = dsp.circ_conv(bus.send, ir)
    wet = dsp.circ(lambda v: dsp.lp(v, 5000.0), wet)
    wet *= db(-4.0)
    bus.stems["_city_reverb"] = wet
    mix = bus.dry + wet
    log(f"reverb done ({time.time() - t_start:.1f}s)")

    # ---- master
    out, rep = master.master(mix, R(50), target_lufs=-16.0, ceiling_dbtp=-1.4)
    rep["blast_heard_s"] = t_blast
    rep["thunder_heard_s"] = sorted(thunder_onsets)
    rep["rave"] = {"dist_m": rave_pos[0], "sx": rave_pos[1], "az_deg": rave_pos[2], "centre": list(rave_pos[4])}
    rep["air_raid"] = siren_info
    rep["hero"] = hero_info
    rep["render_s"] = time.time() - t_start
    log("master: " + ", ".join(f"{k}={v:.2f}" for k, v in rep.items() if isinstance(v, float)))

    if stems_dir:
        sd = Path(stems_dir); sd.mkdir(parents=True, exist_ok=True)
        for k, v in bus.stems.items():
            write_wav(sd / f"{k}.wav", v / (np.abs(mix).max() + 1e-9) * 0.9)
    return out, rep


def write_wav(path, data, bits=24):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.clip(np.asarray(data, np.float64), -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setframerate(SR)
        if bits == 24:
            pcm = (data * 8388607.0).round().astype("<i4")
            b = pcm.astype("<i4").tobytes()
            b = np.frombuffer(b, np.uint8).reshape(-1, 4)[:, :3].tobytes()
            w.setsampwidth(3)
        else:
            b = (data * 32767.0).round().astype("<i2").tobytes()
            w.setsampwidth(2)
        w.writeframes(b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None, help="default output/<basename>_audio.wav")
    ap.add_argument("--config", default=None)
    ap.add_argument("--stems", default=None, help="also write per-layer stems to this directory")
    add_scene_arg(ap)
    a = ap.parse_args()
    use_scene_arg(a)
    cfg = load_config(a.config)
    data, rep = build(cfg, cfg["seed"], stems_dir=a.stems)
    out = paths().resolve(a.out or f"output/{paths().basename}_audio.wav")
    write_wav(out, data)
    print(f"[audio] wrote {out}  ({len(data) / SR:.3f}s, {rep['lufs']:.2f} LUFS, {rep['true_peak_dbtp']:.2f} dBTP)")


if __name__ == "__main__":
    main()
