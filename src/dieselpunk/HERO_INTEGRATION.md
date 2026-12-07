# Hero fly-by — integration notes

One close pass per loop of an EAST heavy bomber with an open bomb bay, dropping propaganda leaflets in the
foreground. Everything is additive and lives in new files; nothing below has been applied to existing files.

| file | purpose |
|---|---|
| `src/dieselpunk/hero_pass.py` | `HeroPass` — airframe + hatch template, path, `vertices(t)`, `fx_vertices(t, …)`, `lights(t)`, `state(t)`, `drop_window()`, `screen_path()`; `LEAFLET_GLSL` / `LEAFLET_GLSL_CALL` (FX kind 48) |
| `src/dieselpunk/preview_hero.py` | EGL harness → `previews/hero_pass_film.png`, `hero_pass_detail.png`, `hero_pass_motion.png`; compile-checks the kind-48 branch |
| `src/dieselpunk/HERO_INTEGRATION.md` | this file |

Materials: only existing dieselpunk ids — 40 `hull_east` (PAINT / METAL variants for the bay doors, interior,
chute, struts), 42 `insignia_east` (wing undersides, incl. two extra large roundels between the nacelles), 44
`engine_glow` (nacelle stubs + a faint lamp inside the bay), 46 `nav_light`, 61 `prop_disc`. New FX kind: **48**
(hero leaflet). Seed: `cfg["seed"]` (1830) via `rng(seed, 48, 1)`.

## 1. Timing window — 10.65 → 13.75 s path, airframe on screen **11.10 → 13.58 s** (frames 333–407)

Both candidate windows were evaluated with the projection (`HeroPass.screen_path/text_overlap`) and against
real `--stage lit` renders of frames 72 (2.4 s) and 360 (12.0 s):

* **10.6–13.4 s (chosen).** Mean backdrop brightness along the path band (rows 0–45 %, right half of frame) is
  higher after the 8.6 s explosion (the plume at (−135, 465) sits at sx ≈ 0.85–0.95, exactly where the bomber
  enters), the tower is dark (its lights failed at 7 s, partial return at 8.6 s) so the silhouette does not compete
  with a lit tower, the flare is gone (7.4 s), and the flash/explosion windows are clear. The text block
  (rows 1174–1553 ⇒ sy 0.611–0.809) is fully legible then; the airframe's projected box **never intersects it**
  (`text_overlap() == 0.0 s`). Lightning at 11.85 s (weather layer) will backlight the silhouette — a bonus.
* **1.0–3.8 s (rejected).** Upper-left backdrop is ~25 % darker, the tower is fully lit (bright lattice behind the
  silhouette), line 1 of the text appears at 1.5 s and the flare launches at 3.0 s inside the window, and the
  leaflets would then hang in frame for 11 s before the loop fade.

Path (screen-space waypoints in `HeroPass.PATH`, each converted with the camera at ITS time, so the 22 m drift
circle is already in the world line): `(10.65 s, sx 1.22, sy −0.10, 300 m)` → `(13.75 s, sx −0.45, sy 0.40, 170 m)`.
Straight constant-speed world line: **61.2 m/s**, heading −83.7° (flying ≈ south, i.e. screen right → left),
altitude 267 → 203 m, flight-path dive **−19.5°**, displayed attitude **−13.5°** (+6° angle of attack), right bank
**16°** (belly towards the camera, which sits on the port side ahead). Closest approach **176 m at 13.57 s** (exit,
left edge); the last fully-in-frame moment is ~13.0 s at 195 m, apparent width 0.51 of the frame.

Why the dive is steeper than "a few degrees": the camera is 200 m up with a −7.2° pitch and a 30° vertical FOV,
so the frame top is only +7.8° above horizontal. A straight line from a top corner to the opposite side at
mid-height is geometrically a ~17–20° descent for any realistic 55–70 m/s crossing at 170–300 m (shallower
dives only cross the top 20 % band). The nose is shown 6° above the path to soften it.

Loop closure: `vertices()`/`fx_vertices()` work on `t % 15`. Airframe empty for t ∈ [0, 11.10) ∪ (13.58, 15];
leaflets exist only for frames 327–443 (global alpha fade 13.4 → 14.9 s × per-leaflet life fade 4.5–8 s).
Frames 0 and 449 (and the loop-blend frames 450–491) contain **nothing** from this layer — verified.

