"""Sky improvements: Python side of the GLSL in shader_snippets.glsl ([WS0] [WS1] [WS2] [WV1] [WV2]).

    from src.weather.sky import sky_uniforms, snippet
    sky_uniforms(t, lightning)  -> {"u_sky_flash": 0..1, "u_cloud_drift": 0..1}   (both lighting.frag and volumetric.frag)
    snippet("WS1")              -> the GLSL text of a block (for harnesses / tests)

What the snippet adds (all near-black, see preview sheet tile 2):
  * cloud underside detail: 2-octave *tileable* fbm (period 6 cells) on the projected-plane coordinates
    skyColor() already uses; troughs darker/bluer, lobes catching the fires' under-light. The layer drifts
    exactly one period per loop (`u_cloud_drift = t / 15`), so frame 450 == frame 0.
  * a faint moonless horizon glow (ash-grey warm) under the deck, over the city.
  * lightning: `u_sky_flash` brightens the underside cold blue-white (lobes most), and the haze in the volumetric.
  * rain curtains: vertical streak noise in the far haze (rays longer than ~1-3.5 km), 3 periods per loop.

Everything else about the deck (coverage fbm, DECK_Z = 620 m, fire under-lighting) stays in lighting.frag.
"""
from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARAMS = {
    "deck_period_cells": 6.0,        # tileable period of the detail layer (cells of the 1.9x projected plane)
    "deck_detail_scale": 1.9,
    "deck_mix": 0.85,                # how much the detail layer modulates the existing deck colour
    "horizon_glow": (0.020, 0.013, 0.010),
    "flash_col": (0.62, 0.72, 1.00),
    "flash_sky_gain": 0.09,
    "flash_haze_gain": 0.15,
    "curtain_periods_per_loop": 3,
    "curtain_gain": 0.35,
}


def sky_uniforms(t, lightning=None):
    return {"u_sky_flash": float(lightning.sky_flash(t)) if lightning is not None else 0.0,
            "u_cloud_drift": float((t / 15.0) % 1.0)}


def snippet(tag):
    txt = (HERE / "shader_snippets.glsl").read_text()
    m = re.search(r"// >>> PASTE \[%s\].*?\n(.*?)// <<< end \[%s\]" % (re.escape(tag), re.escape(tag)), txt, re.S)
    if not m:
        raise RuntimeError(f"block {tag} not found in shader_snippets.glsl")
    return m.group(1)


def all_snippets():
    return {k: snippet(k) for k in ("WG1", "WG2", "WF1", "WF2", "WS0", "WS1", "WS2", "WV1", "WV2")}
