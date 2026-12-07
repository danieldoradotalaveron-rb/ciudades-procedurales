# Horizon layer (distant nuclear detonations) — integration notes

Everything in `src/horizon/` is additive; nothing below has been applied to the existing files.
Two old mushroom clouds on the horizon, one fresh detonation per loop at 10.2 s with its flash on the sky,
the haze and the far facades. Seeds `rng(cfg["seed"], 87, k)` (base 1830). Reserved: **material 87** (kept
free, nothing uses it yet), **FX kinds 49–51**.

## Files

| file | purpose |
|---|---|
| `common.py` | ids, loop constants, `facing_quads` / `oriented_quads`, `snippet(tag)` |
| `detonations.py` | `Horizon(cfg)` — `vertices(t, cam_pos, right, up)`, `lights(t)`, `sky_flash(t)`, `uniforms(t)`, `apply_uniforms(prog, u)`, `events()`, `describe()` |
| `shader_snippets.glsl` | [HF1][HF2] billboard.frag, [HS0][HS1][HS2][HL1] lighting.frag, [HS0][HV2] volumetric.frag |
| `preview.py` | standalone EGL harness → `previews/horizon_sheet.png`, `previews/horizon_film.png`, `previews/horizon_motion.png` + closure report |

## Ids and vertex channels

| kind | id | meaning |
|---|---|---|
| FX | 49 | **mushroom cloud**: camera-facing quad anchored at its base (`uv.y` 0 horizon .. 1 top); `seed` shape; `p0` boil phase 0..1 (1 cycle / loop); `p1 = floor(opacity·1000) + maturity` (maturity 0 young, hot .. 0.999 old, cold) |
| FX | 50 | **fireball dome**: centred camera-facing quad; `p0` age 0..1 over 1.2 s (pinpoint < 0.07, white → yellow → deep orange, fades 0.72–1); `p1` brightness |
| FX | 51 | **deck ring**: world-xy quad 2.6 km wide at z = DECK_Z − 35 over the detonation; `p0` age 0..1 over 2.2 s; `p1` brightness (additive, faint) |

All three write premultiplied `(rgb·a, a)` for the fx pass's `(ONE, ONE_MINUS_SRC_ALPHA)` blend; the ring has alpha 0 (pure light).

## Where things are (world = local metric frame, screen = fraction of the 540×960 art grid, t = 0)

| what | screen (x, y) | billboard (x, y, z) m, 11.5 km | true position | size |
|---|---|---|---|---|
| old cloud W "Mantes / Vexin" | (0.072, 0.272), rows 249–275 | (−7677, 7103, 85) | (−26897, 25347), 38 km | 26 art px tall |
| old cloud NNW "Montmorency / Roissy" | (0.842, 0.277), rows 257–275 | (−5657, 8794, 85) | (−29565, 45134), 55 km | 18 art px |
| fresh detonation (10.2 s) | (0.173, 0.276) | (−7450, 7336, 85) | (−27558, 27533, 1500), 40 km | dome ≤ 20 px, young cloud 10 → 22 px |

The billboards sit at `RENDER_D = 11.5 km` (inside the 14 km far plane, behind the 9.5 km far-city band) and are
scaled to the apparent size wanted; their base is 85 m up so the stem clears the 3–9 km skyline (rows ~272–290).
The camera's 22 m loop circle moves them < 0.01 px. Nothing is behind the tower (x 0.5), over the text block
(rows 587–776 art / 1174–1553 output), or on the lightning positions (A: x 0.21 y 0.22 at 4.467 s; B: x 0.73 y 0.23 at 11.867 s).

## Timeline of the fresh detonation (t0 = 10.2 s, frame 306; loop-wrapped, so t = 15.x behaves like 0.x)

| age | t | frames | what |
|---|---|---|---|
| 0 – 0.07 s | 10.20–10.27 | 306–308 | white-hot pinpoint (kind 50 `pin`), light at peak (white ×14) |
| 0 – 1.2 s | 10.2–11.4 | 306–342 | dome grows, white → yellow → deep orange, rises 10 → 42 % of the cloud height; fades 0.86–1.2 s |
| 0.2 – 1.9 s | 10.4–12.1 | | light turns orange (×7) and decays e-fold 0.45 s; dropped under 0.15 → **light frames 307–363 (57)** |
| 0.1 – 2.3 s | 10.3–12.5 | 309–375 | ring on the deck underside (kind 51), expanding, fading |
| 1.0 – 4.5 s | 11.2–14.7 | 336–441 | young stem + cap (kind 49, maturity 0 → 0.55, height 45 → 100 %), opacity in 1.0–1.3 s, out 3.2–4.5 s |
| ≥ 4.5 s | ≥ 14.7 | 441–449, 0–305 | nothing: frame 450 == frame 0 |

