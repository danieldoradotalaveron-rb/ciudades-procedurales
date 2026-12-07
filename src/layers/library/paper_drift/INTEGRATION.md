# paper_drift — integration notes

Plugin layer (`src/layers/library/paper_drift/`, discovered by `discover_library`; never imported by hand). Opt-in: built only
when `scene.json::paper_drift` exists. If the scene has an explicit `layers` list, also add `"paper_drift"` to it.

## Files

| file | purpose |
|---|---|
| `layer.py` | `PaperDrift`: block validation (`validate`), `describe()` (catalog), `fx(t, v)` |
| `fx.glsl` | `int lib_paper_drift_fx(...)` hook (kind 101) |
| `preview.py` | isolated render (own EGL context, real spliced hooks): `python -m src.layers.library.paper_drift.preview [--t ...] [--out f.png]` |
| `../_util.py`, `../_preview.py` | shared position / legibility / loop helpers and the preview harness |
| test | `tests/layers_library/test_c7_layers.py` |

## Ids

| kind | id | meaning (vertex channels) |
|---|---|---|
| FX | 101 | paper sheet quad, uv 0..1; `p0` brightness x end-fade, `p1` tint 0 (cream) .. 1 (grey newsprint); `seed` outline / ruling |

No G-buffer material. Seed: `rng(cfg["seed"], 1101)`.

## Block (all parameters live in the scene block; no defaults tied to a place)

`count`, `wind_deg` (0 = to screen right, 90 = away), `wind_mps`, `bands` [{depth_m, share}] (or `near_m`/`far_m`), `height_m` [lo, hi],
`height_ref` (`ground` | `camera`; use `camera` for a camera far above the street), `size_m`, `flutter` 0-1, `gust` {amp_m, cycles, lift_m},
`intensity`, `colour`, `legible_px`, `centre` [x, y] + `radius_m` (gather around a point instead of the camera frame), `enabled`.
The plane recipes scale `count` with density.

## Placement

Positions: `"xy": [x, y]` (a world point; the scene resolver turns `{"xy": {"place": {...}}}` into it) or `"fwd_m"` / `"lat_m"`
(metres ahead of / right of the camera at t = 0, horizontal). Sizes are raised so every sprite spans >= `legible_px`
art pixels (3 by default, `_util.legible_size`, capped at 6x) at its depth.

## Lights, spots and budget

0 point lights, 0 spots. Unlit, drawn with the premultiplied FX blend (intensity ~0.3-0.5 keeps scraps dim, never highlights).

## Palette (pixel art)

Pale grey-cream scraps; the compositor classes them with the other FX. At 3 art px a sheet is a 1-2 px light speck: it reads as debris, not as a leaflet, which is intended.

## Audio

Nothing (a soft paper rustle could be tied to `gust` by the sound layer; not implemented).

## Loop

Every sheet follows a wind track of speed x (15 s / k) with k = 1-3 cycles per loop and a smoothstep alpha fade over the first / last 15 % of the track; gust, sway, bob and tumble are integer harmonics. `fx(15) == fx(0)` (test).
