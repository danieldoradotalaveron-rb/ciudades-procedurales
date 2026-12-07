# events_lib

Event recipes as data (`presets/events/*.json`) plus pure functions (numpy only, no GL, no engine imports).

    python -m src.events_lib list | show <recipe> | expand <recipe> --seed N --t S

```python
from src import events_lib as el
evs = el.expand("facade_collapse", seed=4, t_s=6.0, ctx={"xy": [x, y], "taken_ids": existing_ids})
scene["timeline"] += el.strip_private(evs)            # only types the engine validates today
scene["camera"]["drama"]["kicks"] += el.kicks("facade_collapse", 4, 6.0)
el.envelope("facade_collapse", t - 6.0, seed=4)       # light curve in [0, 1]
el.camera_kick("facade_collapse", t - 6.0, seed=4)    # (pos_m, ang_deg)
```

`expand` is deterministic per (recipe, seed). Recipe numbers are `[lo, hi]` ranges drawn with the seed. The first
event carries `_place` (a placement request, with `at_s` set to the event time) and, when something waits for A14,
`_pending`. Both keys are rejected by the scene schema: always `strip_private` before merging. If `ctx.xy` is missing the
events are placed at the origin and `_pending` says to solve `_place` with `src.core.placement.solve`.

Recipe keys: `type`, `params` (dur_s), `envelope` (attack_s, decay_s, peak, shape exp|linear|smooth, flicker),
`camera_kick`, `sound` (description, layers, gain_db, delay_s), `footprint`, `place`, `events` (stages with
`offset_s`, `count`, `gap_s`, `fields` using ranges, `$param`, `{after_s}`, `{near_xy}`, `{rel}`), `pending`,
`_description`, `_notes`.

## What waits for A14 (registered timeline types with light, camera and sound hooks)

| recipe | engine type(s) today | camera kick | pending |
| --- | --- | --- | --- |
| `aftershock` | flash | yes | fx: falling dust particles (needs a registered type); sound: sub rumble |
| `birds_takeoff` | flash | no | fx: bird flock layer (needs a registered type); sound: wings |
| `cable_spark` | flash | no | fx: spark particles at a position (needs a registered type); sound: crackle |
| `car_fire_burst` | explosion | yes | fx: burning-car fire emitter (needs a registered type); sound: tyre pops, fire bed |
| `distant_siren` | flash | no | sound: siren source (needs a registered type) |
| `drone_sweep` | flash | no | fx: drone + moving searchlight along a path (needs a registered type); sound: rotor pass |
| `dust_wave` | flash | no | fx: advancing dust front (needs a registered type); sound: air rush |
| `facade_collapse` | explosion, flash | yes | geometry: facade fragments falling (needs a registered type); fx: dust cloud billboard; sound: collapse/rumble |
| `green_flare` | flare | no | colour: flare is red only, green needs a colour field (needs a registered type); sound: flare hiss |
| `partial_blackout` | blackout_wave | no | sound: hum cut-out |
| `smoke_column_born` | explosion | no | fx: growing smoke column emitter (needs a registered type); sound: ignition and fire bed |

Camera kicks need no new type: they go in `camera.drama.kicks` (see `kicks()`).
Sound is only described for now (`sound` in the recipe); nothing plays it until A14.
