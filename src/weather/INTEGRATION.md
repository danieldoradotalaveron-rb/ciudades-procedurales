# Weather layer — integration notes

Everything in `src/weather/` is additive; nothing below has been applied to the existing files.
Rain, lightning, sky/cloud-deck improvements and propaganda leaflets. Seeds `rng(cfg["seed"], 86, k)` (base 1830).

## Files

| file | purpose |
|---|---|
| `common.py` | ids, loop constants, quad builders, `LightProbe` (cheap CPU brightness from the 5 large fires + flare + blast) |
| `rain.py` | `Rain(cfg)` — 2400 camera-attached streaks (kind 43), 140 splash rings (44), 4 distant sheets (45); `vertices(t, cam_pos, cam_right, cam_fwd, cam_up)` |
| `lightning.py` | `Lightning(cfg)` — `lights(t)` (kind-2 flash light), `bolt_vertices(t[, cam_pos])` (mat 86 ribbons), `sky_flash(t)` (0..1 for `u_sky_flash`), `events` |
| `sky.py` | `sky_uniforms(t, lightning)` → `{"u_sky_flash", "u_cloud_drift"}`, `snippet(tag)`, `PARAMS` |
| `leaflets.py` | `Leaflets(cfg, flights)` — 4 drops (2600 sheets) + close field (2200) kind 46, 2000 landed kind 47; `vertices(t, cam_right, cam_fwd)` |
| `shader_snippets.glsl` | [WG1][WG2] gbuffer.frag, [WF1][WF2] billboard.frag, [WS0][WS1][WS2] lighting.frag, [WS0][WV1][WV2] volumetric.frag |
| `preview.py` | standalone EGL harness → `previews/weather_sheet.png`, `previews/weather_film.png`, `previews/weather_motion.png` (+ loop-closure report) |

## Ids

| kind | id | meaning (vertex channels) |
|---|---|---|
| material | 86 | lightning bolt ribbon (camera-facing, thin class); `uv.x` across, `uv.y` along a segment; `p0` along-fraction (0 top .. 1 tip); `p1` brightness (frame envelope × fade into the deck / at the tip); `seed` bead pattern |
| FX kind | 43 | rain streak: quad along the fall vector, `uv.y` 0 head (bottom) .. 1 tail; `p0` light factor; `p1` alpha scale (distance fade × strength) |
| FX kind | 44 | rain splash ring on the ground (world-aligned quad, 1.6 m); `p0` light factor; `p1` age 0..1 |
| FX kind | 45 | rain sheet: huge camera-facing quad 1.8–4.6 km away; `p0` opacity; `p1` integer scroll cycles per loop |
| FX kind | 46 | falling leaflet (camera-facing quad, 0.3 × 0.2 m × 3.5 far / × 4 close); `p0` tumble phase 0..1; `p1` = light factor (< 9.5) + 10 × faction (0 EAST, 1 WEST) |
| FX kind | 47 | landed leaflet (world-aligned ground quad, 1.0 × 0.7 m × 0.8–1.3); `p1` as 46 (gust skid folds into the light factor) |

Materials 87–89 remain free.

## 1. `src/shaders/gbuffer.frag`

* **[WG1]** after `fbm()`: `weather_material()` (mat 86 only; emission `WX_BOLT_COL` core ×9 + halo, `thin = 1`).
* **[WG2]** inside `main()` before `o_albedo = vec4(albedo, rough);`:

```glsl
else if (mat == 86) {
    if (weather_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
}
```

## 2. `src/shaders/billboard.frag`

* **[WF1]** after `fireRamp()` (brings `wx_hash11`, `wx_tnoise`, `wx_leaflet_paper`, `weather_fx`; needs only `hash21`).
* **[WF2]** inside `main()` right after `int kind = int(v_mat + 0.5);` (before or after the rave line, they are disjoint):

```glsl
{ vec4 wc; if (weather_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, wc)) { if (wc.a < 0.003) discard; o_color = wc; return; } }
```

All five kinds output premultiplied `(rgb*a, a)` for the pass's `(ONE, ONE_MINUS_SRC_ALPHA)` blend. Kind 47 writes alpha 1
(opaque paper on the ground). Kind 43's alpha is `0.6 * light - 0.01` → exactly 0 where nothing lights the drop.

