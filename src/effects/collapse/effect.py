"""collapse: reference geometry effect of the engine's effects runtime (A21) and template for the EFFECTS agent.

The target buildings vanish at the window start and are replaced by blocks of their own volume that drop with
gravity, drift, tumble and come to rest as a rubble mound on their footprint. Everything is a pure function of the
film time, so any frame renders alone.

    {"use": "collapse", "target": {"buildings": {"near": {"event": "blast_1"}, "radius_m": 60, "max": 1}},
     "window": {"at_event": "blast_1", "dur_s": 4.0},
     "params": {"chunk_m": 6.0, "spread_mps": 3.0, "toward": [x, y], "delay_s": 1.2, "material": 90}}
"""
PATHS = ("geometry",)


def sound(r, params, sr):
    """Low roar of the fall (about 4 s) with cracks of masonry scattered over it."""
    import numpy as np
    from src.audio import dsp
    L = int(4.0 * sr)
    t = np.arange(L) / sr
    roar = dsp.lp(dsp.white(r, L), 160.0) * dsp.smooth01(t, 0.0, 0.3) * np.exp(-t / 1.6)
    roar /= np.abs(roar).max() + 1e-9
    cracks = np.zeros(L, np.float32)
    for t0 in np.sort(r.uniform(0.1, 3.0, 9)):
        m = int(0.12 * sr)
        c = dsp.bp(dsp.white(r, m), 300.0, 3000.0) * np.exp(-np.arange(m) / sr / 0.02)
        i = int(t0 * sr)
        cracks[i:i + m] += c[:L - i] / (np.abs(c).max() + 1e-9) * r.uniform(0.3, 0.7)
    return (roar * 0.7 + cracks * 0.4).astype(np.float32)
