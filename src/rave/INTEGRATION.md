# Rave layer — integration notes

Everything in `src/rave/` is additive; nothing below has been applied to the existing files.
This is the exact list of hooks for whoever owns `render_frame.py`, `renderer.py`, the three
shaders, `pixelart.py` and `scene.json`.

## Files

| file | purpose |
|---|---|
| `placement.py` | film-camera projection helper, candidate scoring, frozen `RAVE_CENTRE` / `RAVE_YAW`, `ground_height()` (the *rendered* lawn height) |
| `crowd.py` | `RaveCrowd(cfg, centre, seed)` — 420 dancers + 22 dogs as billboards, `vertices(t, cam_right, cam_fwd)` |
| `stage.py` | `RaveStage(cfg, centre, yaw, …)` — static sound system / van / truss (`.static`), lasers `dynamic_vertices(t, cam_right)`, additive `fx_vertices(t, cam_pos, cam_right)`, `lights(t)`, `spotlights(t)`, `beam_segments(t)` |
| `shader_snippets.glsl` | blocks [G1][G2] for `gbuffer.frag`, [F1][F2] for `billboard.frag`, [V1][V2][V3] for `volumetric.frag` |
| `preview.py` | standalone EGL harness → `previews/rave_sheet.png`, `previews/rave_film.png`, `previews/rave_motion.png` |

## Ids

| kind | id | meaning (vertex channels) |
|---|---|---|
| material | 80 | dancer billboard 1.0 × 2.4 m, uv metres; `p0` beat phase (+1 while airborne), `p1` variant 0 bob / 1 arms up / 2 pumping / 3 jumper; `seed` build, clothes, phone |
| material | 81 | dog billboard 0.9 × 0.6 m, uv metres; `p0` run phase, `p1` facing ±1; `seed` size + coat |
| material | 82 | stage prop box; `p1` variant 0 speaker (green LED) / 1 van / 2 generator / 3 truss steel / 4 laser head / 5 DJ table; `p0` box height |
| material | 83 | laser beam box (4 faces, no caps); `uv.x` metres along, `p0` length, `p1` intensity |
| material | 84 | laser dot (camera-facing quad at the ground hit), uv 0..1, `p1` intensity |
| material | 85 | strobe lamp box; white for 2 frames via `rave_strobe(u_time)` |
| FX kind | 40 | beam glow ribbon (additive), `uv.x` along 0..1, `uv.y` across, `p0` intensity, `p1` length |
| FX kind | 41 | ground-hit bloom disc (additive), `p0` intensity |
| FX kind | 42 | strobe flash glow disc (additive), `p0` level |

86–89 remain free. Seeds: `rng(cfg["seed"], 83, 1)` crowd, `rng(cfg["seed"], 83, 2)` stage (base 1830).

## Location (see `python -m src.rave.placement`)

`RAVE_CENTRE = (268, -336)`, `RAVE_YAW = 129.2° − 180°` (stage faces the camera along the Champ de Mars axis).
Central lawn of the Champ de Mars, 430 m SE of the tower on the Eiffel → École Militaire axis, 5 m to the SW of
it; 620 m from the camera; 62 m from the barricade fire (310, −290), which sits screen-right of it at (0.80, 0.88).

| t | screen x | screen y | art px | depth | 1.8 m figure |
|---|---|---|---|---|---|
| 0.00 s | 0.476 | 0.880 | (129, 423) | 642 m | 2.5 px |
| 7.50 s | 0.474 | 0.925 | (128, 444) | 598 m | 2.7 px |
| 15.00 s | 0.476 | 0.880 | (129, 423) | 642 m | 2.5 px |

Over the loop the centre stays in x 0.36–0.59, y 0.88–0.93 (camera drift ±22 m ⇒ ±0.12 frame horizontally); the
near edge of the 22 m dance floor never drops below y 0.96. Rationale:

