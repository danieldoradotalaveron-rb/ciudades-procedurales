# barcelona-sagrada

## Prompt

PROVISIONAL KEYS. Piloto: la Sagrada Família con la ciudad apagada; k1 racimo de torres, k2 hueco a la derecha (explosión), k3 bombardero cruzando.

## Place

- name: Barcelona, Sagrada Família
- origin: 41.40363, 2.17436 (given as --latlon)
- extends: looks/collapse-noir-pixel, regions/barcelona, deliver/ig_story_reel

## Keys

**PROVISIONAL KEYS.** The three silhouettes below are simple shapes drawn by the generator (tower cluster, gap opening to the right, bomber crossing) only to exercise the pipeline. The user delivers the definitive ones; replace `keys/k1..k3.png` and re-run `cli validate` and the key IoU. Their IoU in blocking is 0.36 / 0.32 / 0.39 and is not meaningful.

- `k1`: t = 2.5 s, `keys/k1.png` (black 38.1%)
- `k2`: t = 8.6 s, `keys/k2.png` (black 33.1%)
- `k3`: t = 12.4 s, `keys/k3.png` (black 40.1%)

Times: given by the user.

## Pending decisions

- [ ] Key notes: what each silhouette shows (`keys[].note` in scene.json).
- [ ] Camera: bearing and distance are the template defaults; frame the subject with `cli frame`.
- [ ] On-screen text: the four lines are placeholders (`scene.json` text and `translations.json`).
- [ ] Relief: `dem` with the template's source list; the manifest records the source actually used.

## Changes

- Landmark: `sagrada` (`spire_cluster/sagrada_familia`, role hero, stone), `replaces_osm` by name; camera `orbit_pivot` looks at it (z 70 m) from bearing 210, 950 m.
- Relief: `dem`; ICGC MET2 (2 m) answered, no fallback needed (Copernicus GLO-30 stays in the list).
- Timeline: flash, flare (data, the final render needs one), blackout wave 5.6 s, tower lights fail 7.0 s, explosion at 8.6 s (k2) at a fixed xy in the gap to the right, because `at: {place}` on an event cannot be resolved before OSM exists (engine request).
- Layers: fires, dieselpunk, hero_pass, weather, horizon. crowds (and drones, which needs it) fail without a `crowds` block; armour, press and rave are left to the layout step.

### Change 2026-10-25 14:12

Stages redone: render, post, loops, audio, encode.

(patch JSON omitted from the brief; see git history of scene.json)

### Change 2026-10-25 14:13

Stages redone: render, post, loops, audio, encode.

(patch JSON omitted from the brief; see git history of scene.json)

### Change 2026-10-25 14:15

Stages redone: loops, encode.

(patch JSON omitted from the brief; see git history of scene.json)

### Change 2026-10-25 14:17

Stages redone: render, post, loops, audio, encode.

(patch JSON omitted from the brief; see git history of scene.json)

### Change 2026-10-25 14:19

Stages redone: render, post, loops, audio, encode.

(patch JSON omitted from the brief; see git history of scene.json)

### Change 2026-10-25 17:18

Stages redone: render, post, loops, audio, encode.

- Command: layout
- Touched: 134 key(s) in 11 block(s): press (4 keys: layout); armour (3 keys: fallback_path, direction, road_names); crowds (11 keys: convoy, marches, exclusion_zones, statue_centre, statue_ring_agents, statue_ring_r0_m, +1 more); fires (1 key: large); timeline (1 key); rave (1 key: centre); drones (37 keys: A, B, C, sweep); dieselpunk (57 keys: paths); hero_pass (5 keys: path, bay_s); horizon (6 keys: fresh_t0_s, old, fresh); weather (8 keys: lightning, rain_splash_centre, rain_splash_spread_m, leaflets)
- Skipped crowds.arena: no open space (park or plaza) in frame between the camera and the landmark
- Skipped crowds.fronts: no open space (park or plaza) in frame between the camera and the landmark
- Skipped crowds.streams: no open space (park or plaza) in frame between the camera and the landmark
- Skipped crowds.runner_corridors: no open space (park or plaza) in frame between the camera and the landmark
- Skipped crowds.far_masses: no open space (park or plaza) in frame between the camera and the landmark
- Skipped crowds.bridge: no named OSM bridge stays in the mid/lower frame
- Skipped weather.leaflets.landed: no arena axis to lay the landed leaflets along
- Full patch: `patches/20261025T161852Z-layout.json`

### Change 2026-10-25 17:22

Stages redone: render, post, loops, audio, encode.

- Command: camera-fit
- Touched: 10 key(s) in 1 block(s): camera (10 keys: from, height_m, look_at, yaw_offset_deg, drama)
- Full patch: `patches/20261025T162255Z-camera-fit.json`

### Change 2026-10-25 17:35

Stages redone: render, post, loops, audio, encode.

- Command: apply
- Touched: 1 key(s) in 1 block(s): camera (1 key: look_at)
- Full patch: `patches/20261025T163558Z-apply.json`

### Change 2026-10-25 17:45

Stages redone: render, post, loops, audio, encode.

- Command: apply
- Touched: 2 key(s) in 1 block(s): camera (2 keys: look_at, vfov_deg)
- Full patch: `patches/20261025T164550Z-apply.json`

### Change 2026-10-25 17:55

Stages redone: render, post, loops, audio, encode.

- Command: apply
- Touched: 1 key(s) in 1 block(s): camera (1 key: vfov_deg)
- Full patch: `patches/20261025T165546Z-apply.json`

### Change 2026-10-25 18:05

Stages redone: render, post, loops, audio, encode.

- Command: apply
- Touched: 1 key(s) in 1 block(s): camera (1 key: vfov_deg)
- Full patch: `patches/20261025T170534Z-apply.json`
