# Paris, After the Collapse

A 15-second procedural pre-rendered-look film (1080×1920, 9:16, 30 fps, 450 frames) of Paris during a fictional
political and social collapse, built for Instagram Stories. Real OpenStreetMap geography, a procedural
Eiffel Tower, GLSL deferred rendering with screen-space ambient occlusion and aerial perspective, volumetric
smoke, a true 540×960 palette-quantised art grid shown at ×2 (fine-grained pixel art in the spirit of
pre-rendered isometric backgrounds), a scripted event timeline, an illegal rave on the Champ de Mars, a seamless
loop and a procedurally synthesised soundtrack.
No generative image/video/audio AI anywhere in the pipeline.

The film lives in `scenes/paris-after-collapse/` (`scene.json`, `translations.json`, the OSM extract in `data/`,
caches in `cache/`, and `renders/`, `previews/`, `output/`). Every entry point takes `--scene <slug>` (or the
`SCENE` environment variable; Paris is the default) and resolves relative paths such as `--out previews/f240.png`
against that folder. `python -m src.validation.golden check` proves Paris still renders bit-identical.

Deliverables are in `scenes/paris-after-collapse/output/`:

| file | what |
|---|---|
| `paris_after_collapse.mp4` | final film, H.264 1080×1920 @ 30 fps CFR, Instagram delivery profile, AAC, 45 s (3×15 s) |
| `paris_after_collapse_reel.mp4` | same picture, slightly sharper and higher-bitrate Reel twin |
| `paris_after_collapse_cover.jpg` | Reel cover: hero frame after the same prep, JPEG quality 95 |
| `paris_after_collapse_preview.mp4` | 540×960 lightweight preview (with audio) |
| `paris_after_collapse_audio.wav` | the procedural soundtrack, 48 kHz stereo |
| `paris_after_collapse.png` | strongest still (frame `output.hero_frame`, unprepped art grid) |
| `paris_after_collapse_contact_sheet.png` | frames across the 45 s with the loop language labelled |
| `paris_after_collapse_credits.md` | sources, OSM attribution, fonts, disclaimer, caption |
| `previews/instagram_prep.png` | 200% crops of lattice / laser / text: source, prep, upload, ~5 Mbps |

## Reproduce

```bash
uv venv .venv && . .venv/bin/activate && uv pip install -r requirements.txt
# optional: refresh the OpenStreetMap extract (cached features_local.json is committed)
python -m src.geography.fetch_osm
# render all 450 frames (4 EGL worker processes, ~0.5 s/frame effective on an RTX 5070 Ti, ~4 min)
python -m src.render_all --workers 4
# synthesise the soundtrack, encode mp4 + preview (audio muxed), copy the hero still, build the contact sheet
python -m src.validation.encode
# verify resolution / duration / fps / full decode / safe areas / palette discipline
python -m src.validation.verify
```

Single frames for inspection:

```bash
python -m src.render_frame --frame 240 --out previews/f240.png            # final look
python -m src.render_frame --frame 240 --stage blocking --out previews/b.png
python -m src.render_all --frames 0,120,240,325,449 --out renders/test    # a handful of frames
python -m src.validation.contact_sheet --frames-dir renders/test --out previews/sheet.png
```

Requires an OpenGL 4.3 capable GPU with EGL (headless is fine) and FFmpeg.

## Instagram delivery

Stories and Reels share `output/paris_after_collapse.mp4`: 1080×1920, 9:16, 30 fps constant, 45 s.
Stories are cut on the 15 s language seams (EN / ES / FR). The GOP is 15 frames, closed and IDR, so those
seams and every half-second are keyframes. A 4K master is not used; Instagram would downscale it.

The prep lives in `output.instagram` and `src/validation/ig_prep.py`. It runs at encode time. The PNGs and
the hero PNG stay the flat 540×960 art grid.