## 3. `src/shaders/lighting.frag` (sky)

* **[WS0]** uniforms `u_sky_flash`, `u_cloud_drift` next to `u_flash`.
* **[WS1]** after `fbm()`: tileable noise + `weather_sky(col, dir, deck, fireUnder, time)`.
* **[WS2]** at the end of `skyColor()`, just before `return col;` (after the `flashTint()` line):

```glsl
col = weather_sky(col, dir, deck, fire * (0.6 + 0.4*w1), u_time);
```

(`deck`, `fire`, `w1` are skyColor's own locals.) It adds the 2-octave underside detail (troughs darker, lobes catching the
fire under-light), a faint horizon glow (0.02 ash-warm, under the deck) and the cold lightning sheet. The detail layer drifts
exactly one tile period per loop via `u_cloud_drift = t / 15` (the legacy `u_time*0.004` drift of the coverage fbm is still
there; it moves 0.06 units per loop and is hidden by the 42-frame loop dissolve).

## 4. `src/shaders/volumetric.frag`

* **[WS0]** the same two uniforms.
* **[WV1]** after `hazeTau()`: `wx_tnoise_vol`, `weather_curtain(uv, tmax, time)`.
* **[WV2]** in `main()` just before `o_vol = vec4(col, T * (1.0 - hazeA*0.0));` — far rain curtains (vertical streak noise
  in the haze of rays longer than 0.9–3.5 km, 3 periods per loop) + the strike's cold light on the haze.

## 5. `src/rendering/renderer.py`

```python
# gbuffer_pass: the bolt ribbons are single quads -> no culling
if name in ("tower", "drones", "crowd", "chimneys", "props", "convoy", "armour", "rave", "rave_stage", "bolt"):

# lighting_pass(..., weather=None) and volumetric_pass(..., weather=None): after u_flash
for k, v in (weather or {"u_sky_flash": 0.0, "u_cloud_drift": 0.0}).items():
    _set(p, k, float(v))
```

## 6. `src/render_frame.py`

```python
from src.weather.rain import Rain
from src.weather.lightning import Lightning
from src.weather.leaflets import Leaflets
from src.weather.sky import sky_uniforms

# FrameContext.__init__, after self.flights = FlightSystem(...)
wc = cfg.get("weather", {})
self.weather_on = bool(wc.get("enabled", True))
if self.weather_on:
    self.rain = Rain(cfg)
    self.lightning = Lightning(cfg)
    self.leaflets = Leaflets(cfg, self.flights)

# render() -- lights: the strike light is kind 2 (same channel as the blast); 1 light on 7 frames only
xp, xc = self.lightning.lights(t) if self.weather_on else (np.zeros((0, 4), np.float32),) * 2
lights = (np.concatenate([fp, lp, xp, tp, vp, ap, kp, pp, rp, qp]), np.concatenate([fc, lc, xc, tc, vc, ac, kc, pc, rc_, qc]))
#              ^ right after the fires so it is never the one dropped by the 192 cap; it also makes the
#                volumetric's top-16 cut on its strike frames (|col| 2.5*1.6 x r 800 >> any fire)

weather = sky_uniforms(t, self.lightning) if self.weather_on else None

# dynamic geometry
if self.weather_on:
    r.upload("bolt", self.lightning.bolt_vertices(t, cam["pos"]), dynamic=True)      # empty on 444 of 450 frames

# lighting / volumetric passes: pass weather=weather (both; see 5.)

# fx pass: leaflets before the rave glow, RAIN LAST (nearest to the camera, drawn on top of everything)
fx_parts = [self.fx.vertices(t, cam["pos"], right, up), self.crowd.clash_fx(t, cam["pos"], right),
            self.press["fx"](t, cam["pos"], right)]
if self.rave_on: fx_parts.append(self.rave_stage.fx_vertices(t, cam["pos"], right))
if self.weather_on:
    fx_parts.append(self.leaflets.vertices(t, right, fwd))
    fx_parts.append(self.rain.vertices(t, cam["pos"], right, fwd, up))
r.fx_pass(view, proj, t, np.concatenate(fx_parts))
```