`u_nuke_flash.z` follows the light envelope normalised to 1 (peak 0.2 s, then orange decay); `.w` (warmth) 0 → 1 over 0.08–0.5 s.
Lightning B (frames 356–358) falls in the orange tail (strength ≈ 0.1): no collision, two kind-2 lights on those 3 frames.

## 1. `src/shaders/billboard.frag`

* **[HF1]** after `fireRamp()` (needs only `hash21`).
* **[HF2]** inside `main()` right after `int kind = int(v_mat + 0.5);` (disjoint from the rave / weather / press lines):

```glsl
{ vec4 hc; if (horizon_fx(kind, v_uv, v_seed, v_p0, v_p1, u_time, hc)) { if (dot(hc, hc) < 1e-7) discard; o_color = hc; return; } }
```

## 2. `src/shaders/lighting.frag`

* **[HS0]** uniforms `u_nuke_flash`, `u_nNukeGlow`, `u_nuke_glow[3]` next to `u_flash`.
* **[HS1]** after `fbm()`: `horizon_sky(col, dir, deck)` — persistent faint ember glow domes under the two old clouds
  (azimuthal lobe `pow(c, 400)`, dies within ~2° of elevation) and the fresh flash: a tight azimuthal lobe (`pow(c, 110)`,
  ~±8°) on the deck underside, a tighter horizon band, and a whisper over the whole deck. Only that side of the sky lights up.
* **[HS2]** at the end of `skyColor()`, just before `return col;` (after `flashTint()` and the weather line if present):

```glsl
col = horizon_sky(col, dir, deck);
```

* **[HL1]** inside the light loop, right after `else att = min(att, 0.30);` — the hierarchy guard:

```glsl
if (kind == 2 && r > 5000.0) att *= smoothstep(1500.0, 4000.0, depth);   // horizon detonation: far facades only
```

  The flash light is a kind-2 light (same channel as the 8.6 s blast and the lightning: no range cut-off, glass glints ×1.6)
  placed at its **true** position (40 km, z 1.5 km) with radius 6 km, so inverse-square alone barely discriminates near
  from far (att 0.022 at the camera vs 0.037 on the 3 km skyline). The guard keys on its radius (> 5 km: nothing else in the
  film comes close; the lightning uses 800 m, the blast 288 m) and on the fragment's view `depth`: zero under 1.5 km (tower,
  crowd, quays, statue, rave), full beyond 4 km. Result: the NW-facing far facades and the pane glints gleam white for
  6 frames and orange for ~1 s, the foreground does not react. Alternative with the same effect: multiply by the
  aerial-perspective factor `ap` (computed later in `main()`; move it up).
* Water (optional): the streak loop also sees the light (`r ≥ 30`). With `al` ≈ 35 km the streak term is ~0.04 on the
  peak frame — a faint white sheen on the Seine for 0.2 s, physically right. To suppress: `if (r > 5000.0) continue;` there.

## 3. `src/shaders/volumetric.frag`

* **[HS0]** the same three uniforms.
* **[HV2]** in `main()` just before `o_vol = vec4(col, T * (1.0 - hazeA*0.0));` — the flash lights the haze on its side
  (`pow(c, 110)` lobe × `hazeA`: long rays only), plus the old clouds' glow in the far haze (rays > 3 km).
* `smokeLight()` (optional hierarchy tweak): the kind-2 branch gives the far flash `att = min(1/(1+d²/(r²·2.5)), 0.35)` ≈ 0.053
  at 40 km → the plumes' NW sides go pale by ~0.2 on the peak frame (the 8.6 s blast gives 0.29 at its peak). If that
  competes with the fires, add `if (r > 5000.0) att *= 0.4;` inside the `kind == 2` branch.

## 4. `src/rendering/renderer.py`