* **In frame / lower-middle third for the whole loop.** With the 7.2° down-pitch and 30° vfov, ground 350–520 m
  away is *below* the frame; 520–700 m lands in y 0.85–0.97. The "middle-right third" at that distance does not
  exist (middle band = 1–5 km). So the only 350–700 m placements are in the lower band, and the loop drift forces
  x ≈ 0.45–0.55 (central lawn) — the side gardens (lat ±75 m) swing out of the middle third at the loop extremes.
* **Dark.** Irradiance proxy from every film light (5 large fires, 60 scattered fires, flare, convoy strobes, lighting.frag
  attenuation), max over the loop: 0.22 (mean 0.17) — a fire-lit street is ≈ 3. The rave's own pool lights give ≈ 1.5–2
  at the floor, so the island is green, not orange. Moving 10 m further from the barricade pushes x below 1/3 at t ≈ 4 s.
* **Plausible.** The lawn where the Champ de Mars hosts concerts; a van can drive on; the quays (Port de la
  Bourdonnais 1243 m, Pont d'Iéna arches 1216–1350 m, Debilly 1349 m) are all > 1.2 km (1.3 px figures) and sit
  within 130 m of the Pont d'Iéna torch chains / 300 m of the explosion, so they fail both (b) and the distance band.
* **Figure size.** 1.8 m = 2.5–2.7 art px; a dancer with arms up (2.3 m) is 3.3 px, a jumper 4 px. The brief's
  "3–6 px" would need 300–480 m, which is below the frame bottom from this camera; in-frame wins.

**Important: the rendered lawn is not `terrain_height`.** `build_ground()` triangulates the Champ de Mars park cap
with earcut over the 63 OSM ring vertices (z = terrain + 0.15 at the vertices only); at the rave that plane floats
**2.6 m above the terrain model** (9.16 m vs 6.53 m). Anything placed with `terrain_height` there is buried under
the park cap — that is why `placement.ground_height()` rebuilds the same cap and interpolates it (falls back to
`terrain_height` off the lawn). Every foot, box, light and beam hit in this layer uses it. Any other layer putting
props on the Champ should too (or the cap should be re-triangulated against the terrain, in which case
`ground_height` agrees automatically since it calls the same `cap_polygon`).

## 1. `src/shaders/gbuffer.frag`

* **[G1]** paste after `fbm()` (uses `hash11`, `hash21`; defines `RAVE_LASER`, `rave_beat`, `rave_strobe`, `rave_dancer`, `rave_dog`, `rave_material`).
* **[G2]** inside `main()`, right before `o_albedo = vec4(albedo, rough);`:

```glsl
else if (mat >= 80 && mat <= 85) {
    if (rave_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
}
```

`thin = 1.0` for 80, 81, 83, 84, 85 and the truss (82/3, 82/4); 0 for the speaker / van / generator / table.
The dancers' green top-light is baked as emission (the billboard normal faces the camera, so lights above the
crowd would not reach it through the deferred pass); it pumps with `rave_beat`.

## 2. `src/shaders/billboard.frag`

* **[F1]** paste after `fireRamp()` (it brings its own `rave_hash11`; only `hash21` exists there).
* **[F2]** inside `main()`, right after `int kind = int(v_mat + 0.5);`:

```glsl
{ vec4 rc; if (rave_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, rc)) { if (dot(rc, rc) < 1e-7) discard; o_color = rc; return; } }
```

All three kinds output alpha 0 → pure additive under the pass's `(ONE, ONE_MINUS_SRC_ALPHA)` blend.

## 3. `src/shaders/volumetric.frag`

* **[V1]** uniforms next to the spot uniforms: `u_nRaveBeams`, `u_raveBeamA[16]`, `u_raveBeamB[16]`, `u_raveCol`, `u_raveScatter`.
* **[V2]** functions after `hazeTau()`: `rave_rayToSegment`, `rave_laser_scatter_step` (the brief's `k·exp(−d²/w²)` per
  march step) and `rave_laser_scatter_ray` (analytic integral of the same gaussian along the whole ray — recommended,
  the 2.5 m-wide glow would otherwise fall between the 40 coarse haze steps and dash).
* **[V3]** just before `col += spotScatter * (0.4 + 0.6*T);`:

```glsl
if (u_nRaveBeams > 0) spotScatter += rave_laser_scatter_ray(u_cam, V, tmax, u_hazeDensity, u_hazeFalloff);
```

(If the per-step form is preferred: `spotScatter += rave_laser_scatter_step(p) * hd * dt;` inside the `HS` loop, and
change the guard to `if (u_nSpots > 0 || u_nRaveBeams > 0)`.)

## 4. `src/rendering/renderer.py`

```python
# gbuffer_pass: the beams are 4-face open boxes and the billboards are single quads -> no culling
if name in ("tower", "drones", "crowd", "chimneys", "props", "convoy", "armour", "rave", "rave_stage"):

# volumetric_pass(..., rave_beams=None): after the spot uniforms
if rave_beams is not None:
    a, b, n = rave_beams
    _set(p, "u_nRaveBeams", int(n))
    if n:
        _set(p, "u_raveBeamA", data=a.tobytes()); _set(p, "u_raveBeamB", data=b.tobytes())
    _set(p, "u_raveCol", (0.10, 1.00, 0.25)); _set(p, "u_raveScatter", 1.0)
else:
    _set(p, "u_nRaveBeams", 0)
```

## 5. `src/render_frame.py`

```python
from src.rave.preview import RAVE_CENTRE, RAVE_YAW
from src.rave.crowd import RaveCrowd
from src.rave.stage import RaveStage

# FrameContext.__init__, after self.drones = DroneSystem(...)
self.rave_crowd = RaveCrowd(cfg, RAVE_CENTRE)
self.rave_stage = RaveStage(cfg, RAVE_CENTRE, RAVE_YAW,
                            cam_dist_m=float(np.linalg.norm(cam0["pos"][:2] - np.array(RAVE_CENTRE))))
# after the static uploads
self.r.upload("rave_stage", self.rave_stage.static)

# render() -- lights (<= 15 more: 8 pool + 1 centre + <= 4 beam hits + 2 strobes on 6 frames)
rp, rc = self.rave_stage.lights(t)
lights = (np.concatenate([fp, lp, tp, vp, rp]), np.concatenate([fc, lc, tc, vc, rc]))

# spots (max 4)
if self.stage != "blocking":
    ds = self.drones.spotlights(t); rs = self.rave_stage.spotlights(t)
    spots = tuple(np.concatenate([a, b]) for a, b in zip(ds, rs))

# dynamic geometry (next to r.upload("drones", ...))
r.upload("rave", np.concatenate([self.rave_crowd.vertices(t, right, fwd),
                                 self.rave_stage.dynamic_vertices(t, right)]), dynamic=True)

# fx pass
r.fx_pass(view, proj, t, np.concatenate([self.fx.vertices(t, cam["pos"], right, up),
                                         self.rave_stage.fx_vertices(t, cam["pos"], right)]))

# volumetric pass
r.volumetric_pass(..., cfg["smoke"]["density"], rave_beams=self.rave_stage.beam_segments(t))
```

Reflection pass: nothing to add (the rave is 390 m from the Seine; `"rave"` need not be in the mirrored `names`).
The volumetric pass keeps the 16 strongest lights by `|colour| × radius`; the rave lights (≈ 2 × 8) never make that
cut next to the fires (≈ 6 × 100), which is fine — the green in the haze comes from the beam snippet and the spot.

Optional config block, read with defaults if absent (`scene.json` need not change):

```json
"rave": { "dancers": 420, "dogs": 22, "heads": 4, "beams_per_head": 8, "spot_mode": 1 }
```

## 6. Light / spot budget

| source | point lights | spots |
|---|---|---|
| fires 5 + 14 + 46, torch clusters ≤ 40, flare 1, convoy ≤ 6 | ≤ 112 | drone B: 1 |
| dieselpunk (engines ≤ 12) | ≤ 12 | airship: 2 |
| press (3 barricades + torch cluster + strobe) | 5 | — |
| **rave** (8 pool + 1 centre + ≤ 4 beam hits + 2 strobes on frames 112-113 / 232-233 / 337-338) | **≤ 15** | **1** (`spot_mode` 1) |
| total | ≤ 144 of 192 | 4 of 4 |