The FX pass is depth-tested against the G-buffer, so the far leaflet columns and rain sheets are occluded by the tower /
buildings correctly; the near rain streaks (10–120 m) are in front of everything. The bolt is 3–5 km away behind the
far city: `names` of the reflection pass need not include `"bolt"`.

Optional config block (read with defaults if absent; `scene.json` need not change):

```json
"weather": { "enabled": true, "rain_streaks": 2400, "rain_light": 0.05, "rain_strength": 1.0, "rain_wind_mult": 2.5,
             "rain_splashes": 140, "leaflets_close": 2200, "leaflets_landed": 2000,
             "leaflet_far_scale": 3.5, "leaflet_close_scale": 4.0, "leaflet_wind_mult": 1.6 }
```

## 7. Light budget

| source | point lights | frames |
|---|---|---|
| **lightning** (kind 2, pos = strike xy at z 560, radius 800 m, colour (0.62,0.72,1.0) × 2.5 × envelope) | **1** | 134-136, 356-358, 408 → 7 of 450 |

Total stays ≤ 145 of 192 on the 7 frames, ≤ 144 otherwise. On the strike frame the kind-2 path in lighting.frag puts
specular glints on wet surfaces / windows exactly like the 8.6 s blast (×1.6); if that reads too strong in the film,
halve `Lightning.LIGHT_I` (2.5) — the visible flash comes mostly from `u_sky_flash` on the deck and the haze.
No spots.

## 8. Thunder timings (for the audio agent)

| event | kind | t (frame) | position (x,y) | distance from camera | physical arrival t + d/343 | in-loop | cinematic suggestion |
|---|---|---|---|---|---|---|---|
| A | strike (bolt + sheet, 3 frames) | 4.467 s (134-136) | (−1576, 1489) | 3.21 km | 13.78 s | 13.78 s | 7.45 s (t + 3.0) |
| B | strike (bolt + sheet, 3 frames) | 11.867 s (356-358) | (−2051, 3037) | 4.71 km | 25.55 s | 10.55 s | 14.45 s (t + 2.6, rolls over the loop point) |
| C | intra-cloud flicker, 1 frame | 13.600 s (408) | (−2829, 3564) | 5.60 km | 29.93 s | 14.93 s | — (no thunder, or a very low distant roll) |

Frame envelope: strike frame 1 `(bolt 1.0, sky 1.0, light 1.0)`, frame 2 `(0.32, 0.42, 0.38)`, frame 3 re-strike
`(0.72, 0.68, 0.62)`; flicker `(0, 0.26, 0.22)`. Both strikes are ≥ 2.6 s away from the 0.55 s flash and the 8.6 s blast.
Physical delays are 9–14 s; a 2.5–4 s delay is the usual cinematic cheat — either is documented above, pick one.
Rain bed: continuous, with the near streaks implying ~8.5 m/s drops; the splash cycle is 0.417 s.

## 9. `src/compositor/pixelart.py` (palette)

* `THIN_MATS` — add `86` (the 1.3 art-px bolt core keeps 1-px ownership; it must not be averaged into the sky).
* `build_palette()`:

```python
add([(0.14, 0.15, 0.17), (0.30, 0.32, 0.36), (0.52, 0.55, 0.60), (0.74, 0.77, 0.82)], "rain")   # near-neutral pale ramp
```

  include `"rain"` in the `"sky"`, `"smoke"` and `"arch"` subsets (streaks cross all three classes). Without it the faint
  grey streaks snap to the nearest sky indigo and vanish.
* leaflets map onto the existing `"bone"` (EAST paper) and `"slate"` / `"white"` (WEST paper, ink) groups; fire-lit sheets
  fall into the warm `"fire"` low ramp — nothing to add.
* the bolt maps onto `"strobe"` (0.93,0.97,0.95 / white) — add `(0.72, 0.82, 1.00)` to `"blue"` if the cold core should
  stay blue after the LUT; the cold sheet on the deck is low-value and lands in the sky indigos as intended.
* `classify()` — nothing: the bolt's `b > r` so it is never `C_FIRE`.

## 10. Searchlights, lasers and rain (suggested, not done)

