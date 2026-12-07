"""tremor: reference effect of the engine's effects runtime (A18-A20) and template for the EFFECTS agent.

The target shakes (vertex), its surfaces darken with dust (surface) and the art pixels over it break into blocks
(post), all scaled by the envelope.

    {"use": "tremor", "target": {"landmark": "tower"}, "window": {"at_event": "blast_1", "dur_s": 2.0},
     "envelope": "decay", "params": {"amp_m": 1.2, "hz": 6.0, "dust": 0.5, "block_px": 4}}
"""
GPU_PARAMS = ["amp_m", "hz", "dust"]          # u_fxA.x, .y, .z
PATHS = ("vertex", "surface", "post")


def camera(phase, envelope, params, local_t):
    """The camera trembles with the ground: a few cm, loop-free (the window is short), scaled by the envelope."""
    import math
    a = 0.04 * float(params.get("amp_m", 1.0)) * envelope
    f = 2 * math.pi * float(params.get("hz", 6.0))
    return (a * math.sin(f * local_t), a * 0.6 * math.sin(f * 1.37 * local_t + 1.1), a * 0.5 * math.sin(f * 0.83 * local_t + 2.3),
            0.0015 * envelope * math.sin(f * 1.11 * local_t), 0.001 * envelope * math.sin(f * 0.91 * local_t + 0.7))


def sound(r, params, sr):
    """A low rumble of the window's length (default 2 s): filtered noise under a slow decay."""
    import numpy as np
    from src.audio import dsp
    L = int(float(params.get("sound_s", 2.0)) * sr)
    t = np.arange(L) / sr
    x = dsp.lp(dsp.white(r, L), 90.0) * np.exp(-t / max(0.2, L / sr / 3)) * dsp.smooth01(t, 0.0, 0.05)
    return x / (np.abs(x).max() + 1e-9) * 0.5
