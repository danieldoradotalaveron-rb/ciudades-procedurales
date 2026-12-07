# Biblioteca de variedad

Para quién: los agentes creadores (LLM que componen una escena a partir de la biblioteca) y el dueño del proyecto, que lee los documentos. Todo lo que sigue se ha comprobado ejecutando los registros y el validador de escena; lo que el motor aún no consume está marcado como **pendiente**. Los planos tienen su propio documento: `docs/PLANOS.md`.

Regla de oro del tema: ciudades semidestruidas, masas, personas y tono melancólico. La variedad sale de combinar piezas y de la semilla, no de escribir coordenadas. Ningún nombre de lugar vive en el código (los presets de landmark traen nombres propios solo como etiqueta de su forma; este documento puede citar París como ejemplo).

## 1. Qué hay (cifras verificadas con los registros)

Los números salen de `src.details.discover()`, `src.people.discover()`, `src.events_lib.names()`, `src.planes_lib.recipe_names()` y de listar `presets/`. El test `tests/agent/test_library_docs.py` los vuelve a comprobar:

```counts
details=10
detail_presets=41
people=12
people_presets=36
events=11
atmospheres=10
looks=12
planes=18
landmark_generators=5
landmark_presets=43
damage=8
cameras=10
moods=9
```

| Familia | Cuántos | Dónde | Descubrir |
| --- | --- | --- | --- |
| Generadores de detalle | 10 generadores, 41 presets | `src/details/`, `presets/details/` | `src/details/README.md` |
| Tipos de personas y masas | 12 tipos, 36 presets | `src/people/`, `presets/people/` | `src/people/README.md` |
| Recetas de evento | 11 | `src/events_lib/`, `presets/events/` | `python -m src.events_lib list` |
| Atmósferas | 10 (el archivo `_engine_test_haze` es de pruebas y no cuenta) | `presets/atmospheres/` | cada archivo trae `_description` y `_notes` |
| Looks | 12 (el pilar `collapse-noir-pixel` más 11) | `presets/looks/` | `python -m src.cli catalog --for "brief" --kind look` |
| Recetas de plano | 18 (4 xfg, 4 fg, 4 mid, 3 bg, 3 far; `_engine_test_rubble` es de pruebas) | `src/planes_lib/`, `presets/planes/` | `python -m src.planes_lib list` |
| Presets de landmark | 5 generadores, 43 presets | `presets/landmarks/` | `python -m src.cli catalog --for "brief" --kind landmark` |
| Niveles de daño | 8 | `presets/damage/` | `ls presets/damage`; cada archivo trae `_description`, `_notes` y `_severity` |
| Movimientos de cámara | 10 | `presets/cameras/` | `ls presets/cameras`; cada archivo trae `_suits` y `_warnings` |
| Moods | 9 | `src/agent/mood.py`, `presets/moods/` | `python -m src.cli mood --list` |

Nombres exactos (una línea por registro; el test comprueba que cada uno existe y que no falta ninguno):

