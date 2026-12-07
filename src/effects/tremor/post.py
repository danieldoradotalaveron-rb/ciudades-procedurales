"""tremor (post): art pixels over the target break into blocks shifted sideways, scaled by envelope x mask."""
import numpy as np


def apply(img, mask, phase, envelope, params, seed, t):
    b = max(1, int(params.get("block_px", 4)))
    if envelope <= 0.01 or not (mask > 0.5).any():
        return img
    out = img.copy()
    H, W = img.shape[:2]
    r = np.random.default_rng([int(seed * 1000) % 2**31, int(t * 30)])
    for y in range(0, H, b):
        row = mask[y:y + b]
        if not (row > 0.5).any():
            continue
        s = int(r.integers(-3, 4) * b * envelope)
        if s:
            band = np.roll(img[y:y + b], s, axis=1)
            m = (row > 0.5)[..., None]
            out[y:y + b] = np.where(m, band, out[y:y + b])
    return out