Rain is only visible where light reaches it. The CPU factor covers the fires, the flare and the blast (`LightProbe`) plus a
screen-space term near the projected fire columns (`Rain._screen_cheat`). For the airship / drone searchlight cones and the
rave lasers the cheap route is a uniform in billboard.frag:

```glsl
uniform int  u_nSpots; uniform vec4 u_spotPos[4]; uniform vec4 u_spotDir[4]; uniform vec4 u_spotCol[4];   // same as lighting.frag
// in kind 43, before `a` is computed:
for (int i = 0; i < u_nSpots; i++) {
    vec3 L = u_spotPos[i].xyz - v_pos; float d = length(L); L /= d;
    float cone = smoothstep(u_spotDir[i].w, mix(u_spotDir[i].w, 1.0, 0.45), dot(-L, normalize(u_spotDir[i].xyz)));
    light += dot(u_spotCol[i].rgb, vec3(0.33)) * cone / (1.0 + d*d / (u_spotPos[i].w*u_spotPos[i].w*0.3)) * 2.0;
}
```

(`fx_pass` would then receive `spots` and set the four uniforms like `lighting_pass`.) The near rain volume is 10–120 m
from the camera, so only a cone sweeping the camera itself lights it; the real payoff is the far rain *sheets* (kind 45)
and the leaflets crossing the drone-B beam at 9.5–12 s, which the same loop handles if `light` is added to kinds 45/46.

## 11. Loop closure

* Rain streaks: camera-frame coordinates (yaw / pitch are constant, the camera only translates on its closed circle),
  `u(t) = wrap(u0 − v t, L)`, `L = v · 15 / 2` → every streak falls through its own band exactly twice per loop. Lateral /
  depth are static (the drawn slant uses the true wind vector). Splashes: 36 cycles / loop, re-seeded per cycle index.
  Sheets: tileable noise scrolled an integer number of periods.
* Lightning: frame-indexed (`floor(t·30 + 0.5) mod 450`), channel geometry fixed per event.
* Leaflets: band length `L = v · 15` per sheet (one cycle per loop, alpha fades over the first / last 15 % of the band so
  the wrap is invisible); glide 2 Hz = 30 cycles, spiral 3 cycles, tumble 15–45 cycles, gusts 2 cycles per loop.
* Sky: `u_cloud_drift = t / 15` drives tileable noise by one period; curtains 3 periods.
* `preview.closure_report()`: max |vertex(t=15) − vertex(t=0)| is **0.0** for rain, leaflets, bolt, lights and sky_flash on
  every geometry channel; the light-factor channels differ (1.6) only because the film's own barricade fire grows 2–5 s and
  the blast decays 12–14.6 s (not periodic by design, covered by the 42-frame HDR loop dissolve).

## 12. Cost

Per frame CPU (measured, RTX 5070 Ti box): rain 1.9 ms (2400 streaks + 140 splashes + 4 sheets = 15 k verts), leaflets
3.8 ms (4800 falling + 2000 landed = 41 k verts, two probe evaluations), lightning 0.3 ms on strike frames (576 verts),
0 otherwise. ≈ 6 ms total, ~56 k FX vertices; GPU cost negligible (thin quads, early `discard`).

## 13. Checks done here

* All GLSL blocks compile under `#version 430` (`preview.py`: [WG1] forward-lit, [WF1] billboard, [WS0]+[WS1]+[WS2] in a
  copy of lighting.frag's `skyColor`, [WS0]+[WV1]+[WV2] in a volumetric-style fullscreen program).
* `previews/weather_film.png` (film camera t = 2.0 / 4.467 strike / 7.5 / 12.0, 540×960 art px): rain reads only against
  the fire-lit ground and columns (zero alpha over the black sky), the bolt is a 1-px crack between the deck lobes, the
  leaflet columns are pale specks under the bomber tracks and over the Champ de Mars crowd.
* `previews/weather_sheet.png`: rain parallax around a single lamp, bolt + deck flash (frames 134 / 135, 14° lens),
  close leaflet field, landed leaflets + splash rings, loop-closure |t=15 − t=0| of the film view with the film's fire
  flicker frozen.
* `previews/weather_motion.png`: frames 225 / 226 / 227 crops over the crowd + |diff| ×4.
