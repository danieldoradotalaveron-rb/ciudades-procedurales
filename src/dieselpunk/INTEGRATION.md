# Dieselpunk layer — integration notes

Everything in `src/dieselpunk/` is additive. Nothing below has been applied to the
existing files; this is the exact list of hooks for whoever owns `render_frame.py`,
`renderer.py`, `gbuffer.frag`, `pixelart.py` and `scene.json`.

## Files

| file | purpose |
|---|---|
| `materials.py` | new material ids 40..49 + 61 (prop disc), channel conventions (`seed`, `p0`, `p1`) |
| `geom.py` | body-frame primitives (`loft`, `wing`, `body`, `box`, `beam`, `disc`, `decal`, `curved_decal`, `transform`) |
| `insignia.py` | invented EAST / WEST emblems → `assets/textures/insignia_{east,west}_{64,256}.png` |
| `aircraft.py` | `east_bomber`, `west_gull`, `west_flying_wing`, `east_fighter`, `airship` generators (+ `place`, `template`) |
| `flights.py` | `FlightSystem` — paths, `vertices(t)`, `spotlights(t)`, `lights(t)` |
| `banners.py` | `banner`, `pole_banner`, `place_banners(feats, n_east, n_west, seed)` |
| `shader_snippets.glsl` | GLSL blocks [A] uniforms, [B] functions, [C] branch — paste into `gbuffer.frag` |
| `preview.py` | standalone EGL harness → `previews/dieselpunk_sheet.png`, `previews/dieselpunk_flights.png` (+ `_px` art-scale copies) |

## Material ids (continue `MATERIALS` of `city.py`, which stops at 24)

> **Integration note (id remap):** `prop_disc` was authored as id 50, which collides with the press
> layer's `bronze` (50, see `src/press/INTEGRATION.md`, materials 50–60). It is now **61** (61–69 were
> free: armour uses 70–79, the rave layer reserves 80–89). The G-buffer branch is
> `(mat >= 40 && mat <= 49) || mat == 61`. Insignia textures are bound on units **5/6**, the press
> textures on **7/8** (both docs originally proposed 5/6).

| id | name | notes (vertex channels) |
|---|---|---|
| 40 | `hull_east` | olive/rust dural; `p1` 0 paint, 1 glazing, 2 dark metal; uv in metres (axial, perimeter) |
| 41 | `hull_west` | slate grey dural; same channels |
| 42 | `insignia_east` | decal quad, uv 0..1, samples `t_insignia_east`; alpha < 0.08 → discard |
| 43 | `insignia_west` | decal quad, samples `t_insignia_west` |
| 44 | `engine_glow` | emissive; `seed` < 0.5 radial (warm orange, flicker) else jet (pale blue); `p1` intensity |
| 45 | `airship_skin` | dark doped fabric, longitudinal seams; uv metres |
| 46 | `nav_light` | `seed` < 0.33 red, < 0.66 green, < 0.9 white double-strobe, ≥ 0.9 steady white lens |
| 47 | `exhaust` | emissive streak; uv.x metres from the nozzle, `p0` streak length, `p1` intensity; ragged discard |
| 48 | `banner_east` | rust cloth, bone trim, emblem panel at v 0.6..0.8; `p0` wave phase, `p1` 1 = torn |
| 49 | `banner_west` | slate cloth, off-white trim |
| 61 | `prop_disc` | thin square, uv −1..1 local; discards r > 1 and between 3 blades; `p0` phase (turns), `p1` spin dir |

## 1. `src/shaders/gbuffer.frag`

Paste the three blocks of `shader_snippets.glsl`:

* **[A]** `uniform sampler2D t_insignia_east, t_insignia_west;` next to the other uniforms.
* **[B]** `dp_hull`, `dp_insignia`, `dp_prop`, `dp_material` after `fbm()` (they use `hash11`, `hash21`, `fbm`).
* **[C]** inside `main()`, right before `o_albedo = vec4(albedo, rough);`:

```glsl
else if ((mat >= 40 && mat <= 49) || mat == 61) {
    if (dp_material(mat, v_pos, N, v_uv, seed, v_p0, v_p1, u_time, albedo, emis, rough, thin, wet)) discard;
}
```

`dp_material` sets `thin = 1.0` for every aircraft material (40–44, 46, 47, 61), `0.0`
for the airship skin (a mass, not a line) and `0.5` for banners.

## 2. `src/rendering/renderer.py`

```python
# __init__, after self.prog_g is built
from src.dieselpunk.insignia import insignia_texture
self.tex_insignia = {}
for key, unit in (("east", 5), ("west", 6)):
    img = insignia_texture(0 if key == "east" else 1, 256)[::-1].copy()   # flip: GL row 0 = bottom
    t = ctx.texture((256, 256), 4, img.tobytes())                           # uint8 RGBA, straight alpha
    t.build_mipmaps(); t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
    t.repeat_x = t.repeat_y = False
    self.tex_insignia[key] = (t, unit)

# gbuffer_pass, after the u_* uniforms are set
for key, (t, unit) in self.tex_insignia.items():
    t.use(unit); _set(p, f"t_insignia_{key}", unit)
```

Texture units 0–4 are used by the lighting pass (`t_albedo`…`t_reflect`) and 0–3 by the
volumetric pass; units **5 and 6** are free in every pass, so the bindings never collide.

Culling: all dieselpunk geometry is wound CCW-outward (verified by rendering with
`cull_face = back` on and off), banners are emitted double-sided. Adding `"flights"` to
the no-cull tuple in `gbuffer_pass` is optional (cost is negligible, ~13 k vertices).

## 3. `src/render_frame.py`