```python
# lighting_pass(..., weather=None, horizon=None) and volumetric_pass(..., horizon=None): after u_flash
from src.horizon.detonations import Horizon
Horizon.apply_uniforms(p, horizon or {"u_nuke_flash": (1.0, 0.0, 0.0, 0.0), "u_nNukeGlow": 0, "u_nuke_glow": np.zeros((3, 4), np.float32)})
```

(`apply_uniforms` skips names the compiler dropped; `u_nuke_glow` is written as 3×vec4 bytes.)

## 5. `src/render_frame.py`

```python
from src.horizon.detonations import Horizon

# FrameContext.__init__, after self.flights = FlightSystem(...)
hzc = cfg.get("horizon", {})
self.horizon_on = bool(hzc.get("enabled", True))
if self.horizon_on:
    self.horizon = Horizon(cfg)

# render() -- lights: right after the fires so the 192 cap never drops it; 1 light on 57 frames only
hp, hc = self.horizon.lights(t) if self.horizon_on else (np.zeros((0, 4), np.float32),) * 2
lights = (np.concatenate([fp, lp, hp, xp, tp, vp, ap, kp, pp, rp, qp]), np.concatenate([fc, lc, hc, xc, tc, vc, ac, kc, pc, rc_, qc]))
#   (xp/xc = the weather lightning if that layer is in; otherwise drop them)
horizon = self.horizon.uniforms(t) if self.horizon_on else None

# lighting / volumetric passes: pass horizon=horizon (both; see 4.)

# fx pass: the horizon quads FIRST (farthest, drawn under flames / wisps / leaflets / rain)
fx_parts = []
if self.horizon_on:
    fx_parts.append(self.horizon.vertices(t, cam["pos"], right, up))
fx_parts += [self.fx.vertices(t, cam["pos"], right, up), self.crowd.clash_fx(t, cam["pos"], right), self.press["fx"](t, cam["pos"], right)]
...
r.fx_pass(view, proj, t, np.concatenate(fx_parts))
```

Pass order (checked in `render_frame.render`): gbuffer → lighting (sky) → **fx pass** (depth-tested against the G-buffer,
depth writes off) → volumetric (half-res, composited over by `composite_volume`). So the mushroom quads are drawn over the
sky but behind the tower / far-city pixels, and the smoke plumes + haze of the volumetric pass are composited **on top** of
them: the left fire column's plume occludes the W cloud exactly as the brief asks, and the 11.5 km of haze
(hazeA ≈ 0.55 on those rays) desaturates them. The volumetric top-16 light sort (`|col|·r`) always keeps the flash light
(14 × 1.7 × 6000 ≫ any fire) while it is on. `u_lightPos` of the volumetric gets the true 40 km position: fine.

The reflection pass needs nothing (the clouds are above the water's reflected horizon by < 30 px; add
`r.fx_pass`-style quads to it only if a mirrored copy is wanted — not recommended, the river is streaked anyway).

Optional config block (read with defaults; `scene.json` need not change):

```json
"horizon": { "enabled": true, "fresh_t0_s": 10.2, "light_mult": 1.0, "sky_mult": 1.0 }
```

## 6. Light budget

| source | point lights | frames |
|---|---|---|
| **fresh detonation** (kind 2, true pos (−27558, 27533, 1500), radius 6000 m, white (0.95,0.97,1.0)×14 → orange (1.0,0.52,0.2)×7·e^(−(a−0.2)/0.45)) | **1** | 307–363 → 57 of 450 |

With the weather layer in: ≤ 146 of 192 on frames 356–358 (both kind-2 lights), ≤ 145 otherwise. No spots.
Persistent clouds cost no lights (their glow domes are the `u_nuke_glow` sky term).

## 7. Palette notes (`src/compositor/pixelart.py`)

* The FX pixels are not in the G-buffer, so the compositor classifies them as whatever the G-buffer says underneath — **sky**
  for the clouds. The cold body (0.011, 0.010, 0.017 pre-haze → ~0.02 after haze) and the lobes land in the sky indigos /
  ash greys on their own. The ember band under the cap (≈ 0.62,0.17,0.045 × 0.3 × 0.45 ≈ 0.08 for the old clouds,
  × 1.9 for the young one) must be able to snap to a **dull red-orange**: if the "sky" subset has no warm low ramp, add
  `(0.30, 0.12, 0.06), (0.52, 0.20, 0.08)` ("ember") to it (or include the low end of `"fire"` in `"sky"`).
