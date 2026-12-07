# Press layer — integration notes

Everything lives in `src/press/` (+ `assets/textures/press_*.png`, `previews/press_*.png`).
No existing file was modified; this document lists the exact hooks for whoever owns them.

> **Integration status:** wired in. Deviations from the hooks below: the two samplers are created and bound
> by `Renderer` on units **7/8** (5/6 went to the dieselpunk insignia); material 50 is ours (the dieselpunk
> prop disc moved to 61); the hi-vis albedo is fluorescent yellow-green `(0.72, 0.95, 0.10)` (`HIVIS` in the
> snippet, `textures.py`, `materials.py`) because under the orange fire light the pure yellow turned
> red-dominant and the compositor classified the vest as FIRE (cream); the water-jet alpha is 0.75 so it reads
> over the lit crowd; `text.block_top` is 1194 (lowered from 1312, then recentred from 1160 for four lines) so the text block clears the statue's head at
> 10.4–12.5 s; `press_statue` is also drawn in the reflection pass (cheap); all press names are in the
> renderer's no-cull tuple.

## Ids

| kind | id | meaning |
|---|---|---|
| material | 50 | bronze (statue), green-brown patina |
| material | 51 | hi-vis yellow vest; `p0 = 1` → front panel sampled from `t_vest`; small fluorescent self-term |
| material | 52 | retro-reflective band (grey, high specular); `p0 < 0` → discarded (front strip baked in the texture) |
| material | 53 | pedestal stone, pale grey-beige; `p1` = soot amount |
| material | 54 | graffiti decal, RGBA from `t_graffiti` (3 tiles stacked); `seed` = `(row+0.5)/3` |
| material | 55 | person in a yellow vest (billboard, same silhouette/uv convention as 9) |
| material | 56 | tricolour flag; colour by `u` thirds, `p0` = wave phase |
| material | 57 | wheelie bin, dark green plastic; `p1` = scorch |
| material | 58 | red/white construction barrier |
| material | 59 | scorched metal (car shell, scooters, bistro chairs/tables) |
| material | 60 | CRS water-cannon truck; `p1 = 1` cab (window band) |
| FX kind | 37 | tear-gas / cool haze puff; `p0` = alpha, `p1` = fire warmth |
| FX kind | 38 | canister spark / muzzle flash; `p0` = intensity |
| FX kind | 39 | water-jet segment; `p0` = alpha, `p1` = position along the jet |

**Deviation:** the brief asked for FX kinds 34/35/36, but `src/fx/billboards.py` already uses
34 (signal flare) and 35 (flare trail) → press kinds are **37/38/39**. Materials 40–47 are the
dieselpunk layer, 50–60 are free.

Existing ids reused unchanged: 9 person, 10 torch, 13 barricade rubble, 15 strobe bar on the truck,
19 antenna (flag pole), 30/31 flame + wisp over the barricades.

## Python API

```python
from src.press.placements import build_press_layer
L = build_press_layer(self.feats, cam0["pos"][:2], cam0["yaw"], seed=cfg["seed"])
# static:   L["statue"], L["barricades"], L["props"]            (STRIDE-12 float32 arrays)
# per-frame: L["crowd_quads"](t, cam_pos, right)                 people / vests / torches / climbers / flag
#            L["fx"](t, cam_pos, right)                          flames 30/31, gas 37, spark 38, jet 39
#            L["lights"](t) -> (pos[N,4] xyz+radius, col[N,4])   3 barricade fires + 1 torch cluster + 1 blue strobe
# debug:    L["anchors"], L["road_names"], L["objects"]
```

Lower level: `statue.statue_verts(pos_xy, yaw, scale)`, `statue.StatueCrowd`, `statue.flag_verts`,
`barricades.barricade_verts / barricade_fx / barricade_light`, `teargas.TearGas(seed, origin_xy, target_xy).quads`,
`teargas.WaterCannon(pos_xy, yaw).verts() / .quads() / .lights()`, `textures.ensure_textures()`.
Check script: `python -m src.press.placements` prints every anchor's screen position at t = 0 and 7.8 s.

## Hooks in `src/render_frame.py` (FrameContext)

```python
from src.press.placements import build_press_layer
from src.press.textures import load_vest, load_graffiti_atlas

# __init__, after self.r.upload("props", ...):
self.press = build_press_layer(self.feats, cam0["pos"][:2], cam0["yaw"], seed=cfg["seed"])
self.r.upload("press_statue", self.press["statue"])
self.r.upload("press_barricades", self.press["barricades"])
self.r.upload("press_props", self.press["props"])
vest, graf = load_vest(), load_graffiti_atlas()                      # RGBA uint8, image row 0 = top
self.t_vest = self.r.ctx.texture((vest.shape[1], vest.shape[0]), 4, np.ascontiguousarray(np.flipud(vest)).tobytes())
self.t_graf = self.r.ctx.texture((graf.shape[1], graf.shape[0]), 4, np.ascontiguousarray(np.flipud(graf)).tobytes())
for tex in (self.t_vest, self.t_graf): tex.filter = (moderngl.LINEAR, moderngl.LINEAR); tex.repeat_x = tex.repeat_y = False

# render(), dynamic geometry block:
r.upload("press_crowd", self.press["crowd_quads"](t, cam["pos"], right), dynamic=True)
# bind the two samplers for the G-buffer pass (units 5/6 are free: 0-3 are the G-buffer, 4 the reflection)
self.t_vest.use(5); self.t_graf.use(6)
extra.update({"t_vest": 5, "t_graffiti": 6})

# lights (before `lights = (...)`):
pp, pc = self.press["lights"](t)
lights = (np.concatenate([fp, lp, tp, vp, pp]), np.concatenate([fc, lc, tc, vc, pc]))

# FX pass:
r.fx_pass(view, proj, t, np.concatenate([self.fx.vertices(t, cam["pos"], right, up), self.press["fx"](t, cam["pos"], right)]))
```

