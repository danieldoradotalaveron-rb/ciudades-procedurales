# Plane recipes (`presets/planes/*.json`)

One recipe = the content of one depth plane: detail groups, people, events, a few layer blocks and the atmosphere/look it
pairs with. Expanded by `src/planes_lib` (pure Python, no GL): `expand_recipe(name, seed, density=1.0)`.
CLI: `python -m src.planes_lib list [--plane xfg|fg|mid|bg|far]`, `show NAME`, `expand NAME --seed N --density D [--duration-s S]`.
Files starting with `_` are engine fixtures and are never listed.

| plane id | scene.json name | default depth_m (from camera, over the ground) |
| --- | --- | --- |
| `xfg` | extreme_foreground | 2 - 40 |
| `fg` | foreground | 40 - 250 |
| `mid` | midground | 250 - 900 |
| `bg` | background | 900 - 3000 |
| `far` | far | 3000 - 14000 |

## Format

```json
{"_description": "one line for the catalog", "_plane": "fg", "_notes": "free text",
 "details": [{"generator": "rubble_heap", "preset": {"choice": ["small_concrete_heap", "collapsed_masonry_mound"]},
              "count": [8, 16], "on": "open", "scale": [0.9, 1.7], "material": "concrete_broken",
              "spacing_m": {"range": [6, 10]}, "chance": 0.8}],
 "people": [{"kind": "exodus", "preset": "road_flight", "patches": [1, 2], "count": [30, 60], "on": "road"}],
 "events": [{"recipe": "car_fire_burst", "t_frac": [0.45, 0.85]}],
 "pair_atmosphere": {"choice": ["dust_dawn", "reddish_haze"]}, "pair_look": "amber-dusk",
 "layers": {"dust_motes": {"count": {"range": [300, 600]}}}}
```

* Ranges instead of fixed values. Any leaf may be `{"range": [lo, hi]}` (`"int": true` for integers) or
  `{"choice": [...]}`, resolved per seed with `src.details.base.resolve_ranges`. `count`, `patches`, `t_frac`, `t_s`
  are `[lo, hi]` pairs drawn per seed. `scale` and `depth_m`, `x`, `y` stay pairs (the instancer samples inside them), but their
  ends may be range leaves. `chance` (0-1) makes a whole entry optional per seed; `min_density` hides it below a density.
* `density` (0-1) multiplies counts (`details.count`, people `patches`/`count`, `dust_motes.count`) after the random draw, so
  for one seed more density never gives less of anything. Density 0 gives an empty plane. Events are never scaled.
* `details[*]` keys are exactly the A10 instancer's: `generator`, `preset` or `params`, `count`, `depth_m`, `on`
  (any/road/open/lawn), `x`/`y`, `scale`, `yaw`, `spacing_m`, `clear_landmark_m`, `material` (concrete_broken, metal_burnt, cloth,
  glass, wood, ash, metal_painted, plastic). A group's own `depth_m` is a sub-band clipped into the plane band; otherwise the
  plane band is used. Expansion adds `seed` (so two scenes never share shapes) and `plane`.