| trick | what the file actually does |
|---|---|
| Bitrate headroom | `-preset slow -tune film -crf 13 -maxrate 16M -bufsize 24M`, deblock `-1,-1`, `chroma-qp-offset -2`. Film kept more of the tower lattice than `animation` at the same cap (a 24-frame test, then a 5 Mbps recompress). The cap sits above Instagram's ~3–8 Mbps pass. The Reel twin is CRF 12, maxrate 20M, plus a luma unsharp of 0.15. |
| 4:2:0 legal range | `scale=in_range=full:out_range=tv:flags=neighbor+accurate_rnd,format=yuv420p`, tagged tv / bt709. Neighbor so the art grid is not bilinear-blurred on the way to 4:2:0. |
| Chroma pre-emphasis | +12% chroma where luma < 40, +10% on laser green and vest yellow, then a 0.45 mix of a 1 px chroma blur on the ring around those accents. |
| Thin accents | Bright flat 1-art-px greens grow by one art pixel into a darker neighbour (flat ×2 stamp). The same for neutral whites outside the text block. Type is already thicker; letter counters are left open. |
| Unsharp after ×2 | Luma unsharp, radius 1 (3×3), amount 0.50, threshold 2, halo clamped to ±14 levels so a hard step cannot ring to black. |
| Banding | Matrix grain is 1.25/255 in the darks (future renders). Encode adds 1 LSB of the film's blue noise on flat pixels below 20% luma. |
| No true black | Toe lift: a grey pedestal of 10 that fades out by luma 36, keyed on the brightest channel, with an unsharp floor at 8. |
| Audio / container | AAC-LC 256 kbps stereo, 48 kHz, `+faststart`, CFR (`-fps_mode cfr -r 30`). |

`output/paris_after_collapse_cover.jpg` is the hero frame through the same prep (JPEG quality 95), for the Reel cover.

## Configuration

Everything tunable lives in `scenes/paris-after-collapse/scene.json`:

- `output` — resolution, fps, frame count, `pixel_scale` (2 → the film is rendered on a 540×960 art grid and
  upscaled nearest-neighbour ×2), supersampling (2× of the art grid, i.e. the HDR passes run at 1080×1920), volumetric buffer scale,
  `loop_blend_frames` (HDR cross-dissolve length that closes the loop), `hero_frame`, and `instagram`
  (the Stories/Reels encode profile; see Instagram delivery).
- `camera` — lat/lon of the viewpoint, height above ground, pitch, vertical FOV and `loop_radius_m`: the
  camera drifts along a closed circle so frame 450 lands exactly on frame 0. The viewpoint is ~1 km
  south-east of the tower (near the Champ de Mars / École Militaire axis) so the tower reads large,
  silhouetted against the fire-lit smoke, with the Pont d'Iéna visible through its lower arch.
- `geo` — OSM query wedge (half-angle, far distance, detail distance).
- `atmosphere` — haze density/falloff/colour, sky gradient, ash and ember density, flash time/duration. Aerial
  perspective (desaturation + cold grey-violet with distance, from 600 m) and the SSAO constants live in
  `src/shaders/lighting.frag`.
- `fires.large` — the five authored fires (incl. the 8.6 s explosion with `event: "explosion"` and its decay) (position, radius, height, intensity, plume type/strength,
  optional `grow_start_s/grow_end_s`, `z_offset_m`, `billboard_flames`); `medium_count` / `small_count`
  are scattered deterministically along real roads inside the view wedge; `exclude_zones` keeps areas clean.
- `smoke` — density, wind, profile timing (`profile_start_s / peak_s / end_s`) and strength of the two
  opposing profiles carved into the signature columns.
- `crowds` — density, torch fraction, the bridge gap offset along Pont d'Iéna and how far the second torch
  chain continues onto the bank.
- `pixel_art` — per-class cluster sizes (all 1 at 540×960: every art pixel is a real pixel), distance
  thresholds, dither amplitude per class (small: the palette has ~150 Oklab-even entries, a frame uses ~90–160).
- `grading` — post-production in linear HDR before pixelation (`src/compositor/grade.py`): `tonemap`
  (`agx` or `hable`), exposure and a slow loop-locked `breathing_amplitude`, bloom / halation
  (threshold, sigma, tint, amount), blue-violet `shadow_lift` / `shadow_tint`, warm bias, saturation,
  `contrast` + `s_curve` (on luminance only), vignette, `chromatic_px` (1-px offset on highlights).
  `grading.matrix.grain` is 1.25 (about 1.25/255 in the darks) so near-black skies keep a step.