### Screen path (airframe centre; width = projected extent / frame width)

| t (s) | frame | sx | sy | width | dist (m) |
|---|---|---|---|---|---|
| 11.10 | 333 | 1.095 | −0.058 | 0.43 | 279 |
| 11.30 | 339 | 1.032 | −0.037 | 0.44 | 270 |
| 11.50 | 345 | 0.962 | −0.015 | 0.44 | 260 |
| 11.70 | 351 | 0.886 | 0.009 | 0.45 | 251 |
| 11.90 | 357 | 0.804 | 0.035 | 0.46 | 242 |
| 12.10 | 363 | 0.713 | 0.062 | 0.47 | 233 |
| 12.30 | 369 | 0.615 | 0.092 | 0.48 | 225 |
| 12.50 | 375 | 0.508 | 0.124 | 0.49 | 216 |
| 12.70 | 381 | 0.390 | 0.159 | 0.50 | 208 |
| 12.90 | 387 | 0.261 | 0.197 | 0.51 | 200 |
| 13.10 | 393 | 0.120 | 0.238 | 0.52 | 192 |
| 13.30 | 399 | −0.036 | 0.282 | 0.53 | 185 |
| 13.50 | 405 | −0.208 | 0.331 | 0.54 | 178 |

(`python -m src.dieselpunk.hero_pass` prints the live table.)

## 2. Leaflets (FX kind 48)

* **2200** sheets (config `hero_pass.leaflets`, 1500–3000 sensible), released while the bay is open
  **10.90 → 13.55 s** (`drop_window()`), from the hatch at body (−2.2, 0, −2.1) m.
* Per sheet: release time, v₀ = 0.6 × aircraft velocity + N(0, (4.5, 4.5, 2.5)) − 2 m/s down, slipstream decay
  τ 0.5–1.3 s, terminal fall 1.5–2.5 m/s (reached in ~0.6 s), 2 Hz side-to-side glide 0.5–1.6 m, wind
  `smoke.wind` × `wind_speed` × 1.5 after the slipstream dies, slow √t turbulent spreading, tumble in `p0`
  (0.7–1.9 turns/s, both directions), life 4.5–8 s.
* Size 0.30 × 0.20 m boosted **×2.2** (`hero_pass.leaflet_boost`; 0.66 m ≈ 6 art px at 200 m). Quad side =
  boosted diagonal, the shader draws the rotated, foreshortened 3:2 sheet inside it.
* Channels: `seed` random, `p0` tumble phase (turns), `p1 = alpha + 10·light` (fractional part alpha, integer
  part / 10 = fire-light factor from a tiny CPU probe of the 5 authored fires with their grow/decay envelopes,
  ~0.8–0.9 over the Champ de Mars at 200 m).
* Peak on-screen count 2200 (13.6–14.3 s, fading); 13 200 FX vertices max.

Palette note: the paper is EAST bone `(0.86, 0.80, 0.66)` warmed from below — it quantises to the existing
**`bone`** group (`pixelart.py::build_palette`, already in the `arch`/`smoke` subsets); no palette change needed.
The weather layer's distant leaflets (kinds 46/47) use the same paper colour, so both read as one drop.

### GLSL branch (identical text in `hero_pass.LEAFLET_GLSL`; compile-checked by `preview_hero.py` and by
### compiling the real `billboard.frag` with the branch inserted — both OK under `#version 430`)

