"""Material ids, FX kinds and reference colours of the press layer.

Material ids 50-60 (40-47 belong to src/dieselpunk, <=24 to the base scene).
FX kinds: the task sheet asked for 34/35/36 but src/fx/billboards.py already uses
34 (signal flare) and 35 (flare trail); the press kinds therefore start at 37.
Colours are linear albedo, as in gbuffer.frag.
"""

MATERIALS_PRESS = {
    "bronze": 50,        # statue: dark green-brown patina, slight sheen
    "hivis": 51,         # the yellow vest; p0=1 -> front panel sampled from t_vest
    "reflective": 52,    # grey retro-reflective band, high specular
    "pedestal": 53,      # pale grey-beige stone, dirtied; p1=1 -> dark cobble variant
    "graffiti": 54,      # RGBA decal from t_graffiti atlas; p0 = tile index 0..3
    "vest_person": 55,   # human billboard (same silhouette as 9) with hi-vis torso
    "tricolour": 56,     # flag quad grid, colour by u thirds, p0 = wave phase
    "bin": 57,           # dark green wheelie-bin plastic
    "barrier": 58,       # red-white construction barrier (diagonal stripes)
    "scorched": 59,      # burnt car shell / scooters / metal chairs
    "truck": 60,         # CRS water-cannon truck, dark blue-grey; p0=1 roof turret
}

MATERIALS_PRESS["person_vest"] = MATERIALS_PRESS["vest_person"]   # alias
PRESS_MATERIALS = MATERIALS_PRESS                                   # alias used by the geometry modules

FX_PRESS = {
    "gas": 37,           # tear-gas puff: cool white-grey, p0 = alpha(age), p1 = fire warmth
    "spark": 38,         # canister spark / muzzle flash, p0 = intensity
    "jet": 39,           # water-cannon jet segment, p0 = alpha, p1 = position along the jet
}
KIND_GAS, KIND_SPARK, KIND_JET = FX_PRESS["gas"], FX_PRESS["spark"], FX_PRESS["jet"]

# linear albedo reference (also hard-coded in shader_snippets.glsl)
COLORS = {
    "bronze": (0.10, 0.11, 0.09),
    "hivis": (0.72, 0.95, 0.10),     # fluorescent yellow-green; quantises to the "hivis" palette group below
    "reflective": (0.55, 0.56, 0.58),
    "pedestal": (0.46, 0.43, 0.37),
    "bin": (0.05, 0.11, 0.06),
    "barrier_red": (0.70, 0.08, 0.06),
    "barrier_white": (0.80, 0.80, 0.76),
    "scorched": (0.055, 0.05, 0.048),
    "truck": (0.10, 0.12, 0.16),
    "flag_blue": (0.0, 0.14, 0.45),
    "flag_white": (0.85, 0.85, 0.82),
    "flag_red": (0.72, 0.08, 0.10),
    "gas": (0.55, 0.57, 0.58),
}

# palette groups the compositor needs so the accent colours survive quantisation (sRGB)
PALETTE_GROUPS = {
    "hivis": [(0.95, 0.85, 0.08), (0.70, 0.62, 0.05), (0.45, 0.40, 0.04)],
    "tricolour": [(0.05, 0.20, 0.55), (0.90, 0.90, 0.87), (0.80, 0.12, 0.12)],
}

# ids whose pixels must keep 1-px ownership in the pixel-art compositor (THIN_MATS)
THIN_PRESS = {50, 51, 52, 55, 56}

# wind shared with scenes/<slug>/scene.json "smoke" (kept here so the layer has no config dependency)
WIND_DIR = (-0.5, 0.85)
WIND_SPEED = 1.6
