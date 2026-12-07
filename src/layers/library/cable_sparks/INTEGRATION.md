# cable_sparks — integration notes

Plugin layer (`src/layers/library/cable_sparks/`, discovered by `discover_library`; never imported by hand). Opt-in: built only
when `scene.json::cable_sparks` exists. If the scene has an explicit `layers` list, also add `"cable_sparks"` to it.

## Files

| file | purpose |
|---|---|
| `layer.py` | `CableSparks`: block validation (`validate`), `describe()` (catalog), `fx(t, v)`, `lights(t)` |
| `fx.glsl` | `int lib_cable_sparks_fx(...)` hook (kinds 103, 104) |
| `preview.py` | isolated render (own EGL context, real spliced hooks): `python -m src.layers.library.cable_sparks.preview [--t ...] [--out f.png]` |
| `../_util.py`, `../_preview.py` | shared position / legibility / loop helpers and the preview harness |
| test | `tests/layers_library/test_c7_layers.py` |

## Ids

| kind | id | meaning (vertex channels) |
|---|---|---|
| FX | 103 | spark: small additive point (tall when falling); `p0` intensity, `p1` age 0..1 (white-hot to amber) |
| FX | 104 | glow disc around the arc, additive; `p0` intensity, `seed` shimmer |

No G-buffer material. Seed: `rng(cfg["seed"], 1103)`.

## Block (all parameters live in the scene block; no defaults tied to a place)

`points` [{xy | fwd_m, lat_m; h_m; t_s?}], `bursts_per_loop` (even slots with seed jitter), `burst_s` [lo, hi], `sparks` per burst, `spark_speed_mps` [lo, hi],
`glow_m`, `intensity`, `t_s` (event times, all points; per point `t_s` overrides), `max_lights` (default 4, max 8), `light_radius_m`, `light_intensity`,
`colour` (of the lights; the FX colours are fixed cool white-blue / amber), `legible_px`, `enabled`.

## Placement

Positions: `"xy": [x, y]` (a world point; the scene resolver turns `{"xy": {"place": {...}}}` into it) or `"fwd_m"` / `"lat_m"`
(metres ahead of / right of the camera at t = 0, horizontal). Sizes are raised so every sprite spans >= `legible_px`
art pixels (3 by default, `_util.legible_size`, capped at 6x) at its depth.

## Lights, spots and budget

Group `cable_sparks`: LIGHTS priority 85, TRIM rank 2 (dropped with the dieselpunk engine glows when the 192-point-light cap is exceeded). At most `max_lights` (default 4) are emitted, the strongest first, and only while a flash is above 0.03 (a fraction of a second per burst); 0 spots (SPOTS empty, so the 4-spot cap is untouched).

## Palette (pixel art)

Cold blue-white glow plus white-hot to amber sparks; additive (alpha 0) so the compositor treats it like other flashes.

## Audio

Pairs with the `cable_spark` event recipe (crackle + buzz): give both the same `t_s`.

## Loop

Bursts are placed modulo 15 s; each flash is an exponential decay; `fx` and `lights` at t = 15 equal t = 0 (test).