Paste before `void main(){` in `src/shaders/billboard.frag` (uses that file's `hash21`):

```glsl
// ================================================================== hero leaflets (FX kind 48, src/dieselpunk/hero_pass.py)
// Close-up propaganda leaflet: pale bone paper (0.30 x 0.20 m, boosted ~x2 for legibility) tumbling in the air.
// Camera-facing square quad, uv 0..1. seed = per-leaflet random; p0 = tumble phase (turns);
// p1 = alpha (fractional part) + 10 * fire-light factor (integer part / 10, 0..3).
// Two-sided: printed face (header + two dark text bands + emblem block) / blank reverse with one block.
// Foreshortened by the tumble, lit warm from below (the fires), cold and dark on the sky side, glinting when
// the sheet turns face-on. Returns true when `kind` is 48; `color` is premultiplied.
bool hero_leaflet(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color) {
    color = vec4(0.0);
    if (kind != 48) return false;
    float alpha = fract(p1);
    float light = floor(p1 + 1e-4) * 0.1;
    vec2 p = uv * 2.0 - 1.0;
    float ph = p0 * 6.2831853;
    float spin = ph * 0.5 + seed * 6.2831853;                 // slow spin about the view axis
    float cs = cos(spin), sn = sin(spin);
    vec2 q = vec2(cs * p.x + sn * p.y, -sn * p.x + cs * p.y);
    float flip = cos(ph);                                     // flip about the long axis: |flip| = foreshortening
    float fs = max(abs(flip), 0.06);
    vec2 hsz = vec2(0.82, 0.55 * fs);                         // paper half-size in quad units (3:2 sheet)
    vec2 r = q / hsz;
    if (abs(r.x) > 1.0 || abs(r.y) > 1.0) return true;
    vec2 luv = r * 0.5 + 0.5;
    bool back = flip < 0.0;
    vec3 paper = vec3(0.86, 0.80, 0.66) * (0.92 + 0.08 * hash21(vec2(seed * 91.0, 3.0)));   // EAST bone
    float ink = 0.0;
    if (!back) {
        ink += step(0.08, luv.y) * step(luv.y, 0.22) * step(0.10, luv.x) * step(luv.x, 0.90);   // bold header
        ink += step(0.34, luv.y) * step(luv.y, 0.42) * step(0.08, luv.x) * step(luv.x, 0.92);   // text band 1
        ink += step(0.50, luv.y) * step(luv.y, 0.58) * step(0.08, luv.x) * step(luv.x, 0.80);   // text band 2
        ink += step(0.70, luv.y) * step(luv.y, 0.90) * step(0.32, luv.x) * step(luv.x, 0.68);   // emblem block
    } else {
        ink += step(0.32, luv.y) * step(luv.y, 0.68) * step(0.18, luv.x) * step(luv.x, 0.82) * 0.6;
    }
    ink = clamp(ink, 0.0, 1.0) * (0.7 + 0.3 * hash21(floor(luv * vec2(8.0, 12.0)) + seed));    // broken print
    vec3 c = mix(paper, vec3(0.12, 0.10, 0.09), ink);
    float below = clamp(0.5 - 0.5 * q.y, 0.0, 1.0);          // 1 at the bottom of the quad (faces the fires)
    // most sheets are dim (edge-on / turned away); the ones swinging face-on to the fires flash -> glitter
    float glint = pow(fs, 4.0) * (0.5 + 0.5 * sin(ph * 2.0 + seed * 20.0));
    vec3 warm = vec3(1.0, 0.68, 0.42), cold = vec3(0.30, 0.34, 0.50);
    vec3 lit = c * (cold * 0.10 + warm * light * (0.18 + 0.55 * below) * (0.30 + 1.8 * glint));
    float edge = smoothstep(1.0, 0.8, max(abs(r.x), abs(r.y)));
    float a = alpha * mix(0.6, 0.85, edge);
    color = vec4(lit * a, a);
    return true;
}
```

and, first thing in `main()` after `int kind = int(v_mat + 0.5);`:

```glsl
    { vec4 hc; if (hero_leaflet(kind, v_uv, v_seed, v_p0, v_p1, u_time, hc)) { if (hc.a < 0.004) discard; o_color = hc; return; } }
```

HDR level: a lit sheet peaks at ~0.6 (bone × fire); if the ribbon reads too hot after AgX, scale the `warm *
light * …` term (or `LEAFLET_BOOST`) — it is meant to glitter, not to be a solid streak.

## 3. `src/render_frame.py` hooks

```python
from src.dieselpunk.hero_pass import HeroPass

# FrameContext.__init__, after self.flights = FlightSystem(...)
self.hero = HeroPass(cfg, cam0, fwd, right, up, self.aspect)      # one close bomber pass + leaflets per loop

# render(): lights -- append AFTER the flight engine glows (<= 4 small lights, first to go if over the 192 cap)
hp_, hc_ = self.hero.lights(t)
lights = (np.concatenate([fp, lp, tp, vp, ap, kp, pp, rp, qp, hp_]), np.concatenate([fc, lc, tc, vc, ac, kc, pc, rc_, qc, hc_]))

# render(): dynamic geometry. Simplest: ride on the existing "flights" upload (already in the no-cull tuple and
# in the reflection-pass name set) -- no renderer change needed:
r.upload("flights", np.concatenate([self.flights.vertices(t), self.hero.vertices(t)]), dynamic=True)
# ... or as its own upload:  r.upload("hero", self.hero.vertices(t), dynamic=True)  -> then add "hero" to the
# no-cull tuple in Renderer.gbuffer_pass (the bay interior / doors are seen from inside) and, optionally, to the
# reflection `names={...}` set (at 170-300 m over the Champ de Mars it does not reach the Seine; skip it).

# render(): FX concat (kind 48 goes through fx_pass: depth-tested against the G-buffer, premultiplied blend)
fx_parts.append(self.hero.fx_vertices(t, cam["pos"], right, up))
```

`gbuffer.frag` needs nothing: the airframe uses only materials 40/42/44/46/61 which the dieselpunk branch already
handles (`thin = 1` ⇒ 1-px ownership in the compositor; the bay doors/interior are hull PAINT/METAL variants).
`pixelart.py` needs nothing (see palette note). Optional config, read with defaults if absent:

```json
"hero_pass": { "scale": 1.0, "roll_deg": 16.0, "leaflets": 2200, "leaflet_boost": 2.2 }
```

Budget: airframe 3 024 vertices (incl. hatch); leaflets ≤ 13 200 FX vertices; lights ≤ 4 (2 engine glows r 22 m,
bay lamp r 9 m while open, tail strobe r 14 m on its double-flash); **CPU ≈ 1.3 ms/frame during the pass and
the ribbon (11.1–14.9 s), 0.03 ms otherwise; init 0.17 s** (template + leaflet tables + window scan).

## 4. Audio cue (for `src/audio/synth.py`)

* **What:** a single heavy four-engine radial bomber at full throttle in a shallow dive, close (170–300 m) —
  the only foreground aircraft of the film. Low, beating radial drone (two engine pairs slightly detuned,
  ~2–3 Hz beat), with a Doppler pitch slide.
* **Where:** enters **top-RIGHT**, exits **LEFT** (screen right → left, slightly toward the listener).
  Pan R → L, start fully right at ~11.0 s, centre at **12.5 s**, hard left by 13.6 s.
* **Times:** audible approach from **~10.4 s** (off screen, right, building), on screen **11.10 → 13.58 s**,
  **closest approach 13.57 s** (176 m, exit left edge; the full-airframe peak is ~13.0 s at 195 m) — put the
  Doppler pitch drop and the loudness peak at **13.3–13.6 s**, then recede left/behind until ~14.6 s, silent by
  14.9 s so the loop point (15 s) is clean. Approach radial speed 61 m/s ⇒ Doppler ratio ≈ 1.18 → 0.85 across
  the pass (pitch down ~5 semitones), closing rate falls to zero at 13.57 s.
* **Leaflets:** a dry **paper-flutter hiss** / rustle (band-limited noise, 2 Hz amplitude flutter + fine
  crackle) from **10.9 s** (bay opens; add a short mechanical door clunk at 10.9) following the plane's pan,
  spreading into a wide, soft stereo bed that sinks (low-pass down) and fades out **13.4 → 14.9 s** with the
  visual fade. Bay closes 13.55 s (second clunk, left).
* Mix note: 11.85 s lightning (weather layer) and 13.0 s tear-gas volley fall inside the pass.

## 5. Checks done

* Loop: frames 0, 449 and 450–491 (loop-blend continuation) contain no airframe / leaflet geometry.
* Text safety: airframe box vs. text rect (sx 0.078–0.922, sy 0.611–0.809) overlap = 0 s; no overlap with the
  explosion window (8.4–9.6 s).
* Silhouette: apparent width 0.43 → 0.54 of the frame on screen (target 35–55 %), wing undersides with four
  roundels face the lens, four nacelles with contra-rotating prop discs (0.5 turn/frame at 15 rps → visible
  blade flicker), nav lights, nacelle exhaust glow, open bay with hanging doors and a stream pouring from it —
  see `previews/hero_pass_film.png` (2×3 film-camera moments incl. closest approach and the ribbon after the
  pass), `hero_pass_detail.png` (frame 391 full res + 2× crops of the bay and the ribbon),
  `hero_pass_motion.png` (frames 380–382 crop). `--bg <png>` composites over a real rendered frame.
* GLSL: branch compiles standalone (harness) and inserted into the real `billboard.frag`.