```names
details: barricade, dead_tree, facade_fragment, fallen_cables, personal_objects, rubble_heap, stain_puddle, street_furniture_down, torn_banner, wrecked_vehicle
detail_presets: barricade/car_line, barricade/junk_heap, barricade/pallets_and_furniture, barricade/sandbag_wall_with_wire, dead_tree/bare_broken_tree, dead_tree/burnt_stump, dead_tree/charred_trunk, dead_tree/fallen_tree, facade_fragment/long_collapsed_run, facade_fragment/scattered_pieces, facade_fragment/single_slab, fallen_cables/downed_power_line, fallen_cables/ground_tangle, fallen_cables/pole_down_street, fallen_cables/tram_catenary, personal_objects/luggage_instances, personal_objects/mattress_camp, personal_objects/scattered_carts, personal_objects/suitcase_queue, rubble_heap/collapsed_masonry_mound, rubble_heap/scattered_street_debris, rubble_heap/small_concrete_heap, stain_puddle/ash_drift, stain_puddle/oil_sheen, stain_puddle/rain_puddle, stain_puddle/soot_patch, street_furniture_down/bench_toppled, street_furniture_down/bollards_row, street_furniture_down/lamp_post_bent, street_furniture_down/sign_post_fallen, street_furniture_down/stone_bollards_broken, torn_banner/poster_wall, torn_banner/shredded_gantry, torn_banner/street_banner, torn_banner/tattered_flag, wrecked_vehicle/bus_burnt_out, wrecked_vehicle/bus_overturned, wrecked_vehicle/car_crushed, wrecked_vehicle/car_overturned, wrecked_vehicle/van_burnt_out, wrecked_vehicle/van_overturned
people: children, dense_mass, elderly, exodus, individual, lantern_bearers, mourning_group, patrol, queue, rubble_clearing, seated, small_group
people_presets: children/orphans_huddle, children/play_groups, children/schoolyard_run, dense_mass/packed_square, dense_mass/restless_crowd, dense_mass/vigil_mass, elderly/benchmates, elderly/blanket_elders, elderly/cane_walkers, exodus/evacuation_slow, exodus/night_trek, exodus/road_flight, individual/lone_waiters, individual/night_walkers, individual/scavengers, lantern_bearers/dense_candlelight, lantern_bearers/scattered_watchers, lantern_bearers/slow_procession, mourning_group/candle_vigil, mourning_group/graveside, mourning_group/grey_gathering, patrol/checkpoint, patrol/night_watch, patrol/street_patrol, queue/night_line, queue/rain_queue, queue/supply_line, rubble_clearing/bucket_chain, rubble_clearing/hand_digging, rubble_clearing/search_team, seated/camp_circle, seated/curb_sitters, seated/waiting_rows, small_group/chatting_pairs, small_group/family_clusters, small_group/huddles
events: aftershock, birds_takeoff, cable_spark, car_fire_burst, distant_siren, drone_sweep, dust_wave, facade_collapse, green_flare, partial_blackout, smoke_column_born
atmospheres: clean_night_embers, cold_fog, dirty_snow, dust_dawn, falling_ash, light_shafts_smoke, oil_pall, rain_over_smoke, reddish_haze, salt_mist
looks: amber-dusk, ashen-noon, blue-night, bruised-violet, collapse-noir-pixel, dawn, golden-hour, grey-dawn, mist, noir-day, overcast, storm
planes: bg_broken_skyline, bg_dead_grove, bg_drifting_pall, far_birds_and_siren, far_blackout_horizon, far_horizon_glow, fg_barricade_line, fg_burnt_avenue, fg_exodus_road, fg_street_after, mid_collapsed_block, mid_crowd_and_fires, mid_relief_queue, mid_vigil_square, xfg_cables_and_ash, xfg_rubble_and_glass, xfg_scattered_belongings, xfg_wet_street_wreckage
landmark_generators: bridge, dome, fountain, lattice_tower, spire_cluster
landmark_presets: bridge/steel_truss_lift_span_fourteen_panels, bridge/steel_truss_ten_panels, bridge/steel_truss_ten_panels_collapsed_panel, bridge/stone_arch_five, bridge/stone_arch_five_missing_arch, bridge/stone_arch_roman_six_high, bridge/stone_arch_twelve_two_arms, bridge/suspension_long_span_tall_towers, bridge/suspension_masonry_towers_medium, bridge/suspension_two_towers, bridge/suspension_two_towers_dropped_deck, dome/basilica_pointed_lantern_cross, dome/byzantine_dome_on_square, dome/covered_stadium_flat_dome, dome/drum_lantern_renaissance, dome/low_dome_cubic, dome/mausoleum_onion_on_square_plinth, dome/onion_bulbous, dome/rotunda_hemisphere_oculus, fountain/cibeles, fountain/obelisk_basin, fountain/quattro_fiumi_obelisk_on_rock, fountain/three_tier, fountain/two_basin_polygon_tiers, fountain/wide_basin_central_jet, lattice_tower/broadcast_tower_two_deck, lattice_tower/curved_four_leg, lattice_tower/curved_four_leg_iron_tower, lattice_tower/observation_tower_four_leg_flag, lattice_tower/transmission_pylon_four_leg, lattice_tower/triangular_mast, lattice_tower/tripod_broadcast_tower_supertall, lattice_tower/tv_mast_triangular_wide_legs, lattice_tower/wide_base_antenna, spire_cluster/art_deco_setback_tower, spire_cluster/gothic_cathedral_chartres, spire_cluster/gothic_cathedral_cologne, spire_cluster/gothic_cathedral_notre_dame, spire_cluster/sagrada_familia, spire_cluster/stadium_floodlit_oval, spire_cluster/supertall_single_stepped, spire_cluster/supertall_trio_riverside, spire_cluster/supertall_twin_skybridge
damage: burnt_blocks, gutted_shells, half_ruined, levelled, razed_core, scuffed, shelled, skeletal
cameras: closed_spline_loop, crane_reveal, dolly_in, dolly_out, held_breath, high_to_street_descent, lateral_drift, near_ground_crawl, slow_descent, slow_orbit
moods: amber_exodus, ash_requiem, blue_blackout, fever_haze, grey_vigil, oil_pall_sky, rain_wake, salt_silence, snow_ash_still
```

### 1.1 Generadores de detalle

Cada generador es puro y determinista (`generate(params, seed, lod)`), con tamaños en metros reales, eje Z hacia arriba, centrado en x = y = 0 y punto más bajo en z = 0. Salida: lista de `Mesh` por material (o `Instance` con `output: "instances"`). Detalle completo y materiales: `src/details/README.md`.

| Generador | Para qué sirve | Presets |
| --- | --- | --- |
| `rubble_heap` | montones de escombro (cascotes, varillas, polvo) | small_concrete_heap, collapsed_masonry_mound, scattered_street_debris |
| `facade_fragment` | losas de fachada caídas; `long_collapsed_run` mide unos 43 m | single_slab, scattered_pieces, long_collapsed_run |
| `wrecked_vehicle` | coche, autobús o furgoneta volcados, quemados o aplastados | car/bus/van x overturned, burnt_out, crushed (6) |
| `street_furniture_down` | bancos, farolas dobladas, señales, bolardos | bench_toppled, lamp_post_bent, sign_post_fallen, bollards_row, stone_bollards_broken |
| `barricade` | barricadas improvisadas | pallets_and_furniture, car_line, sandbag_wall_with_wire, junk_heap |
| `personal_objects` | maletas, colchones, carros, cochecitos, fardos | suitcase_queue, mattress_camp, scattered_carts, luggage_instances |
| `fallen_cables` | tendidos y catenarias caídos (tubos de 1 a 2 cm: se pierden a más de 150 m) | downed_power_line, tram_catenary, ground_tangle, pole_down_street |
| `dead_tree` | troncos quemados, árboles secos, tocones | charred_trunk, bare_broken_tree, fallen_tree, burnt_stump |
| `torn_banner` | pancartas, carteles y banderas rasgados | street_banner, poster_wall, tattered_flag, shredded_gantry |
| `stain_puddle` | charcos, hollín, manchas de aceite (de 1 a 4 cm de grosor) | rain_puddle, soot_patch, oil_sheen, ash_drift |