`RaveStage.spotlights(t, mode)`: `0` none, `1` one green cone (cos half-angle from the vertical fan's spread + 3°,
range 260 m, colour laser × 1.6) on head 0 — the default, so drone B (1) + airship (2) + rave (1) = 4; `2` adds head 3
(only if the airship gives one up). The spot also lights the floor / crowd in the deferred pass where the fan points.

## 7. `src/compositor/pixelart.py`

* `THIN_MATS` — add `80, 81, 83, 84, 85` (dancers, dogs, beams, dots, lamps keep 1-px ownership; the 22 % coverage
  rule is what makes the 0.28 m beam boxes read as continuous 1-px lines and the 2.6 px dancers survive).
* `ARCH_MATS` — add `82`.
* `build_palette()` — two new groups:

```python
add([(0.02, 0.10, 0.05), (0.04, 0.24, 0.10), (0.08, 0.45, 0.18),
     (0.16, 0.78, 0.30), (0.45, 0.95, 0.55), (0.80, 1.00, 0.86)], "laser")   # bottle green -> laser green -> mint-white
add([(0.93, 0.97, 0.95), (1.00, 1.00, 1.00)], "strobe")                       # 2-frame white flashes
```

  and include `"laser", "strobe"` in the `"arch"` and `"smoke"` subsets (the lawn, dancers, beams and the stage are
  arch-class; beams crossing the plumes are smoke-class). Add `"laser"` to `"sky"` as well if the FX halos / haze glow
  of beams that end against the sky should stay green instead of snapping to ash grey (low risk: bottle green is far
  from the blue-black sky in Oklab). The LUT caches are keyed by palette length, so they rebuild once.
* `classify()` — nothing: the fire test requires `r > 1.15 g`, so green never becomes `C_FIRE`.

## 8. Audio (follow-up, not edited)

`src/audio/synth.py`: add a distant, muffled 128 BPM kick — 32 hits per loop at `t = k · 0.46875 s`, a 50 Hz sine
pitch-dropping thump ≈ 120 ms, low-passed at 200 Hz, ≈ −26 dB under the mix, rising ≈ 4 dB for the drop section
(beats 16–24, 7.5–11.25 s) and ducked by the explosion at 8.6 s. Pan it to the rave's screen side: x 0.36 → 0.59 over
the loop (slightly left of centre at t = 4 s, slightly right at 11 s), i.e. a slow sine pan with period 15 s so it
closes. Optionally a 1-sample click per strobe frame is *not* recommended (the strobes are visual only).

## 9. Checks done here

* All GLSL blocks compile under `#version 430` (`preview.py` builds them in three programs: forward-lit G-buffer
  materials, billboard FX, fullscreen volumetric).
* Loop closure: `crowd.vertices`, `stage.dynamic_vertices`, `fx_vertices`, `lights`, `spotlights` at t = 15 equal
  t = 0 to float precision. Beat grid 128 BPM = 32/15 Hz (32 beats per loop); sweeps use 1/15 and 2/15 Hz; the
  drop's half-beat scan hashes `floor(2·beat) mod 64`; dog run cycle 3 Hz, tail wag 4 Hz, dog circuits 1 or 2 turns
  per loop, edge dogs sinusoidal arcs at 1/15 Hz.
* Per-frame CPU ≈ 4.6 ms (crowd 2652 verts, beams + dots 816, FX 240, static 870) — negligible GPU cost.
* Dancers: 420 (bounce 0.15–0.35 m, 90 jumpers 0.4–0.6 m airborne on beats 16–24 and 30–32, 20 walkers on closed
  ellipses, drift ≤ 0.35 m at 1–2 cycles per loop). Dogs: 22 (2.2–4.2 m/s mean, peak 4.5).
* Lasers: 4 heads × 8 beams, 12–170 m (ground-hit beams end on the lawn with a dot + a green hit light), beam box
  width 0.85 supersampled px at the rave distance (0.28 m) so every beam rasterises as a continuous 1-art-px line.
