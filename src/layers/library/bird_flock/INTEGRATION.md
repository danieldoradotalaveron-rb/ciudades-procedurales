# bird_flock — integration notes

Plugin layer (`src/layers/library/bird_flock/`, discovered by `discover_library`; never imported by hand). Opt-in: built only
when `scene.json::bird_flock` exists. If the scene has an explicit `layers` list, also add `"bird_flock"` to it.

## Files

| file | purpose |
|---|---|
| `layer.py` | `BirdFlock`: block validation (`validate`), `describe()` (catalog), `fx(t, v)` |
| `fx.glsl` | `int lib_bird_flock_fx(...)` hook (kind 102) |
| `preview.py` | isolated render (own EGL context, real spliced hooks): `python -m src.layers.library.bird_flock.preview [--t ...] [--out f.png]` |
| `../_util.py`, `../_preview.py` | shared position / legibility / loop helpers and the preview harness |
| test | `tests/layers_library/test_c7_layers.py` |

## Ids

| kind | id | meaning (vertex channels) |
|---|---|---|
| FX | 102 | bird silhouette quad (wingspan x 0.55), uv 0..1; `p0` opacity, `p1` wing-beat phase 0..1; `seed` wing amplitude |

No G-buffer material. Seed: `rng(cfg["seed"], 1102)`.

## Block (all parameters live in the scene block; no defaults tied to a place)

`mode` (`wheel` | `takeoff`), `count` (total), `flocks`, `anchor` {xy | fwd_m, lat_m; h_m}, `gap_m` (spacing of extra flocks), `radius_m` + `cycles` (integer orbits per loop; wheel),
`spread_m`, `t_s` (number or list: event time(s); takeoff), `dur_s`, `heading_deg` (0 = to screen right, 90 = away), `speed_mps`, `climb_mps`,
`wingspan_m`, `flap_hz` (rounded to an integer beat count per loop), `intensity`, `legible_px` (default 4), `enabled`.
`t_s` is meant to be the time of a `birds_takeoff` event: compose the scene with the event time; with no `t_s` one time is drawn from the seed.

## Placement

Positions: `"xy": [x, y]` (a world point; the scene resolver turns `{"xy": {"place": {...}}}` into it) or `"fwd_m"` / `"lat_m"`
(metres ahead of / right of the camera at t = 0, horizontal). Sizes are raised so every sprite spans >= `legible_px`
art pixels (3 by default, `_util.legible_size`, capped at 6x) at its depth.

## Lights, spots and budget

0 point lights, 0 spots.

## Palette (pixel art)

Charcoal silhouettes (0.035, 0.037, 0.045): they read against a pale haze and vanish at night, which suits grey-dawn / mist looks.

## Audio

The `birds_takeoff` recipe already carries wing-flutter + cries; this layer adds no sound of its own.

## Loop

Wheel: integer orbits and harmonics. Takeoff: time is taken modulo 15 s from each event time, so a flight crossing the seam is continuous (hidden before / after the event window). `fx(15) == fx(0)` (test).