Materiales que emiten (el instanciador los traduce a ids 90-97 del motor): `concrete_broken`, `stone`, `metal_burnt`, `glass`, `wood`, `cloth`, `ash`, `water`, `oil`. No existe metal limpio.

### 1.2 Personas y masas

Doce tipos, cada uno con tres presets, paleta de ropa mate (`presets/people/palettes.json`) y tabla de poses (`presets/people/poses.json`). Salida: `PersonInstance` con altura, pose, ropa, accesorios, comportamiento (`stand`, `sit`, `wait`, `shuffle`, `dig`, `wander`, `walk`, `flee`, `carry`) y funciones puras del tiempo (`position_at`, `heading_at`, `pose_at`, `visibility_at`). Guía completa: `src/people/README.md`.

| Tipo | Idea |
| --- | --- |
| `individual`, `small_group` | figuras sueltas, parejas, familias, grupos apiñados |
| `queue`, `seated` | colas (de noche, bajo la lluvia, de suministros) y gente sentada (campamento, bordillo) |
| `dense_mass`, `exodus` | masas densas y éxodo por carretera |
| `mourning_group`, `lantern_bearers` | duelo y vigilias con velas o linternas (luz con prioridad TRIM) |
| `rubble_clearing`, `patrol` | gente desescombrando y patrullas o controles |
| `children`, `elderly` | niños y ancianos |

### 1.3 Eventos

Once recetas (`presets/events/*.json`). Cada una es una lista de etapas con rangos, una curva de luz, un *kick* de cámara y la descripción de su sonido. Se expanden con `src.events_lib.expand(nombre, seed, t_s, ctx)`; el motor solo admite hoy los tipos `flash`, `flare`, `blackout_wave`, `landmark_lights_fail` y `explosion`, así que `strip_private` quita lo que espera al motor. Tabla de lo que falta: `src/events_lib/README.md`.

| Receta | Tipo de motor hoy | Kick de cámara |
| --- | --- | --- |
| `aftershock` | flash | si |
| `birds_takeoff` | flash | no |
| `cable_spark` | flash | no |
| `car_fire_burst` | explosion | si |
| `distant_siren` | flash | no |
| `drone_sweep` | flash | no |
| `dust_wave` | flash | no |
| `facade_collapse` | explosion y flash | si |
| `green_flare` | flare | no |
| `partial_blackout` | blackout_wave | no |
| `smoke_column_born` | explosion | no |

### 1.4 Atmósferas y looks

Una **atmósfera** (`presets/atmospheres/<nombre>.json`) trae dos formatos: `now`, un parche de fusión con las claves que el motor ya lee (`atmosphere`, `smoke`, `weather`), y `stack`, la pila por profundidad que espera al motor (sección 5). Un **look** (`presets/looks/<nombre>.json`) trae `grading` y `pixel_art`; se usa con `"extends": ["looks/<nombre>"]`. Un look es independiente del lugar.

| Atmósfera | Se lee como | Look con el que casa |
| --- | --- | --- |
| `dust_dawn` | polvo ocre a media altura bajo un horizonte gris rosado | grey-dawn, overcast |
| `cold_fog` | niebla azul grisácea pegada al suelo | mist, blue-night |
| `falling_ash` | ceniza que cae despacio | ashen-noon, grey-dawn |
| `rain_over_smoke` | lluvia fina contra columnas de humo oscuro (solo se dibuja con la capa `weather`) | storm, blue-night |
| `dirty_snow` | nieve sucia (hoy se aproxima con ceniza lenta) | mist, overcast |
| `reddish_haze` | calima rojiza, cielo de fiebre | amber-dusk, ashen-noon |
| `light_shafts_smoke` | rayos de luz entre el humo (hoy solo horizonte más claro y humo más denso) | grey-dawn, amber-dusk |
| `clean_night_embers` | noche limpia con brasas | blue-night, collapse-noir-pixel |
| `oil_pall` | cortina de humo aceitoso (mantén el foco iluminado) | storm, collapse-noir-pixel |
| `salt_mist` | bruma salina de costa | mist, overcast |

Looks: `collapse-noir-pixel` (noche base), `grey-dawn`, `amber-dusk`, `blue-night`, `ashen-noon`, `storm`, `mist`, `bruised-violet`, `dawn`, `overcast`, `golden-hour`, `noir-day`. Hay un límite que no se arregla desde el look: el pixel art de 540x960 ajusta los colores a una paleta fija diseñada, así que un tono sepia o un azul puro no se alcanza solo con el grade (`presets/looks/README.md`).

