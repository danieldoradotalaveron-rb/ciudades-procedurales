# People library (`src/people`)

Pure, deterministic generators of people and crowds (numpy only, no GL, no engine imports). Output: `list[PersonInstance]`.

```python
from src import people
region = {"polygon": [[0,0],[70,0],[70,45],[0,45]], "exclusions": [[[25,15],[40,15],[40,30],[25,30]]]}
# or {"path": [[0,0],[40,0],[70,25]], "path_width_m": 8}
crowd = people.build("exodus", "road_flight", seed=7, area=region)
x, y, z = people.position_at(crowd[0], t)
```

Kinds (each with >= 3 presets in `presets/people/<kind>/`): individual, small_group, queue, dense_mass, exodus,
mourning_group, rubble_clearing, patrol, children, elderly, lantern_bearers, seated. Palettes: `presets/people/palettes.json`
(muted RGB floats; roles top/bottom/accent). Pose table: `presets/people/poses.json` (`PersonInstance.pose` indexes it).

## Fields (units: metres, degrees, seconds; local frame of the region, Z up)

| Field | Meaning |
| --- | --- |
| `x, y, z` | rest position (centre of the motion); `z` = offset above local ground (engine adds terrain) |
| `heading_deg` | facing / travel direction, 0 = +x, CCW |
| `age`, `height_m` | adult 1.55-1.88, elder 1.50-1.74, child 0.95-1.35 (standing stature) |
| `pose`, `pose_alt` | index into the pose table; `figure_height_m = height_m * height_factor` (seated ~1.0-1.3 m) |
| `clothing` | three RGB float triples (top, bottom, accent) taken from the named `palette` |
| `accessories` | sorted names: backpack, blanket, bag, lantern, cane, suitcase, bundle, flower, hat, scarf, umbrella, shovel, torch, vest, helmet, toy, cart_handle |
| `behaviour`, `phase`, `period_s`, `amp_m`, `speed_mps` | motion, see below |
| `silhouette` | body-build variant 0..5 |
| `scale` | `figure_height_m / 1.8`, the crowds' billboard scale |

## Behaviours (pure functions of `t`, no randomness)

`position_at(inst, t)`, `heading_at`, `pose_at`, `visibility_at`, `walk_phase_at`. All are periodic with `period_s`
(`loop_s` in params snaps every period to `loop_s / k`, so the motion loops exactly) and never leave `amp_m` around
`(x, y)`; `amp_m` is fitted so the whole swept path stays inside the region and outside exclusions.
stand/sit: fixed. wait: sideways sway. shuffle: back and forth along the heading. dig: small back and forth, `pose_at`
alternates `pose`/`pose_alt` each half period. wander: ellipse loop. walk/flee/carry: sawtooth travel along the heading
over `[-amp, +amp]`; it wraps, so multiply alpha by `visibility_at` (fades to 0 at the wrap).

## Instance -> billboard (what the future instancer, A10, needs)

Current crowd convention (read-only reference: `src/crowds/agents.py::vertices`, material 9 in `gbuffer.frag`): one
camera-facing quad per agent, 6 vertices, centred on `(px, py)`, base at `pz`, `w = 0.6*scale`, `h = 1.8*scale`,
uv in metres (0.6 x 1.8; prone: 1.8 x 0.6), vertex attrs `kind = 9` (material), `seed` (hash, drives the albedo),
`p0` = leg-swing phase in [-1, 1], `p1 > 0.5` = prone. Shader albedo today: one dark colour from `seed`.

`people.to_billboard(inst, t)` returns exactly this record:

| Billboard attr | From |
| --- | --- |
| position | `x, y, z` = `position_at(inst, t)` (+ terrain height) |
| `w`, `h` | `0.6*scale`, `1.8*scale` |
| material (`kind`) | 9 |
| `seed` | stable hash in [0, 1) from phase and position |
| `p0` | `walk_phase_at` (sine of stride, scaled by the pose's `swing`, 0 for static) |
| `p1` | 1.0 for the `lying` pose, else 0.0 |
| alpha | `visibility_at` (needs a blend/discard path in the instancer) |

New data the current shader cannot use yet; A10 should add per-instance attributes for them (without them people look
as today): `clothing` (3 RGB: torso, legs, accent -> albedo by uv.y bands), `silhouette_family` (walker, standing,
stooped, crouched, seated, prone: pose-specific outline; today only walker and prone exist), `silhouette` (build
variant), `accessories` (bitmask: backpack/bag/blanket extras on the outline; `lantern`, `torch` also want an emissive
point and a light with TRIM priority), `heading_deg` (mirror the outline left/right against the camera).

## LOD by pixel height

`figure_px_height(height_m, dist_m, vfov_deg, art_height_px)` is the same formula as `src.core.placement.figure_px`.
`lod_for_px_height(px)`: `dot` (< 3 art px: one pixel of the torso colour, no silhouette; skip accessories and motion),
`blob` (3-8: flat one-colour silhouette), `billboard` (8-24: the person billboard with clothing bands), `detail`
(>= 24: plus accessories and pose-specific outline). Merge dense-mass members under 3 px into dots by cell.