* The dome and the pinpoint map onto the fire ramp / `"strobe"` white: nothing to add. The dull-red fading stage (13–14.7 s)
  needs the same ember ramp as above.
* `THIN_MATS`: nothing (no new material is rendered; 87 stays reserved).

## 8. Composition rules (keep when re-placing)

1. Hierarchy: tower > fires / smoke > crowd / statue / rave > aircraft > **horizon**. The clouds are darker than the horizon
   sky with one dim ember line; the fresh dome peaks at ~0.3 of a flame's HDR value and only for 2 frames at white.
2. Never behind the tower (x 0.40–0.60), never over the text block (rows 587–776), never on a lightning strike position.
3. Off-axis: left cloud behind the left column's smoke (partly veiled is the point), right cloud behind the city, fresh
   one on the left third so the flash lights the left sky while the rave's green lasers own the right.
4. Just above the horizon (bases row ~275, tops ≥ row 249) — under the deck's painted underside, which swallows the tops.
5. Max 3 old clouds (`Horizon.OLD`; `u_nuke_glow[3]`). Keep heights 12–30 art px; bigger reads as near, not far.

## 9. Audio cue (for the audio agent)

* The fresh flash is **silent**: 40 km / 343 m s⁻¹ = 117 s — the sound would arrive at t ≈ 127 s, far outside the loop.
  Keep it silent; the silence after the light is the point (optionally a sub-20 Hz pressure "thump" at 15 s is wrong, don't).
* The old detonations (minutes ago) justify a **continuous very low distant growl** under everything — 30–60 Hz,
  slowly modulated (period 7.5 s = 2 cycles / loop so it closes), −30 dB under the fires, slightly panned left (W cloud
  is louder / nearer than the NNW one). Loop-safe because it is continuous.

## 10. Loop closure

* Old clouds: fixed world positions and sizes; the only time term is the boil phase `p0 = (t/15 + phase) mod 1`, which the
  shader turns into a circular displacement of the noise domain (`cos, sin` of `2π·p0`) → the noise field at t = 15 is
  bit-identical to t = 0. `closure_report()`: max |vertex(t=15) − vertex(t=0)| = **0.0**, same quad count (2).
* Fresh detonation: every stage is a function of `age = (t mod 15) − 10.2`, zero outside 0 ≤ age < 4.5 → absent from
  14.7 s to 10.2 s, so t = 0 and t = 15 (and the 42-frame loop-dissolve continuation t = 15–16.4) show nothing of it.
  Lights at t = 0 and 15: none. `sky_flash`: (0, 0) at both.
* `previews/horizon_motion.png`: HDR |t=15 − t=0| over the W cloud crop (fires frozen) = 5e-8 (float noise).

## 11. Checks done here

* All GLSL blocks compile under `#version 430` (`preview.py`: [HF1]+[HF2] in a billboard program, [HS0]+[HS1]+[HS2] in a
  copy of lighting.frag's `skyColor`, [HS0]+[HV2] in a volumetric-style haze program with `V`, `tmax`, `hazeA`, `T`, `col`
  in scope as in volumetric.frag's `main()`, [HL1] inside a forward copy of lighting.frag's light loop).
* `previews/horizon_film.png` (film camera, 540×960 art px ×2, proxy scene: ground / tower / 900 far-city boxes 3–9.5 km /
  70 near blocks 0.9–2.2 km, the film's fire lights ×0.4, + a ×4 horizon strip): t = 0 (two small cold mushrooms with a
  dim ember line, stems clearing the skyline), 10.267 (white pinpoint, the left sky and the left far band gleam
  grey-white, near blocks dark), 11.0 (dull orange dome, warm left sky), 13.5 (young dark cap, orange underside, fading).
* `previews/horizon_sheet.png`: kind 49 maturity 0.05 / 0.25 / 0.55 / 0.95, the boil at four phases, kind 50 ages
  0.02 / 0.12 / 0.4 / 0.85, kind 51 ring ages, the sky-only tile with the glow domes and the flash peak.
* `previews/horizon_motion.png`: W cloud at t = 0 / 5 / 10 (×6) + |t=15 − t=0|, NNW cloud at 0 / 10.
* Cost: 2–5 quads per frame, one `Horizon.vertices` call ≈ 0.1 ms; GPU negligible.