- `text` — the four lines, sizes, in-times, fades, colour, margins, safe-area bounds and the fade-out
  (`out_s`) that clears the frame before the loop point. The statement is drawn by
  `MultilingualTextLayer` (`src/typography/multilingual.py`), which cycles nine languages
  (EN → ES 5.05 s → FR → DE → RU → JA → ZH → HI → AR 12.45 s → EN 14.6 s, inside the fade-out) with a short
  teletype-static burst at every change; the English `text` fields are the base, the translations live in
  `scenes/paris-after-collapse/translations.json`, the schedule can be overridden under `text.languages`.
  `block_top` is 1194 so the four-line block stays centred where the five-line block was: the lowest
  line (Hindi/Arabic descenders) ends at ~1514 px, inside `safe_bottom` and clear of the statue's head
  (the layer's `clamp_safe` is then a no-op).
- `dieselpunk` — which flights are enabled (`FlightSystem.PATHS` in `src/dieselpunk/flights.py`), global
  scale, number of EAST / WEST banners, and `airship_spots` (how many of the airship's two searchlights get a
  real spot slot; default 1, see the light budget below).
- `press` — statue scale of the press layer (`src/press/placements.py::LAYOUT` holds the camera-relative
  anchors of the statue, water cannon, tear-gas line and barricades).
- `rave` — `enabled`, `centre` (world metres; (248, −195): the resistance hides back-right in the dark pocket
  between the NE edge of the Champ de Mars and the quay, 743 m from the camera, screen x ≈ 0.71–0.91 /
  y ≈ 0.78–0.81 over the loop, 161 m from the statue, 113 m from the barricade fire, ~170 m off the armour lane
  which stays *below* it on screen so no tank ever crosses in front of the floor), `yaw_deg` (stage turned
  towards the camera), `spot_mode`, `floor_m` (dance-floor radius, 15), `beam_length_scale` (0.30: short, crisp
  beams that stay in the pocket), `strobe_radius_m` / `strobe_intensity` (55 m / 5.0: the six strobe frames are a
  white flash that lights the trees, lamp posts and puddles around the floor), `dancers` / `dogs` / `heads` /
  `beams_per_head`. The crowd layer reads the same centre for its exclusion zone and the 70 m torch/phone cull,
  so the rave is a dark island lit only by its own green. Positions were scanned with `src/rave/placement.py`.
- `ground` — `dressing` (tree rows, lamp posts, benches, bins, rubble, burnt cars on/off), `trample_radius_m` /
  `trample_strength` (how far round each crowd agent the lawn turns to mud), `fog_density` (the 1–3 m ground
  fog layer of the volumetric pass; 0 disables it).

The event timeline (flashes, tower-light failure, blackout wave, parachute flare, explosion, convoy) is
pure functions of time in `src/events.py`; the soundtrack in `src/audio/synth.py` is driven by the same
timings.

Drone paths are authored in `src/drones/drones.py::DroneSystem.PATHS` as screen-space waypoints
(x, y fraction of the opening frame, distance) so composition is explicit; the dieselpunk flights use the
same convention in `src/dieselpunk/flights.py::FlightSystem.PATHS`.

## Layers

| layer | module | what it adds |
|---|---|---|
| city / tower / bridges / terrain | `src/architecture`, `src/scene` | OSM-driven Haussmann blocks, far city, the procedural Eiffel Tower, Seine, roads, parks |
| ground (`src/core/ground.py`) | `GroundMap` | **one ground function for everything**: a 1 m/texel raster over the 1200×1140 m foreground (signed distance to the carriageway edge, surface class — pavement / asphalt / gravel allée / cobbles / lawn / water —, height, trample). Height = terrain + ±0.45 m value-noise undulation (80 m + 34 m cells) + raised lawn beds (+0.22 m) − sunken gravel allées (−0.08 m) − carriageways (kerb 0.13 m), smoothed over 3 m. A dense 2.5 m mesh is displaced by it (real normals) inside the region; the same raster is bound to the G-buffer (unit 9) and volumetric (unit 4) shaders for material / relief / fog |
| set dressing (`src/architecture/dressing.py`) | `build_dressing` | tree rows along the Champ de Mars allées and the quays (9 m apart, bare / burnt near fires), ~380 dead lamp posts (6 % flicker, 3 % dim) every 28 m along the asphalt roads, benches and bins by the trees, rubble patches, 12 burnt cars near the fires; everything placed on `ground_height()` and kept off the rave, statue, crowd exclusion zones and the armour lane |
| fires + smoke | `src/fire`, `src/smoke`, `src/fx` | 5 authored + 60 scattered fires, volumetric plumes with the two opposing profiles, flames / wisps / embers / ash billboards, the parachute flare |
| crowds + clashes | `src/crowds` | ~36 k billboards (41 k people), torch chains on Pont d'Iéna, police lines, projectiles, Molotov fires, the emergency convoy |
| armour column | `src/armour` | EAST tanks and armoured cars on Avenue du Général Margueritte, turret searchlights, EAST insignia plates |
| drones | `src/drones` | three quadcopters, drone B's searchlight finding the bridge gap |
| dieselpunk air | `src/dieselpunk` | EAST bombers / fighter vic and WEST gull-wing vic / flying wing crossing far behind the tower, a WEST surveillance airship over the Trocadéro with searchlights, faction banners on façades and poles, invented EAST / WEST insignia textures |
| press | `src/press` | the statue of the Republic in a yellow vest on the Champ de Mars lawn (x ≈ 0.23–0.47, lower band), three burning barricades on real roads, tear-gas volleys, a CRS water cannon, graffiti, tricolour |
| rave | `src/rave` | an illegal rave hiding back-right in a dark pocket (x ≈ 0.71–0.91, y ≈ 0.78–0.81, 743 m): ~300 dancers and dogs on a 128 BPM grid, a stage with two laser heads, short crisp green beams with volumetric in-scatter, punchy white strobes on frames 112–113 / 232–233 / 337–338 |
| typography | `src/typography` | the four-line statement in nine languages with static bursts at every language change |
| compositor | `src/compositor` | true 540×960 art grid, class-constrained clustering, per-class Oklab palettes (~150 entries) |

### Material ids (`o_normal.a` in the G-buffer) and FX kinds (`billboard.frag`)

| range | owner | notes |
|---|---|---|
| 1–24 | base scene (`src/architecture/city.py::MATERIALS`) | terrain, roads, water, facades, roofs, tower, drones, props… |
| 40–49, **61** | dieselpunk (`src/dieselpunk/materials.py`) | 40/41 hulls, 42/43 insignia decals, 44 engine glow, 45 airship skin, 46 nav lights, 47 exhaust, 48/49 banners, **61 prop disc** (authored as 50, remapped because 50 is the press bronze) |
| 50–60 | press (`src/press/materials.py`) | 50 bronze, 51 hi-vis vest, 52 reflective band, 53 pedestal, 54 graffiti, 55 vest figure, 56 tricolour, 57 bin, 58 barrier, 59 scorched metal, 60 water-cannon truck |
| 62–64 | set dressing (`src/architecture/dressing.py`) | 62 tree (trunk + canopy, discard holes, burnt), 63 lamp post (p1: 0 dead / 1 flicker / 2 dim; emissive head), 64 bench / bin / rubble |
| 65–69 | free | |
| 70–72 | crowds (`src/crowds`) | phone billboards, flags, projectiles |
| 73–79 | armour (`src/armour/tanks.py`) | plate, tracks, lamps, exhaust, turret ring, **78 insignia plate (samples the EAST emblem)**, antenna |
| 80–85 | rave (`src/rave/crowd.py`, `src/rave/stage.py`) | 80 dancer, 81 dog, 82 stage / decks, 83 laser beam, 84 laser dot, 85 strobe |
| 86–89 | free | |
| FX 30–35 | `src/fx/billboards.py` | flame, wisp, ember, ash, flare, flare trail |
| FX 37–39 | press | tear gas, canister spark, water-jet segment |
| FX 40–42 | rave | beam glow, dot bloom, strobe flash |

Thin materials (1-px ownership in the compositor, `pixelart.py::THIN_MATS`) include the aircraft
(40–44, 46, 47, 61), the statue / vest / flag (50–52, 55, 56) and the rave figures / beams / dots / strobes
(80, 81, 83–85); masses (airship 45, banners 48/49, pedestal 53, props 57–60, rave stage 82) are architecture.
The palette groups `laser` (green ramp) and `strobe` (white) are reserved for the rave: `laser` is a regular
group so the green-lit dancers quantise green, `strobe` is an accent.

### Texture units and light budget

G-buffer samplers: units 0–3 are the G-buffer / volumetric inputs and 4 the planar reflection (lighting
pass); **5/6** the EAST / WEST insignia (`t_insignia_east/west`), **7/8** the press vest and graffiti atlas
(`t_vest`, `t_graffiti`), **9** the ground raster (`t_ground`, RGBA16F: road distance / class+width / z /
trample, `u_groundRect`), all bound in `Renderer.gbuffer_pass`; the volumetric pass binds the same raster on
unit **4** for the ground fog.

Point lights (cap 192): 65 fires + 66 torch cells + 1 flare + 6 convoy strobes + 28 armour lamps +
13 Molotov fires + 5 press (3 barricade fires, torch cluster, truck strobe) + ≤ 15 rave (8 pool + 1 centre +
≤ 4 beam hits + 2 strobes on six frames) + ≤ 6 dieselpunk engine glows. Torch cells were trimmed from 78 to 66
(the sparsest cells) and the crowd culls every torch/phone within 70 m of the rave; the engine glows are
appended last so they are the first to be dropped when the cap is hit.
Spots (cap 4), in priority order: drone B's searchlight, one airship searchlight (`dieselpunk.airship_spots`,
the second beam is off by default), the rave's green spot, then the tank turret searchlights fill the
remaining slot (the second tank searchlight is dropped).