### 1.5 Recetas de plano y landmarks

Las 18 recetas de plano y cómo se expanden están en `docs/PLANOS.md` y `presets/planes/README.md`.

Landmarks por generador (el hero de la escena, `presets/landmarks/<generador>/`): `bridge` (8 presets), `dome` (8), `fountain` (6), `lattice_tower` (9), `spire_cluster` (9). Busca el que encaja con `python -m src.cli catalog --for "catedral gótica con dos torres" --kind landmark`.

### 1.6 Daño, cámara y moods

**Daño** (`presets/damage/*.json`): ocho niveles como datos para `city_style.damage` (`src/architecture/city_style.py`), de `scuffed` (casi intacta) a `levelled` (arrasada), ordenados por `_severity`. Claves: `collapsed_share` (edificios reducidos a un muñón), `lost_floors_share` (pierden plantas altas), `max_lost_floors` y `gutted_share` (fachadas voladas y oscurecidas); `collapsed_share + lost_floors_share` no pasa de 1. Se decide por edificio con su propia semilla, así que no mueve el resto de sorteos. Visto en una escena de prueba en arcilla (fotograma 225): los niveles 1 a 3 apenas cambian la silueta (el daño de `burnt_blocks` y `gutted_shells` es oscuridad en las ventanas, difícil de ver en arcilla), de `half_ruined` en adelante aparecen muñones y techos rotos, y `razed_core` y `levelled` aplanan el skyline. Un matiz del motor: `city_style` se lee de la escena **o** del perfil regional, nunca de los dos; `cli mood` escribe también el estilo derivado de la región cuando la escena aún no tenía `city_style`.

**Cámara** (`presets/cameras/*.json`): diez movimientos como parche para `camera.rig` (`src/core/camera_rigs.py`): `slow_descent`, `crane_reveal`, `slow_orbit`, `dolly_in`, `dolly_out`, `lateral_drift`, `closed_spline_loop`, `high_to_street_descent`, `near_ground_crawl` y `held_breath`. Cada archivo trae `_suits` (qué siluetas le van) y `_warnings`. Todos cierran el bucle de 15 s: los de tipo `move` con `ease: loop` (van y vuelven) y los de tipo `spline` con `closed: true`. Para un movimiento de una sola dirección cambia `ease` a `smoothstep` y deja que `output.loop_blend_frames` cierre la costura. Avisos: el arco de una órbita debe quedar dentro de `geo.half_angle_deg` (la cuña de OSM descargada), y las claves de un `spline` son absolutas (rumbo desde el norte), escritas para `camera.from` de 200 grados y 900 m.

**Moods** (`presets/moods/*.json`): nueve elecciones que atan look, atmósfera, daño, cámara, una receta por plano y eventos con `t_frac` en un solo bloque, todas melancólicas (la prueba exige saturación del look de 1,0 o menos, sin calidez fuerte y sin sinónimos de alegría) y distintas entre sí (distancia de Jaccard mínima entre pares y distancia de `src.metrics.distinction`). `python -m src.cli mood --list` las imprime; `python -m src.cli mood <slug> <nombre> [--write] [--out parche.json] [--seed N] [--density D]` produce **un** parche de fusión (`extends` con el look, `now` de la atmósfera, `city_style.damage`, `camera.rig`, `planes` con `{"recipe", "seed"}` por plano y los eventos expandidos con `src.events_lib` en `timeline`, con ids `mood_*`) y con `--write` lo aplica validado y lo anota en `brief.md`. Repetirlo no cambia nada y aplicar otro mood sustituye el anterior. `cli new --mood <nombre>` lo aplica al crear la escena.

| Mood | Look | Atmósfera | Daño | Cámara |
| --- | --- | --- | --- | --- |
| `amber_exodus` | `amber-dusk` | `dust_dawn` | `half_ruined` | `lateral_drift` |
| `ash_requiem` | `ashen-noon` | `falling_ash` | `burnt_blocks` | `slow_descent` |
| `blue_blackout` | `blue-night` | `clean_night_embers` | `gutted_shells` | `dolly_in` |
| `fever_haze` | `bruised-violet` | `reddish_haze` | `razed_core` | `high_to_street_descent` |
| `grey_vigil` | `grey-dawn` | `cold_fog` | `scuffed` | `held_breath` |
| `oil_pall_sky` | `storm` | `oil_pall` | `skeletal` | `crane_reveal` |
| `rain_wake` | `noir-day` | `rain_over_smoke` | `shelled` | `near_ground_crawl` |
| `salt_silence` | `mist` | `salt_mist` | `levelled` | `slow_orbit` |
| `snow_ash_still` | `overcast` | `dirty_snow` | `shelled` | `dolly_out` |

## 2. Cómo se combinan las piezas

