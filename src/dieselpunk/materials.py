"""New material ids for the dieselpunk layer: 40..49 + 61 (prop disc).
(The press layer owns 50..60, armour 70..79, rave 80..89; `prop_disc` was 50 before integration.)

Per-vertex channel conventions for these materials (STRIDE-12 layout):
  seed : per-vehicle random in [0,1) (hull), lamp/engine type selector (46/44)
  p0   : hull/airship: unused (0) | prop disc: spin phase in turns [0,1) |
         exhaust: streak length (m) | banner: cloth wave phase
  p1   : hull/airship: variant 0 paint, 1 glazing, 2 dark metal (struts, antennas) |
         prop disc: spin direction +1/-1 | engine_glow/exhaust: intensity 0..1 |
         banner: 0 intact, 1 torn
"""
EAST = 0
WEST = 1

MATERIALS_DP = {
    "hull_east": 40,       # olive / rust painted dural, panel lines + rivets
    "hull_west": 41,       # slate grey painted dural, panel lines + rivets
    "insignia_east": 42,   # decal quad, samples t_insignia_east with uv in 0..1
    "insignia_west": 43,   # decal quad, samples t_insignia_west with uv in 0..1
    "engine_glow": 44,     # emissive: seed<0.5 radial (warm orange), else jet (pale blue-white)
    "airship_skin": 45,    # dark doped fabric, longitudinal seams
    "nav_light": 46,       # seed <0.33 red, <0.66 green, <0.9 white strobe, >=0.9 steady white lens
    "exhaust": 47,         # short emissive streak behind jets, fades along uv.x/p0
    "banner_east": 48,     # cloth, rust field + bone insignia panel
    "banner_west": 49,     # cloth, slate field + off-white insignia panel
    "prop_disc": 61,       # thin square, discarded outside r>1, 3 blades rotating with p0
                           # (was 50: remapped at integration, 50-60 belong to src/press; 61-69 free)
}

HULL = {EAST: MATERIALS_DP["hull_east"], WEST: MATERIALS_DP["hull_west"]}
INSIGNIA = {EAST: MATERIALS_DP["insignia_east"], WEST: MATERIALS_DP["insignia_west"]}
BANNER = {EAST: MATERIALS_DP["banner_east"], WEST: MATERIALS_DP["banner_west"]}

# hull variants (p1)
PAINT, GLAZING, METAL = 0.0, 1.0, 2.0
# engine types (seed of material 44)
RADIAL, JET = 0.2, 0.7
# nav light seeds (material 46)
NAV_RED, NAV_GREEN, NAV_STROBE, NAV_LENS = 0.15, 0.5, 0.8, 0.95