## Pipeline

```
OSM (Overpass) ──► features_local.json ──► procedural city / tower / bridges / terrain  (cached .npz)
                                               │
   fires ─ crowds ─ armour ─ drones ─ flights ─ press ─ rave ─ FX ┤  per frame
                                               ▼
   G-buffer (4×MRT fp16) ─► deferred lighting (192 fire/torch lights, 4 spots, sky, planar water reflection,
                              12-tap SSAO on the ambient / sky terms, fire ground bounce, aerial perspective)
         ─► billboard FX (flames, wisps, embers, ash, tear gas, water jet, laser glow / dots / strobes)
         ─► half-res volumetric raymarch (plumes, fire cores, profiles, haze, searchlight + laser in-scatter)
         ─► depth-aware composite  (1080×1920 HDR = 2× the art grid)
         ─► loop cross-dissolve (frames 0..41 blended with their +450 continuation, in HDR)
         ─► pixel-art compositor: tonemap/grade → semantic classes → class-constrained clustering →
            per-class ordered / blue-noise dither → per-class Oklab palette quantisation  (540×960)
         ─► nearest-neighbour ×2 ─► typography at 1080 px (nine languages, Archivo Narrow + Noto, safe areas) ─► PNG frames
   procedural audio (numpy) ──► Instagram prep (dilate, toe lift, chroma, blue noise, unsharp) ──► FFmpeg H.264 yuv420p + AAC
```