1. **Hero y cámara.** Un preset de landmark y tres siluetas fijan el foco (`python -m src.cli new`, `layout`, `camera-fit`).
2. **Look y atmósfera forman una pareja.** El look decide el valor, el contraste y el brillo; la atmósfera decide el aire. Cada receta de plano sugiere la suya con `pair_look` y `pair_atmosphere`, y cada atmósfera nombra su look en `_notes`. Emparéjalos así: `extends` del look más el parche `now` de la atmósfera copiado en la escena (los ejemplos de abajo lo hacen).
3. **Detalles.** `details.groups` es lo que el instanciador consume hoy. Un grupo es `{generator, preset, count, depth_m, on, scale, spacing_m, seed}`. Las recetas de plano generan estos grupos por ti.
4. **Personas.** Se piden por tipo y preset (`src.people.build(tipo, preset, seed, area)`) o desde una receta de plano. Pendiente en el motor (sección 5).
5. **Eventos.** `src.events_lib.expand` da entradas de `timeline` y `kicks` da entradas de `camera.drama.kicks`. Los eventos se anclan a las keys (`t_s`), no a un tiempo cualquiera.
6. **Planos.** El bloque `planes` reúne todo lo anterior por franja de profundidad (`docs/PLANOS.md`).
7. **Descubrir.** `python -m src.cli catalog --for "<brief>" [--kind look|landmark|layer|region|module|scene|detail|people|event|atmosphere|plane] [--top N]` ordena las entradas por relevancia con TF-IDF. Indexa módulos, capas, regiones, landmarks, looks, entregas, escenas y, generados de los registros y presets, detalles (generador × preset, con tamaño y materiales medidos), personas (tipo × preset), eventos (con su tipo de motor y lo que espera), atmósferas y recetas de plano. No hay miniaturas de detalles.

## 3. Tamaños reales y LOD (legible en móvil)

Todo se modela en metros reales: persona de 1,55 a 1,88 m (anciano de 1,50 a 1,74 m, niño de 0,95 a 1,35 m), coche de 1,5 m, farola de unos 5 m, escombro de 1 m. El vídeo se ve a 540x960 píxeles de arte (1080x1920 con `pixel_scale` 2).

Regla: **una figura de menos de 3 píxeles de arte no se lee, es un punto.** Se calcula con `src.core.placement.figure_px(cfg, dist_m, height_m)` (mismo cálculo que `src.people.figure_px_height`). Con 960 px de arte de alto y vfov de 30 grados:

| Objeto | 30 m | 100 m | 300 m | 600 m | 1000 m | 3000 m |
| --- | --- | --- | --- | --- | --- | --- |
| persona de 1,7 m | 101 px | 30 px | 10 px | 5 px | 3 px | 1 px |
| niño de 1,1 m | 66 | 20 | 7 | 3 | 2 | 0,7 |
| coche volcado de 1,5 m | 90 | 27 | 9 | 4,5 | 2,7 | 0,9 |
| escombro de 1 m | 60 | 18 | 6 | 3 | 1,8 | 0,6 |
| farola de 5 m | 299 | 90 | 30 | 15 | 9 | 3 |
| árbol seco de 8 m | 478 | 143 | 48 | 24 | 14 | 4,8 |

LOD de personas (`src.people.lod_for_px_height`): `dot` por debajo de 3 px (un punto del color del torso, sin accesorios ni movimiento), `blob` de 3 a 8, `billboard` de 8 a 24 y `detail` a partir de 24. Las masas densas por debajo de 3 px se funden en puntos por celda. El instanciador de detalles descarta lo que mide menos de medio píxel de arte, así que lo lejano no cuesta nada. Cada generador de detalle tiene versión `near` y `far` (de 3 a 20 veces menos triángulos).

Consecuencias para componer:
- Pon a las **personas y los detalles pequeños en xfg y fg** (hasta 250 m). A partir de unos 600 m ya solo cuentan los volúmenes grandes, las columnas de humo, los eventos y la atmósfera. Por eso las recetas bg y far escalan los detalles (de 8 a 70 veces) y se apoyan en eventos y atmósfera.
- Lo que no se lee a 540x960 no aporta: no pidas cables a 300 m ni charcos a 600 m.
- Presupuesto: una receta de plano no debe pasar de +0,3 s por frame en `final`; las luces del motor son 192 y los spots 4, y `lantern_bearers` o `mourning_group` con velas gastan luces TRIM.

## 4. Ejemplos de escenas completas