* Culling: all press arrays have CCW outward faces; billboards (crowd, flag) are emitted with
  both windings, so nothing needs adding to the no-cull tuple in `Renderer.gbuffer_pass`.
* Reflection pass: leave the press names out of `names={...}` (they are 600 m from the water).
* `Renderer.upload` builds VAOs against `prog_g`; the two new samplers are plain uniforms set
  through `extra` (`_set` ignores them if the compiler dropped them).
* Light budget: `lighting_pass` caps at 192 lights; the layer adds 5 (3 fires radius 5.5–7 m,
  1 torch cluster radius 8 m, 1 blue strobe radius 16 m). The volumetric pass takes the 16
  strongest — the barricade fires (I ≈ 1.3) rank below the large fires, as intended.

## Hooks in the shaders (`src/press/shader_snippets.glsl`)

`src/shaders/gbuffer.frag`: paste PART 1 (between `PRESS_GBUFFER_BEGIN/END`) above `main()`,
then add as the **last** `else if` of the material chain:

```glsl
else if (mat >= 50 && mat <= 60) {
    if (!pressMaterial(mat, v_uv, N, v_pos, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet, ao)) discard;
}
```

`src/shaders/billboard.frag`: paste PART 2 (`PRESS_FX_BEGIN/END`) above `main()`, then right
after `int kind = int(v_mat + 0.5);`:

```glsl
vec4 pc;
if (pressFX(kind, v_uv, v_seed, v_p0, v_p1, u_time, pc)) { if (pc.a < 0.01) discard; o_color = pc; return; }
```

Both parts only use `hash21 / vnoise / fbm`, which both host shaders already define.
`src/press/preview.py` compiles PART 1 inside its own Lambert shader and PART 2 spliced into the
real `billboard.frag` exactly as above, so the snippets are compile-checked (#version 430).

## Hooks in `src/compositor/pixelart.py`

* `THIN_MATS` += `{50, 51, 52, 55, 56}` (statue, vest, bands, vest figures, flag keep 1-px ownership).
  Optionally `ARCH_MATS` += `{53, 57, 58, 59, 60}`.
* `build_palette()` needs two new groups so the accents survive Oklab quantisation:

```python
add([(0.95, 0.85, 0.08), (0.70, 0.62, 0.05), (0.45, 0.40, 0.04)], "hivis")       # the only saturated non-fire colour
add([(0.05, 0.20, 0.55), (0.90, 0.90, 0.87), (0.80, 0.12, 0.12)], "tricolour")
```

  and `subsets["arch"]` += `{"hivis", "tricolour"}` (the thin/near/mid classes use the "arch" LUT).
  Delete the cached `assets/textures/palette_lut_arch_48_*.npy` so the LUT is rebuilt with the new size.
* `scenes/paris-after-collapse/scene.json` → `pixel_art.edge_preserve` could list `"press"` for documentation only; the
  class map is driven by `THIN_MATS`.

## Placement (from the current `scenes/paris-after-collapse/scene.json`, camera (664,-814,218), yaw 129.2°)

The ground is only visible beyond ~505 m (camera 200 m up, pitch −7.2°), so the brief's
300–380 m band would fall below the frame; the statue is at ~637 m instead and scaled ×1.5
(26.4 m overall) so it still measures 36–39 art px (7.5–8 % of the frame height):

| anchor | world (x, y) | road | screen x, y (t = 0) | screen x, y (t = 7.8 s) |
|---|---|---|---|---|
| statue (facing camera +18°) | (252, −356) | Champ de Mars lawn, left of the axis | 0.349, base 0.888 / top 0.813 | 0.353, base 0.931 / top 0.851 |
| water cannon | (284, −298) | lawn, police side | 0.660, 0.866 | 0.687, 0.906 |
| tear-gas line | (283, −283) | behind the truck | 0.697, 0.856 | 0.725, 0.894 |
| barricade 0 | (293, −265) | Avenue Anatole France | 0.792, 0.849 | 0.826, 0.887 |
| barricade 1 | (209, −243) | Avenue Pierre Loti | 0.537, 0.795 | 0.552, 0.826 |
| barricade 2 | (208, −380) | Allée Thomy Thierry | 0.095, 0.877 | 0.081, 0.919 |

All inside the ±8.6° wedge, 600–750 m, lower third; the statue top stays under the text block
(`text.safe_bottom` = 0.833) at t = 0 and just touches it at the far end of the camera loop.
Timeline: tear gas at 3.2 / 7.8 / 11.4 / 13.0 s (~1.2 s flight + 4 s life, wind (−0.5, 0.85) × 1.6 m/s),
water cannon 5–9 s, barricades burn throughout, the statue haze loops on a 15 s period.

## Previews

`python -m src.press.preview` → `previews/press_sheet.png` (low-angle statue, barricade, truck + jet,
gas, crowd + flag, back 3/4, film-camera crop ×6), `previews/press_film.png` (film camera at 7.8 s,
270×480 art grid ×4, press layer over a dark terrain patch), `previews/press_film_debug.png`
(statue circled, anchors marked), `previews/press_film_statue_x8.png`.