Source layout: `src/geography` (OSM), `src/architecture` (city, Eiffel), `src/scene` (static geometry
cache), `src/fire`, `src/smoke` (textures, plume uniforms), `src/fx`, `src/crowds`, `src/armour`, `src/drones`,
`src/dieselpunk` (aircraft, airship, banners, insignia), `src/press` (statue, barricades, tear gas, water cannon),
`src/rave` (dancers, stage, lasers, strobes),
`src/rendering` (moderngl renderer), `src/shaders` (GLSL), `src/compositor` (pixel art), `src/typography`
(multilingual statement), `src/events.py` (timeline), `src/audio` (soundtrack), `src/validation` (encode, verify,
contact sheet), `tests/`. Each new layer ships an integration note (`src/*/INTEGRATION.md`).

## Design notes

- Palette ≈ 70 % dark values; near-black sky, warm saturated fire ramp, cold blue-black neutrals, ash greys for
  the smoke, slightly desaturated architecture; no neon except the rave's green lasers. The tower is a dark lattice silhouetted against the fire-lit smoke behind it.
- Pixel art is not a filter: the image is genuinely 540×960, quantised to a ~150-colour Oklab palette (a frame
  uses ~90–160) — closer to a pre-rendered isometric background than to chunky pixel art. Thin structures
  (tower lattice, torches, figures, laser beams) keep 1-px ownership; dither is static in screen space for
  temporal stability; text is drawn at full 1080 px on top so it stays crisp.
- Lighting realism: cheap 12-tap SSAO (3 m radius) darkens the ambient / sky terms under eaves, between
  blocks and around the crowd; every large fire adds a warm ground bounce; distance desaturates and drifts
  towards a cold grey-violet (aerial perspective); specular sparkle is damped. The grade curve / tonemap are
  unchanged.