```python
from src.dieselpunk.flights import FlightSystem
from src.dieselpunk.banners import place_banners

# FrameContext.__init__  (after self.drones = DroneSystem(...))
self.flights = FlightSystem(cfg, cam0, fwd, right, up, self.aspect)
...
# after the static uploads
self.r.upload("banners", place_banners(self.feats, n_east=14, n_west=14, seed=cfg["seed"], cam_xy=tuple(cam0["pos"][:2])))

# render()  -- lights (max 192; flights adds <= 12 dim engine lights)
qp, qc = self.flights.lights(t)
lights = (np.concatenate([fp, lp, tp, vp, qp]), np.concatenate([fc, lc, tc, vc, qc]))

# spots (max 4): drone B (1) + airship searchlights (2) = 3
ds = self.drones.spotlights(t); fs_ = self.flights.spotlights(t)
spots = tuple(np.concatenate([a, b]) for a, b in zip(ds, fs_)) if self.stage != "blocking" else (np.zeros((0, 4), np.float32),) * 3

# dynamic geometry (next to r.upload("drones", ...))
r.upload("flights", self.flights.vertices(t), dynamic=True)
```

Reflection pass: add `"flights"` and `"banners"` to the `names={...}` set of the mirrored
G-buffer pass if the airship / banners should show in the Seine (recommended for the
airship: it sits over the right bank at ~300 m).

The volumetric pass already picks the 16 strongest lights and takes the full `spots`
array, so the two airship beams get in-scatter for free (cos half-angle 4.5°, range 1700 m,
warm white ×2.2 — tune `FlightSystem.spotlights` if they overpower drone B at 10.2–11.7 s).

Timing (seconds) authored in `FlightSystem.PATHS` — all screen-space in the opening frame:

| path | kind | window | sx | sy | dist | note |
|---|---|---|---|---|---|---|
| `bomber_1` | EAST bomber | 0.8 → 9.4 | −0.26 → 1.26 | 0.122 → 0.112 | 1530–1560 | crosses above the tower top ~5 s |
| `bomber_2` | EAST bomber | 2.6 → 12.0 | −0.24 → 1.24 | 0.150 → 0.138 | 1740–1760 | second, further/higher, behind the tip at 8 s |
| `fighters` | 3× EAST fighter vic | 3.8 → 8.6 | −0.16 → 1.16 | 0.222 → 0.236 | 1250–1225 | passes under the airship |
| `west_wing` | 3× WEST gull vic | 9.8 → 14.3 | 1.18 → −0.18 | 0.225 → 0.250 | 1010 → 860 | shallow dive right→left, after the profile peak |
| `flying_wing` | WEST flying wing | 11.3 → 14.7 | 1.14 → −0.14 | 0.150 → 0.138 | 1100–1150 | fast, high |
| `airship` | WEST airship | 0 → 15 (closed) | 0.70 ± 0.016 | 0.178 | 1750 | over Trocadéro, ~300 m, heading screen-right |

Everything but the airship is off screen at t = 0 and t = 14.97, so the loop stays seamless.
Resulting altitudes: bombers ~325–340 m, fighters ~245 m, gulls ~230–260 m, flying wing ~290 m,
airship ~292–305 m. (The camera is at 218 m with a −5° pitch and a 30° vertical FOV: the frame
top at 1.5 km is only ~435 m, so "350–500 m" bombers would sit in the top safe-area strip;
~330 m keeps them just above the tower tip instead.)

Optional config (read with defaults if absent, so `scene.json` need not change):

```json
"dieselpunk": { "flights": ["bomber_1", "bomber_2", "fighters", "west_wing", "flying_wing", "airship"], "scale": 1.0 }
```

## 4. `src/compositor/pixelart.py` + `scenes/paris-after-collapse/scene.json`

* `THIN_MATS` — add `40, 41, 42, 43, 44, 46, 47, 61` so distant aircraft keep 1-px ownership
  (the shader also writes `thin` in `o_misc.y`; the class map uses the material set).
  Keep `45` (airship) and `48/49` (banners) out of the thin set — they are masses.
* `ARCH_MATS` — add `45, 48, 49`.
* `build_palette()` — three new groups so the quantiser has the faction colours instead of
  snapping rust to "fire" and slate to "neutral":

```python
add([(0.25, 0.07, 0.05), (0.40, 0.10, 0.07), (0.55, 0.12, 0.08)], "rust")      # EAST hull bloom / banner field / emblem
add([(0.06, 0.06, 0.07), (0.12, 0.13, 0.145), (0.19, 0.20, 0.21)], "slate")   # WEST hull / banner field
add([(0.86, 0.82, 0.72), (0.90, 0.88, 0.84)], "bone")                          # emblem roundels, banner trim
```

  and include `"rust", "slate", "bone"` in the `"arch"` subset (and `"smoke"` if the
  airship should keep its colour when seen through the plumes).
* `scene.json` → `pixel_art.edge_preserve`: append `"aircraft"`, `"banner"` if that list is
  consulted by name; otherwise nothing to do.
* Suggested `palette_size` stays 56; the 8 new entries fit inside the per-class LUTs
  (the LUT cache file names include the palette length, so new `.npy` caches are built once).

## 5. Checks already done here

* `shader_snippets.glsl` compiles under `#version 430` (the preview wraps the identical text).
* Back-face culling on/off gives identical frames for all five airframes and the airship.
* `FlightSystem.vertices(t)` costs ~2.3 ms per frame (templates cached; placing is one matmul);
  `lights(t)` + `spotlights(t)` ~0.15 ms. The airship returns exactly to its t = 0 pose at t = 15.
* Geometry budget: ≤ 13 k vertices for all flights, 17 k for banners.
* Nothing identifiable: emblems are a split ring + four-point compass star (EAST) and a
  wheel + double chevron + base bar (WEST).