* `people[*]`: `kind` and `preset` from `src/people`, `patches` = how many separate crowds of that preset, `count` = optional
  people per patch (overrides the preset's own), `on`, optional `depth_m`/`x`/`y` as region hints.
* `events[*]`: `recipe` from `presets/events`, `t_frac` (fraction of the scene duration; with `duration_s` expansion also gives
  `t_s`) or `t_s`. Placement comes from the event recipe's own `place` block.
* `pair_atmosphere` is a name in `presets/atmospheres` (or a choice); `pair_look` a name in `presets/looks`.
  They are suggestions to pair with the plane, spelled this way (not `atmosphere`) so that an engine that merges the
  recipe's `atmosphere` block as a dict never meets a string.
* Keys starting with `_` are documentation and ignored by loaders.

## What the engine consumes today and what it waits for

| Part | Status |
| --- | --- |
| `details` groups (expanded: concrete `count`, `depth_m`, `seed`, `preset`...) | A10 instancer consumes them today as `scene.json::details.groups`. Caveat: A10 loads `presets/details/<gen>/<preset>.json` by taking every top-level key and calls `generate(dict, seed)`, but the C1 presets nest `params` and `generate` takes a `Params` dataclass; A11 should go through `src.details.build(generator, preset, seed)` (or an equivalent adapter) |
| `layers.dust_motes` | A8 plugin layer, consumed today when merged as the scene block `dust_motes` |
| `people` | waits for A11 (region solving from `on`/`depth_m`, calling `src.people.build`) and the A10 billboard path for clothing/poses |
| `events` | waits for A14 for the types that are not engine types; the engine types work today through `src.events_lib.expand(recipe, seed, t_s, ctx)` |
| `pair_atmosphere` | today its `now` merge-patch (`presets/atmospheres`) applies; the per-depth `stack` waits for A13 |
| `pair_look` | usable today (`extends` of a look preset) |

## Recipes

| Recipe | Plane | Uses |
| --- | --- | --- |
| xfg_rubble_and_glass | xfg | rubble_heap, facade_fragment, stain_puddle, dust_motes; dust_dawn / light_shafts_smoke |
| xfg_scattered_belongings | xfg | personal_objects, torn_banner, stain_puddle, individual; cold_fog |
| xfg_cables_and_ash | xfg | fallen_cables, dead_tree, stain_puddle, cable_spark; falling_ash |
| xfg_wet_street_wreckage | xfg | stain_puddle, street_furniture_down, rubble_heap; rain_over_smoke / oil_pall |
| fg_street_after | fg | wrecked_vehicle, street_furniture_down, rubble_heap, fallen_cables, individual, small_group; dust_dawn / reddish_haze |
| fg_barricade_line | fg | barricade, wrecked_vehicle, rubble_heap, patrol, distant_siren; clean_night_embers / dirty_snow |
| fg_exodus_road | fg | personal_objects, wrecked_vehicle, exodus, elderly, children; cold_fog / salt_mist |
| fg_burnt_avenue | fg | wrecked_vehicle, dead_tree, stain_puddle, fallen_cables, car_fire_burst; light_shafts_smoke / reddish_haze |
| mid_crowd_and_fires | mid | rubble_heap, wrecked_vehicle, dense_mass, smoke_column_born; reddish_haze / oil_pall |
| mid_collapsed_block | mid | facade_fragment, rubble_heap, stain_puddle, facade_collapse, dust_wave, aftershock; dust_dawn / falling_ash |
| mid_vigil_square | mid | rubble_heap, street_furniture_down, torn_banner, mourning_group, lantern_bearers, seated; clean_night_embers / cold_fog |
| mid_relief_queue | mid | rubble_heap, wrecked_vehicle, barricade, queue, rubble_clearing, drone_sweep; dust_dawn / rain_over_smoke |
| bg_broken_skyline | bg | facade_fragment, rubble_heap, smoke_column_born; reddish_haze / oil_pall / dust_dawn |
| bg_dead_grove | bg | dead_tree, stain_puddle; salt_mist / cold_fog / dirty_snow |
| bg_drifting_pall | bg | rubble_heap, wrecked_vehicle, drone_sweep, birds_takeoff, smoke_column_born; oil_pall / light_shafts_smoke |
| far_horizon_glow | far | rubble_heap, smoke_column_born, green_flare, distant_siren; reddish_haze / clean_night_embers |
| far_birds_and_siren | far | dead_tree, birds_takeoff, distant_siren, drone_sweep; salt_mist / cold_fog |
| far_blackout_horizon | far | facade_fragment, partial_blackout, smoke_column_born, aftershock; light_shafts_smoke / clean_night_embers |

At bg and far distances the instancer culls anything under half an art pixel, so those recipes scale details up
(8-70x) and lean on events and atmosphere.