- Ground realism: the ground is no longer a flat plane. Micro-relief (±0.45 m over 30–80 m), kerbs at every
  OSM road edge (width by highway tag), raised lawn beds and sunken gravel allées on the Champ de Mars, all from
  one `GroundMap` that the terrain mesh, the crowd `GroundProbe`, the rave `placement.ground_height()`, the
  statue, fires, barricades, banners and props sample — nothing floats or sinks (`test_ground_function_consistency`).
  Materials in `gbuffer.frag`: dark grainy wet asphalt with gutter puddles (planar-reflective via the mirrored
  reflection buffer + fresnel), faint centre / edge lines, cobbles on the quays and squares (per-tile tone, worn
  edges), pale warm gravel allées, dark green-grey lawn trampled to mud where the crowd stands, lighter kerb
  stone; a procedural normal from the detail-noise derivative and the raster gradient, roughness variation,
  all ≥ 2 art px. A 1–3 m ground-fog layer (exp(−h/1.3) above the ground, 3D noise, 9 m wind drift, periodic
  over 15 s, lit by the fires / lasers / strobes) sits under the smoke. The rim term of the point lights is
  damped on horizontal surfaces (it was a flat wash that hid the relief); smoke albedo / light term −18 %, sky
  deck and horizon glow −20 %, so the dark share is ≥ 0.82 on every check frame without touching the grade.
- Rave 0–15 s: the resistance hides back-right in a dark pocket (x ≈ 0.71–0.91, y ≈ 0.78–0.81, 743 m out),
  green-lit dancers, two laser heads with short crisp beams, white strobes at 3.73 / 7.73 / 11.23 s that light
  the pocket for two frames; no fire light reaches it, the armour passes below it on screen.
- Signature moment 6.4–9.8 s: the two smoke columns flanking the tower carry two opposing anonymous
  profiles, shaped by density and by illumination; peak at 8 s.
- Secondary discovery 9.5–12.5 s: torch chains on Pont d'Iéna, a gap, one still figure, found by drone B's
  searchlight through the tower's lower arch.
- Three quadcopters: A far (speck, nav lights), B mid behind the tower with the searchlight, C near, emerging
  from the rooftop smoke; all three on screen from ~8.4 s to the end.
- Dieselpunk air: EAST bombers cross above the tower top (0.8–9.4 s and 2.6–12 s), an EAST fighter vic passes
  under the airship (3.8–8.6 s), a WEST gull-wing vic dives right→left after the profile peak (9.8–14.3 s), a
  WEST flying wing follows high and fast (11.3–14.7 s); the WEST airship holds over the Trocadéro for the
  whole loop. Everything but the airship is off screen at both ends of the loop.
- Press: the yellow-vested statue of the Republic on the lawn at ~615 m (36–39 art px), tear gas at 3.2 / 7.8 /
  11.4 / 13.0 s, water cannon 5–9 s, barricades burning throughout; the statue drifts between x ≈ 0.23 and
  0.47 with the camera loop and stays below the text block.
- Text: the statement cycles nine languages (1.05–1.1 s each from 5.05 s, Arabic holding under the fade-out,
  English back at 14.6 s); frames 0 and 449 are text-free.
- Timeline: 0.55 s flash · 1–13.5 s emergency convoy with blue strobes crossing the Champ de Mars ·
  3.0–7.4 s red parachute flare rising over the fires and drifting on the wind · 5.6–7.0 s blackout wave
  rolling in from the suburbs, 7.0 s tower lights stutter and fail · 8.6 s explosion at the Trocadéro side
  (fireball, mushrooming plume, second flash, fire decays from 12 s) · 8.4 s onwards the three drones.
- Seamless loop: closed circular camera path, HDR cross-dissolve of the first 1.4 s with the continuation of
  the ending, text fading out at 14.35 s, audio crossfaded at both ends.
- Soundtrack: a realistic, bleak, documentary-style soundscape, entirely procedural — rain, thunder, a hidden
  four-on-the-floor rave and a close bomber pass, in light binaural 3D (see below).

## Soundtrack

`src/audio/synth.py` (with `dsp.py`, `space.py`, `bed.py`, `human.py`, `machines.py`, `incidents.py`,
`master.py`, `analyze.py`) renders the 15.000 s, 48 kHz, 24-bit stereo track from **shaped noise, granular
clouds, resonator banks, small physical models and synthetic reverberation only** — no samples, no
recordings, no songs, no generative audio; deterministic (seed 1830, one independent stream per layer). The
only music is the rave's beat, and it is synthesised drum by drum (kick, hats, clap, a filtered sub pulse —
no melody); every other tonal element is mechanical (engines, rotors, the mains hum, a far car alarm and siren).