Todos están compuestos solo con recetas, sin coordenadas. Convención de la documentación: un bloque ` ```json validate-scene ` es un parche de escena que el test mezcla (fusión recursiva) con la base mínima siguiente y valida con `src.scene.schema.validate`. La base:

```json scene-base
{
  "version": 1,
  "seed": 11,
  "place": {
    "name": "Example",
    "origin": {
      "lat": 0.0,
      "lon": 0.0
    },
    "relief": {
      "type": "dem",
      "sources": [
        "copernicus-glo-30"
      ],
      "res_m": 10.0
    }
  },
  "output": {
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "frames": 300,
    "pixel_scale": 2
  },
  "camera": {
    "height_m": 60,
    "vfov_deg": 30
  }
}
```

Resultado de validar los cinco ejemplos (ejecutado con `PYTHONPATH=. .venv/bin/python`, `validate(merge(BASE, ejemplo), scene_root)`):

```
exodus  errors: []  warnings: [keys: missing ... (version 1 scene: warning only)]
vigil   errors: []  warnings: [keys: missing ... (version 1 scene: warning only)]
avenue  errors: []  warnings: [keys: missing ... (version 1 scene: warning only)]
rain    errors: []  warnings: [keys: missing ... (version 1 scene: warning only)]
direct  errors: []  warnings: [keys: missing ... (version 1 scene: warning only)]
```

El único aviso es que la base mínima no lleva las tres keys de silueta (en una escena real `cli new` las crea). Los parches sirven tal cual sobre una escena real: `python -m src.cli apply <slug> parche.json`.

**Sobre el render de `planes`.** Desde el commit 79f94e3 el motor expande las recetas con `src.planes_lib.expand_recipe` (`src/scene/resolve.py::expand_planes`): resuelve `{"range"}`, `{"choice"}`, `chance` y `density`, y aplica como valores por defecto el `now` de la atmósfera emparejada y el look de `pair_look` (el `extends` y los bloques de la escena mandan). Cada entrada de `planes` debe ser un dict (`{"recipe": "..."}`): un nombre suelto da `AttributeError`. `people` y `events` de la receta se guardan en `plane_people` y `plane_events` y de momento ningún módulo los consume (los eventos hay que anclarlos con `src.events_lib.expand`). `python -m src.planes_lib expand` sigue sirviendo para ver o pegar los grupos concretos.

### Ejemplo 1: éxodo entre la niebla

Una carretera de gente que huye, niebla fría baja y pájaros en el horizonte. Look `mist`, atmósfera `cold_fog`.

```json validate-scene
{
  "extends": [
    "looks/mist"
  ],
  "seed": 2101,
  "planes": {
    "extreme_foreground": {
      "recipe": "xfg_scattered_belongings",
      "density": 0.7
    },
    "foreground": {
      "recipe": "fg_exodus_road",
      "density": 0.9
    },
    "midground": {
      "recipe": "mid_relief_queue",
      "density": 1.0
    },
    "background": {
      "recipe": "bg_broken_skyline",
      "density": 1.0
    },
    "far": {
      "recipe": "far_birds_and_siren",
      "density": 1.0
    },
    "atmosphere": {
      "recipe": "cold_fog"
    }
  },
  "atmosphere": {
    "haze_density": 0.00042,
    "haze_height_falloff": 0.0065,
    "haze_color": [
      0.07,
      0.085,
      0.1
    ],
    "sky_zenith": [
      0.012,
      0.018,
      0.03
    ],
    "sky_horizon": [
      0.09,
      0.11,
      0.13
    ],
    "ash_density": 0.04,
    "ember_density": 0.1
  },
  "smoke": {
    "density": 0.6,
    "wind": [
      0.2,
      0.2
    ],
    "wind_speed": 0.4
  }
}
```

### Ejemplo 2: vigilia nocturna con apagón

Barricada, plaza con velas y linternas, apagón parcial a los 4 s (receta `partial_blackout`). Look `blue-night`, atmósfera `clean_night_embers`.

```json validate-scene
{
  "extends": [
    "looks/blue-night"
  ],
  "seed": 2202,
  "planes": {
    "extreme_foreground": {
      "recipe": "xfg_cables_and_ash",
      "density": 0.5
    },
    "foreground": {
      "recipe": "fg_barricade_line",
      "density": 0.8
    },
    "midground": {
      "recipe": "mid_vigil_square",
      "density": 1.0
    },
    "background": {
      "recipe": "bg_dead_grove",
      "density": 0.8
    },
    "far": {
      "recipe": "far_blackout_horizon",
      "density": 1.0
    },
    "atmosphere": {
      "recipe": "clean_night_embers"
    }
  },
  "atmosphere": {
    "haze_density": 5e-05,
    "haze_height_falloff": 0.003,
    "haze_color": [
      0.02,
      0.025,
      0.04
    ],
    "sky_zenith": [
      0.002,
      0.003,
      0.009
    ],
    "sky_horizon": [
      0.02,
      0.022,
      0.04
    ],
    "ash_density": 0.05,
    "ember_density": 2.4
  },
  "smoke": {
    "density": 0.8,
    "wind": [
      -0.3,
      0.6
    ],
    "wind_speed": 0.8
  },
  "timeline": [
    {
      "id": "partial_blackout_wave",
      "type": "blackout_wave",
      "t_s": 4.0,
      "dur_s": 2.792,
      "end_s": 6.792,
      "from_m": 2867.151,
      "return_s": 8.185,
      "residual": 0.454,
      "flicker": 0.181,
      "comment": "partial_blackout: Street by street the windows go dark and part of the city comes back, flickering."
    }
  ]
}
```

### Ejemplo 3: avenida ardiendo al crepúsculo

Coche que arde de golpe a los 5,5 s con su kick de cámara, masa densa con hogueras, humo en el fondo y brillo en el horizonte. Look `amber-dusk`, atmósfera `reddish_haze`.

```json validate-scene
{
  "extends": [
    "looks/amber-dusk"
  ],
  "seed": 2303,
  "planes": {
    "extreme_foreground": {
      "recipe": "xfg_rubble_and_glass",
      "density": 0.7
    },
    "foreground": {
      "recipe": "fg_burnt_avenue",
      "density": 0.9
    },
    "midground": {
      "recipe": "mid_crowd_and_fires",
      "density": 1.0
    },
    "background": {
      "recipe": "bg_drifting_pall",
      "density": 1.0
    },
    "far": {
      "recipe": "far_horizon_glow",
      "density": 1.0
    },
    "atmosphere": {
      "recipe": "reddish_haze"
    }
  },
  "atmosphere": {
    "haze_density": 0.00034,
    "haze_height_falloff": 0.003,
    "haze_color": [
      0.17,
      0.075,
      0.05
    ],
    "sky_zenith": [
      0.04,
      0.02,
      0.02
    ],
    "sky_horizon": [
      0.3,
      0.12,
      0.07
    ],
    "ash_density": 0.25,
    "ember_density": 0.4
  },
  "smoke": {
    "density": 0.9,
    "wind": [
      0.7,
      0.2
    ],
    "wind_speed": 1.8
  },
  "timeline": [
    {
      "id": "car_fire_burst_pop",
      "type": "explosion",
      "t_s": 5.5,
      "at": {
        "xy": [
          33.482,
          90.647
        ]
      },
      "flash": {
        "dur_s": 0.251,
        "amp": 0.689
      },
      "light": {
        "decay_s": 0.245,
        "end_after_s": 4.346
      },
      "comment": "car_fire_burst: A wrecked car goes up all at once: a bright pop, then a steady fire that burns on; sometimes a smaller second burst."
    },
    {
      "id": "car_fire_burst_tank",
      "type": "explosion",
      "t_s": 6.498,
      "at": {
        "xy": [
          33.505,
          94.795
        ]
      },
      "flash": {
        "dur_s": 0.132,
        "amp": 0.154
      },
      "light": {
        "decay_s": 0.102,
        "end_after_s": 1.449
      },
      "comment": "car_fire_burst: A wrecked car goes up all at once: a bright pop, then a steady fire that burns on; sometimes a smaller second burst."
    }
  ],
  "camera": {
    "drama": {
      "kicks": [
        {
          "name": "car_fire_burst",
          "t_s": 5.5,
          "pos_m": 0.48,
          "ang_deg": 0.15,
          "decay_s": 0.651,
          "hz": 5.596
        }
      ]
    }
  }
}
```

### Ejemplo 4: derrumbe bajo la lluvia

Derrumbe de fachada a los 6 s (explosión más polvo y kick), calle mojada y lluvia sobre humo. Necesita la capa `weather`. Look `storm`, atmósfera `rain_over_smoke`.

```json validate-scene
{
  "extends": [
    "looks/storm"
  ],
  "seed": 2404,
  "layers": [
    "weather"
  ],
  "planes": {
    "extreme_foreground": {
      "recipe": "xfg_wet_street_wreckage",
      "density": 0.6
    },
    "foreground": {
      "recipe": "fg_street_after",
      "density": 0.7
    },
    "midground": {
      "recipe": "mid_collapsed_block",
      "density": 0.9
    },
    "background": {
      "recipe": "bg_broken_skyline",
      "density": 1.0
    },
    "far": {
      "recipe": "far_birds_and_siren",
      "density": 1.0
    },
    "atmosphere": {
      "recipe": "rain_over_smoke"
    }
  },
  "atmosphere": {
    "haze_density": 0.0003,
    "haze_height_falloff": 0.005,
    "haze_color": [
      0.05,
      0.055,
      0.065
    ],
    "sky_zenith": [
      0.008,
      0.01,
      0.02
    ],
    "sky_horizon": [
      0.05,
      0.05,
      0.058
    ],
    "ash_density": 0.12,
    "ember_density": 0.5
  },
  "smoke": {
    "density": 1.0,
    "wind": [
      -0.6,
      0.8
    ],
    "wind_speed": 2.2
  },
  "timeline": [
    {
      "id": "facade_collapse_blast",
      "type": "explosion",
      "t_s": 6.0,
      "at": {
        "xy": [
          34.035,
          109.576
        ]
      },
      "flash": {
        "dur_s": 0.58,
        "amp": 0.632
      },
      "light": {
        "decay_s": 0.318,
        "end_after_s": 1.092
      },
      "comment": "facade_collapse: A building face lets go: a hard warm flash, a long light tail and a dust glow that lingers over the roofs."
    },
    {
      "id": "facade_collapse_dust",
      "type": "flash",
      "t_s": 6.899,
      "dur_s": 1.708,
      "amp": 0.098,
      "comment": "facade_collapse: A building face lets go: a hard warm flash, a long light tail and a dust glow that lingers over the roofs."
    }
  ],
  "camera": {
    "drama": {
      "kicks": [
        {
          "name": "facade_collapse",
          "t_s": 6.0,
          "pos_m": 1.398,
          "ang_deg": 0.754,
          "decay_s": 1.016,
          "hz": 3.828
        }
      ]
    }
  }
}
```

### Ejemplo 5: mezcla de grupos directos y receta

Para cuando una receta no basta: tres grupos de `details.groups` escritos a mano (barricada de sacos, troncos quemados, hollín) más una receta de plano medio con densidad 0,6. Look `ashen-noon`, atmósfera `falling_ash`.

```json validate-scene
{
  "extends": [
    "looks/ashen-noon"
  ],
  "seed": 2505,
  "details": {
    "groups": [
      {
        "generator": "barricade",
        "preset": "sandbag_wall_with_wire",
        "count": 4,
        "depth_m": [
          40,
          160
        ],
        "on": "road",
        "scale": [
          1.0,
          1.2
        ],
        "spacing_m": 14,
        "seed": 5
      },
      {
        "generator": "dead_tree",
        "preset": "charred_trunk",
        "count": 12,
        "depth_m": [
          60,
          400
        ],
        "on": "open",
        "scale": [
          0.9,
          1.4
        ],
        "seed": 6
      },
      {
        "generator": "stain_puddle",
        "preset": "soot_patch",
        "count": 10,
        "depth_m": [
          10,
          80
        ],
        "on": "any",
        "scale": [
          1.0,
          2.0
        ],
        "seed": 7
      }
    ]
  },
  "planes": {
    "midground": {
      "recipe": "mid_relief_queue",
      "density": 0.6
    },
    "atmosphere": {
      "recipe": "falling_ash"
    }
  },
  "atmosphere": {
    "haze_density": 0.0002,
    "haze_height_falloff": 0.0038,
    "haze_color": [
      0.07,
      0.065,
      0.062
    ],
    "sky_zenith": [
      0.018,
      0.018,
      0.02
    ],
    "sky_horizon": [
      0.085,
      0.075,
      0.07
    ],
    "ash_density": 1.1,
    "ember_density": 0.35
  },
  "smoke": {
    "density": 1.1,
    "wind": [
      -0.4,
      0.6
    ],
    "wind_speed": 1.1
  }
}
```

## 5. Qué es real hoy y qué espera al motor

Comprobado leyendo el código de `generator` (no las notas): `src/scene/resolve.py::expand_planes`, `src/architecture/instancer.py`, `src/architecture/city.py`, `src/timeline.py`, `src/scene/schema.py` y `src/layers/library/`.

| Id | Qué | Estado | Evidencia |
| --- | --- | --- | --- |
| A8 capas plugin | `src/layers/library/<capa>/layer.py` | entregado (solo existe `dust_motes`) | `src/layers/library/` |
| A10 instanciador | `details.groups` -> mallas | entregado | `src/architecture/instancer.py` |
| A11 planos | `planes` -> `details.groups` y bloques | **entregado** (commit 79f94e3). Expande con `src.planes_lib.expand_recipe`: `{"range"}`, `{"choice"}`, `chance`, `min_density`, `density`, `seed`, `layers`, y como valores por defecto el `now` de `pair_atmosphere` y el look de `pair_look`. Exige entradas dict (`{"recipe": ...}`). `people` y `events` quedan en `plane_people` y `plane_events` sin consumidor; `stack` no se lee | `src/scene/resolve.py::expand_planes`, comprobado expandiendo `mid_collapsed_block` (el `pair_look` cambió la saturación del grade) |
| A12 daño de edificios | `city_style.damage` | **entregado**. `collapsed_share`, `lost_floors_share`, `max_lost_floors`, `gutted_share`; los ocho niveles de `presets/damage/` lo usan | `src/architecture/city_style.py::building_damage` |
| A13 pila de atmósfera por profundidad | `stack` | **pendiente**. Ningún código lee `stack`; hoy un único `haze_density` aproxima toda la pila, y la nieve se aproxima con ceniza. Se aplica `now` (copiado a mano en la escena) | búsqueda de `stack` en `src/` |
| A14 tipos de evento extensibles | registro de tipos | **pendiente**. El esquema acepta `flash`, `flare`, `blackout_wave`, `landmark_lights_fail`, `explosion`, `teargas_volley`, `police_charges`, `molotov_throws`. Sin registro: las recetas dejan `_pending` (polvo que cae, bandada, chispas, sirena, dron, columna de humo, bengala verde, sonido) y no se pueden meter en `timeline` | `src/scene/schema.py`, `src/timeline.py` |
| A15 personas billboard | colores de ropa, poses, complexión, accesorios y LOD por instancia | **pendiente**. Ningún módulo del motor importa `src.people`; las multitudes actuales usan un color oscuro por semilla | `src/crowds/agents.py` sigue siendo el único camino |
| Personas en planos | región a partir de `on` y `depth_m` | pendiente (depende de A15) | el bloque `people` de las recetas llega a `plane_people` y nada lo consume |
| Catálogo | `cli catalog --for` indexa detalles, personas, eventos, atmósferas y planos | hecho para esas cinco familias (`--kind detail/people/event/atmosphere/plane`, sin miniaturas de detalles); **pendiente** indexar `presets/damage`, `presets/cameras` y `presets/moods` | `python -m src.cli catalog --json` |

Dicho de forma práctica, hoy un agente puede: elegir look y atmósfera (`extends` más el parche `now`), poner grupos de detalle (a mano o con `planes_lib expand`), anclar eventos de tipos del motor en la línea de tiempo con sus kicks y hacer cámara y landmarks. Aún no puede: pedir personas diferenciadas por ropa y pose en pantalla, tipos de evento nuevos con efectos propios, una pila de niebla por profundidad.

## 6. Reglas para quien añada piezas

- Un generador nuevo sirve para al menos 3 presets y no nombra lugares.
- Todo lo aleatorio sale de la semilla de la escena. Los rangos se escriben como `{"range": [lo, hi]}` y `{"choice": [...]}`.
- Toda clave es opcional y no cambia el significado de otra. Una escena antigua se renderiza igual.
- El test `tests/agent/test_library_docs.py` falla si este documento cita un archivo que no existe, un nombre que no está en el registro o un ejemplo que no valida.