- **Acoustic space.** The camera (`camera_state`) hears the same geometry as the picture. Each source is
  placed by its real screen position, attenuated by 1/r and a night-air low-pass that tightens with distance,
  and sent to a synthetic city reverb. The main point sources (the rave, the tanks, the barricade fire, the
  water cannon, the drones, every aircraft pass) go through a **light binaural spatialiser**
  (`space.binaural`): an inter-aural time difference of up to 0.65 ms applied only above 300 Hz (per-sample,
  so moving sources glide), a frequency-dependent head shadow on the far ear (a low-pass sliding 9 kHz →
  1.6 kHz with azimuth, −0.5 … −5 dB), a half-strength power pan, and a short per-source early-reflection
  pattern (five taps, 14–80 ms, mostly from the opposite side). Screen position maps to ±55° of azimuth, so
  nothing is hard-panned, and the low end stays common to both ears — it folds to mono without comb
  hollowness (see *Checks*) and reads as "around you" on phones and earbuds as well as speakers. City reverb: `space.city_ir` (`space.city_ir`: sparse façade
  returns, then two decorrelated exponentially decaying noise tails with separate low / mid / high decay
  times). **Sound travels at 340 m/s**: the street fronts (635–680 m) are heard ~2 s after they are seen, the
  flare launch 2.8 s, the aircraft 3–5 s (through `space.retarded_pass`, which also yields the Doppler
  shift), and the 8.6 s explosion (1.52 km) is a *silent* flash until the blast lands at **13.07 s**.
- **Circular timeline.** Every noise bed is rendered 150 ms long and folded back with an equal-power seam
  crossfade; events are placed modulo the loop; reverbs are circular FFT convolutions, so the blast's tail
  (T60 ≈ 7 s below 150 Hz, with echo clusters off whole districts) rolls through the seam into the opening
  seconds; all modulations are whole numbers of cycles per loop. Linear mastering stages are zero-phase FFT
  operations on the loop; the limiter runs on two concatenated copies.
- **Layers.** *Bed:* hollow city rumble (brown noise through a slowly breathing resonant low-pass, 32–92 Hz),
  cold wind through the lattice (gusting band-limited noise plus five narrow steel resonances that only sing
  in the gusts), **steady night rain** under everything (three decorrelated granular patter streams on the
  hard surfaces near the camera, a far-city hiss, close drips — short rising plinks, each with its own
  position — and a gutter trickle off to the left; its density follows the same gust envelope as the wind and
  swells for a couple of seconds after each lightning strike), the big fire columns (turbulent low-mid roar
  with crackle grains, panned and darkened by distance, the right-bank column wider, and — in the rain — a
  steam hiss and longer sizzle grains) plus the **barricade fire** on the lawn as a close, crackle-heavy
  binaural point source, sparse closer pops and collapse crackles. *Human:* a crowd that
  is a texture, not voices (granular clouds of formant-coloured noise, surf-like waves, surges with a chant
  cadence at the clashes), sporadic far shouts (voiced formant bursts), four pea whistles, six dull
  shield / barricade clangs (struck inharmonic resonators), three bouts of dogs a kilometre away (glottal
  buzz through three formants), and **the rave** — "the resistance", hidden back-right in a dark zone
  (`rave.centre` in `scenes/paris-after-collapse/scene.json`, read at render time; currently (311.5, −333) → 633 m from the camera,
  screen x 0.67, azimuth +19°, 1.86 s of travel). It is a real **four-on-the-floor at 128 BPM — exactly 32
  beats per loop**: a kick on every beat (pitch-dropping sine body, ~250–350 Hz after the distance low-pass),
  a dull off-beat hat / clap texture that arrives as dusty hiss, and a hypnotic two-bar pulse on a filtered
  square-ish sub (no melody, nothing chiptune); the whole bus goes through a **tempo-synced dotted-eighth dub
  echo** (three repeats, each darker and 6 dB quieter), breathes ±2 dB with the gusts, drifts ±6 ms as the
  wind carries it, and is **side-chain ducked 4–6 dB for ~1.5 s** by each thunder onset (and harder by the
  blast), pumping back as the roll fades. It is a clear second focal point against the lightning — present,
  not pretty. *Machinery:* three tanks on the
  transverse avenue (25–35 Hz diesel pulse with exhaust chuff, body resonance, track squeal, sprocket
  clanks), the EAST bombers and fighter vic (radial engines: detuned firing-pulse and propeller harmonic
  stacks that beat, with delay, Doppler and air roll-off along the real flight paths), the WEST gull-wing jet
  pass, **the hero bomber** — one close radial-engine fly-by per loop along the picture's own path
  (`src/dieselpunk/hero_pass.py::HeroPass.PATH`, each screen waypoint converted with the camera at its own
  time; falls back to `hero.pass` `{start_s, end_s, closest_s, from_side, to_side}` in the config, default
  11.0–13.8 s, closest 12.4 s, left-top → right-bottom): two detuned engines with a sharp exhaust pulse and
  propeller beat, strong Doppler at ~195 m, heard from 9.8 s with the moving azimuth through the binaural
  spatialiser, and a brief paper-flutter hiss with a few flaps as the leaflets tumble past the camera — the
  airship's faint 4.8 Hz "whop", the two nearer surveillance drones (wobbling blade-pass harmonics
  + rotor hiss from 8.4 s, fading in the last second) and drone B's searchlight relay click at 9.5 s.
  *Events:* tear-gas launcher thumps (tube resonance; launch 1.6 s before the canister lands, so heard ~0.4 s
  after each landing) and canister hiss, Molotov whoomps with a little glass, the water cannon (heard
  7–11 s), the flare's launch thump and apex pop, the 50 Hz transformer-hum layer that the blackout wave
  strips away district by district (relays tripping) and kills at 7.0 s — a third of it returning at
  8.6 s, full power only over the seam — the blast (sub thump, soft-fronted boom, rumble, the city-wide
  roll-off), far glass, one car alarm and one distant siren with a little Doppler in its wake. **Thunder:**
  the lightning module (`src/weather/lightning.py`) is read at render time; the strikes seen at 4.467 s
  (3.21 km) and 11.867 s (4.71 km) and the intra-cloud flicker at 13.6 s (5.6 km) are silent when they
  flash and their thunder arrives at t + d/340 — **strike B is heard at 10.77 s, strike A at 13.98 s** (its
  9.5 s delay wraps round the loop: the roll that opens the film is last loop's lightning), the flicker a
  faint grumble at 0.07 s. Each is a tearing granular onset into a long brown-noise roll with hump-trains,
  air-filtered for the distance, spatialised to the strike's azimuth and sent through the blast's
  district-scale reverb; the lightning and the music are meant to collide — every thunder onset ducks the
  rave and swells the rain.
- **Mastering.** Night-air high shelf (−1 dB at 6 kHz, −4.5 dB at 9 kHz, −9 dB at 14 kHz), slow
  loop-periodic stereo width, a very subtle tape-like saturation, a 4×-oversampled look-ahead limiter;
  normalised to **−16 LUFS integrated** (BS.1770-4 meter in `master.py`) with **true peak ≤ −1 dBTP**.
- **Checks.** `python -m src.audio.analyze` measures duration, clipping, DC, loudness, true peak and the loop
  seam (two copies concatenated: sample step, high-passed click energy and level before/after the join) and
  writes `previews/audio_spectrogram.png` (log-frequency, dashed = seen, solid = heard),
  `previews/audio_waveform.png` and `previews/audio_stereo.png` (100 ms L/R correlation, mid / side energy
  over time, and the mono fold-down per ⅓ octave). **Mono compatibility** is measured as the energy of
  (L+R)/2 against the mean of L and R per ⅓-octave band: 0 dB = correlated, −3 dB = uncorrelated, below −6 dB
  = comb hollowness. Current render: −16.07 LUFS integrated, −1.25 dBTP true peak, no clipped samples,
  |DC| < 1e-4; mono fold-down between −3.5 dB (635–1270 Hz, where the decorrelated rain and crowd live) and
  −1.2 dB — no hollowness; seam: sample step 0.003 against a 99.9th-percentile step of 0.108 elsewhere,
  high-passed click energy at the join 0.033 vs 0.083 reference, RMS −14.9 → −15.3 dBFS across the join
  (−0.45 dB); short-term loudness ranges −19.0 … −12.1 LUFS (quiet bed, the blast and its roll at the top).
  Rendering is deterministic (identical bytes across runs).

Map data © OpenStreetMap contributors (ODbL). Fonts under the SIL Open Font License (Archivo Narrow, IBM Plex
Sans Condensed, Noto Sans / JP / SC / Devanagari / Arabic). Fictional scenario; the EAST / WEST insignia are
invented and the yellow-vest statue is a procedural re-creation in the spirit of October 2026 press photographs
(see `output/paris_after_collapse_credits.md`).
