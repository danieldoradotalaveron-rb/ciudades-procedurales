# Prueba de concepto G8: seis escenas desde texto

Para quién: el dueño del proyecto y B/STUDIO, que consumen la gramática. Generado por `python -m src.grammar proof` (no se edita a mano).

## Qué se hizo

Seis prompts del tema, **solo texto**, pasan por el mismo camino sin código específico de ninguno: `parse` (reglas, `src/grammar/parse.py`) → `compose` (`src/grammar/compose.py`) → bifurcación de una escena con datos reales (`smoke-barcelona`: sus datos y caché, otra `scene.json`) → un fotograma final (frame 225, t = 7,5 s) renderizado con el motor. El motor dibuja los kits y las personas por sí mismo (`type: kit`, `kit:<n>`, `people.groups`); `engine_shim.install()` solo parchea lo que un motor más viejo no haga.

![hoja de contacto](img/g8_contact_sheet.jpg)

Los kits que usan estas escenas, dibujados en CPU (sombreado plano, vista oblicua):

![kits](img/g8_kits.jpg)

## p1

> Una catedral brutalista abandonada, parcialmente sumergida, rodeada de estructuras industriales oxidadas. Pixel art oscuro, luz rojiza, drones inspeccionando las ruinas y una cámara que desciende lentamente hacia el interior.

- **Se entendió:** look `collapse-noir-pixel`, atmósfera `reddish_haze`, ritmo `slow`, eje narrativo `aftermath`, eje estructural `industrial_complex`.
- **Héroe:** `cathedral/brutalist_slab_nave`. **Planos:** background: `bg_dead_grove`, far: `far_blackout_horizon`, midground: `mid_collapsed_block`, extreme_foreground: `xfg_cables_and_ash`. **Eventos:** `dust_wave_front`, `birds_takeoff_anchor`.
- **Parser:** solo reglas.

| | Qué se pidió | Con qué se representa |
|---|---|---|
| ✔ | look | look «collapse-noir-pixel» |
| ✔ | atmósfera | atmósfera «reddish_haze» |
| ✔ | «brutalista» | léxico: traits brutalist; ajusta grading.contrast, grading.saturation — no aplicado: look noir-day (quedó collapse-noir-pixel) |
| ✔ | «abandonado» | léxico: damage 0.5; narrative aftermath; pace slow; ajusta fires.global_intensity, planes.density |
| ✔ | «sumergido» | léxico: water partial; ajusta atmosphere.haze_density, smoke.density — no aplicado: atmosphere salt_mist (quedó reddish_haze); structural waterfront (quedó industrial_complex) |
| ✔ | «industrial» | léxico: structural industrial_complex; look collapse-noir-pixel; atmosphere reddish_haze; ajusta grading.saturation, smoke.density |
| ✔ | «oxidado» | léxico: damage 0.5; ajusta grading.saturation, grading.warm_bias — no aplicado: look amber-dusk (quedó collapse-noir-pixel) |
| ✔ | «pixel art» | léxico: render pixel; ajusta pixel_art.palette_size |
| ✔ | «tenue» | léxico: look collapse-noir-pixel; ajusta grading.exposure, grading.shadow_lift, grading.vignette — no aplicado: atmosphere clean_night_embers (quedó reddish_haze) |
| ✔ | «rojizo» | léxico: look collapse-noir-pixel; atmosphere reddish_haze; light reddish; ajusta atmosphere.ember_density, fires.global_intensity, grading.warm_bias |
| ✔ | «vigilado» | léxico: behaviours inspect; ajusta camera.drama.shake.pos_m — no aplicado: narrative tension (quedó aftermath) |
| ✔ | «en ruinas» | léxico: narrative aftermath; ajusta planes.density — no aplicado: damage 0.8 (quedó 0.5); structural ruin_field (quedó industrial_complex) |
| ✔ | «descenso» | léxico: camera_moves descend; pace slow; framing low_angle; ajusta camera.drama.crane_m |
| ✔ | «entra» | léxico: camera_moves enter_interior; interior True; pace slow |
| ✔ | landmark «cathedral» | kit cathedral/brutalist_slab_nave — sus comportamientos animados (giro, humo, cesión) esperan a A14 |
| ✔ | daño de la ciudad 0.50 | city_style.damage (A12) |
| ≈ | agua «partial» | niebla salina y charcos; el nivel del agua sobre los edificios no es un parámetro — water_level_m solo cubre el relieve DEM (G→A) |
| ✔ | encuadre | cámara a 319 m, 70 m de altura: el héroe (41 m) ocupa ~55% del cuadro |
| ✔ | objeto «industrial_plant» | kit industrial_plant/foundry_sheds como grupo del instanciador |
| ✔ | objeto «drones» | capa drones — su colocación la rellena `cli layout` |
| ✔ | objeto «dead_tree» | detalle dead_tree/bare_broken_tree |
| ✔ | objeto «stain_puddle» | detalle stain_puddle/ash_drift |
| ✔ | objeto «rubble_heap» | detalle rubble_heap/collapsed_masonry_mound |
| ✔ | plano bg | receta «bg_dead_grove» |
| ✔ | plano far | receta «far_blackout_horizon» |
| ✔ | plano mid | receta «mid_collapsed_block» |
| ✔ | plano xfg | receta «xfg_cables_and_ash» |
| ✔ | evento «birds_takeoff» | receta birds_takeoff en k2 (t = 8.6 s) |
| ✔ | evento «dust_wave» | receta dust_wave en k1 (t = 2.5 s) |
| ✔ | cámara «descend» | rig move (dz_m -90.0, dolly_m 120.0) × ritmo slow |
| ✘ | cámara «enter_interior» | — — la cámara no entra en interiores todavía (hace falta un rig y un interior; G→A) |
| ≈ | comportamiento «inspect» | capa drones con sus waypoints — los drones no tienen todavía un comportamiento de inspección (G→A) |

## p2

> Una columna de gente huye por una avenida cubierta de ceniza al amanecer; humo en el horizonte, una farola doblada en primer plano, la cámara sube lenta.

- **Se entendió:** look `grey-dawn`, atmósfera `dust_dawn`, ritmo `slow`, eje narrativo `—`, eje estructural `—`.
- **Héroe:** `ninguno`. **Planos:** background: `bg_drifting_pall`. **Eventos:** `smoke_column_born_base`.
- **Parser:** solo reglas.

| | Qué se pidió | Con qué se representa |
|---|---|---|
| ✔ | look | look «grey-dawn» |
| ✔ | atmósfera | atmósfera «dust_dawn» |
| ✔ | «cenizo» | léxico: look grey-dawn; ajusta atmosphere.ash_density, grading.saturation — no aplicado: atmosphere falling_ash (quedó dust_dawn) |
| ✔ | «amanecer» | léxico: look grey-dawn; atmosphere dust_dawn; ajusta grading.exposure, grading.saturation |
| ✔ | «humeante» | léxico: ajusta atmosphere.haze_density, smoke.density — no aplicado: atmosphere oil_pall (quedó dust_dawn) |
| ✔ | «asciende» | léxico: camera_moves rise; pace slow; ajusta camera.drama.crane_m |
| ✔ | «lento» | léxico: pace slow; ajusta camera.drama.dolly_m, camera.drama.lateral_m, camera.drama.shake.pos_m |
| · | landmark | ninguno: la cámara mira al origen — el texto no nombra una estructura principal |
| ✔ | personas «exodus» | people/exodus/road_flight (A15, repartidas por el solver sobre suelo visible) |
| ✔ | objeto «street_furniture_down» | detalle street_furniture_down/lamp_post_bent |
| ✔ | plano bg | receta «bg_drifting_pall» |
| ✔ | evento «smoke_column_born» | receta smoke_column_born en k2 (t = 8.6 s) |
| ✔ | cámara «rise» | rig move (dz_m 70.0) × ritmo slow |

## p3

> Una plaza de piedra de noche, miles de velas, gente de pie en silencio y una torre de telecomunicaciones apagada al fondo.

- **Se entendió:** look `collapse-noir-pixel`, atmósfera `clean_night_embers`, ritmo `slow`, eje narrativo `vigil`, eje estructural `—`.
- **Héroe:** `tv_mast_triangular_wide_legs`. **Planos:** midground: `mid_vigil_square`. **Eventos:** `partial_blackout_wave`.
- **Parser:** solo reglas.

| | Qué se pidió | Con qué se representa |
|---|---|---|
| ✔ | look | look «collapse-noir-pixel» |
| ✔ | atmósfera | atmósfera «clean_night_embers» |
| ✔ | «nocturno» | léxico: look collapse-noir-pixel; atmosphere clean_night_embers; ajusta fires.global_intensity, grading.exposure |
| ✔ | «vigilia» | léxico: narrative vigil; pace slow; look collapse-noir-pixel; focus crowd; ajusta grading.warm_bias |
| ✔ | landmark «lattice_tower» | generador lattice_tower/tv_mast_triangular_wide_legs |
| ✔ | personas «lantern_bearers» | people/lantern_bearers/dense_candlelight (A15, repartidas por el solver sobre suelo visible) |
| ✔ | personas «mourning_group» | people/mourning_group/candle_vigil (A15, repartidas por el solver sobre suelo visible) |
| ✔ | plano mid | receta «mid_vigil_square» |
| ✔ | evento «partial_blackout» | receta partial_blackout en k2 (t = 8.6 s) |

## p4

> Grúas y depósitos sobre agua negra, niebla fría, sin color, casi sin gente; una sirena lejana y una grúa que gira.

- **Se entendió:** look `mist`, atmósfera `cold_fog`, ritmo `steady`, eje narrativo `—`, eje estructural `—`.
- **Héroe:** `industrial_plant/dockside_cranes`. **Planos:** —. **Eventos:** `distant_siren_pulse0`, `distant_siren_pulse1`, `distant_siren_pulse2`, `distant_siren_pulse3`.
- **Parser:** solo reglas.

| | Qué se pidió | Con qué se representa |
|---|---|---|
| ✔ | look | look «mist» |
| ✔ | atmósfera | atmósfera «cold_fog» |
| ✔ | «brumoso» | léxico: atmosphere cold_fog; look mist; ajusta atmosphere.haze_density, grading.contrast, smoke.density |
| ✔ | «frío» | léxico: look mist; atmosphere cold_fog; light cold; ajusta grading.saturation, grading.warm_bias |
| ✔ | «monocromo» | léxico: render mono; look mist; ajusta grading.saturation |
| ✔ | «vacío» | léxico: damage 0.5; ajusta fires.global_intensity, planes.density |
| ✔ | render mono | pixel_art.style «mono» |
| ✔ | landmark «industrial_plant» | kit industrial_plant/dockside_cranes — sus comportamientos animados (giro, humo, cesión) esperan a A14 |
| ✔ | daño de la ciudad 0.50 | city_style.damage (A12) |
| ≈ | agua «shore» | niebla salina y charcos; el nivel del agua sobre los edificios no es un parámetro — water_level_m solo cubre el relieve DEM (G→A) |
| ✔ | encuadre | cámara a 408 m, 87 m de altura: el héroe (44 m) ocupa ~42% del cuadro |
| ✔ | evento «distant_siren» | receta distant_siren en k2 (t = 8.6 s) |
| ≈ | comportamiento «rotate» | lo declara el kit (`Behaviour`), con la parte animada aparte en `part_meshes` — A14 aún no ejecuta los comportamientos de los kits |

## p5

> Rascacielos con el tercio superior derrumbado, polvo ámbar, un puente cortado y pájaros que despegan al atardecer.

- **Se entendió:** look `amber-dusk`, atmósfera `dust_dawn`, ritmo `steady`, eje narrativo `aftermath`, eje estructural `ruin_field`.
- **Héroe:** `supertall_twin_skybridge`. **Planos:** midground: `mid_collapsed_block`, extreme_foreground: `xfg_rubble_and_glass`. **Eventos:** `birds_takeoff_anchor`.
- **Parser:** solo reglas.

| | Qué se pidió | Con qué se representa |
|---|---|---|
| ✔ | look | look «amber-dusk» |
| ✔ | atmósfera | atmósfera «dust_dawn» |
| ✔ | «en ruinas» | léxico: damage 0.8; narrative aftermath; structural ruin_field; ajusta planes.density |
| ✔ | «polvoriento» | léxico: atmosphere dust_dawn; ajusta atmosphere.haze_density, grading.warm_bias — no aplicado: look ashen-noon (quedó amber-dusk) |
| ✔ | «cálido» | léxico: look amber-dusk; atmosphere dust_dawn; light warm; ajusta grading.halation_amount, grading.warm_bias |
| ✔ | «atardecer» | léxico: look amber-dusk; atmosphere dust_dawn; ajusta grading.warm_bias |
| ✔ | landmark «spire_cluster» | generador spire_cluster/supertall_twin_skybridge |
| ✔ | daño de la ciudad 0.80 | city_style.damage (A12) |
| ✔ | objeto «bridge_span» | kit bridge_span/stone_arches_one_span_down como grupo del instanciador |
| ✔ | objeto «rubble_heap» | detalle rubble_heap/collapsed_masonry_mound |
| ✔ | objeto «facade_fragment» | detalle facade_fragment/scattered_pieces |
| ✔ | plano mid | receta «mid_collapsed_block» |
| ✔ | plano xfg | receta «xfg_rubble_and_glass» |
| ✔ | evento «birds_takeoff» | receta birds_takeoff en k2 (t = 8.6 s) |

## p6

> Un campo abierto de ruinas con estatuas y arcos caídos, lluvia fina, cielo violeta, una persona sola caminando, la cámara orbita despacio.

- **Se entendió:** look `bruised-violet`, atmósfera `rain_over_smoke`, ritmo `slow`, eje narrativo `aftermath`, eje estructural `monument_field`.
- **Héroe:** `ruin_field/monument_garden`. **Planos:** midground: `mid_collapsed_block`, extreme_foreground: `xfg_rubble_and_glass`. **Eventos:** `facade_collapse_blast`, `facade_collapse_dust`, `dust_wave_front`.
- **Parser:** solo reglas.

| | Qué se pidió | Con qué se representa |
|---|---|---|
| ✔ | look | look «bruised-violet» |
| ✔ | atmósfera | atmósfera «rain_over_smoke» |
| ✔ | «inmenso» | léxico: framing wide; horizon low; ajusta camera.drama.crane_m, planes.density |
| ✔ | «en ruinas» | léxico: damage 0.8; narrative aftermath; ajusta planes.density — no aplicado: structural ruin_field (quedó monument_field) |
| ✔ | «lluvioso» | léxico: atmosphere rain_over_smoke; ajusta grading.contrast, weather.rain_strength — no aplicado: look storm (quedó bruised-violet) |
| ✔ | «violeta» | léxico: look bruised-violet; light violet; ajusta grading.saturation, grading.warm_bias |
| ✔ | «órbita» | léxico: camera_moves orbit; pace slow; ajusta camera.drama.lateral_m |
| ✔ | «lento» | léxico: pace slow; ajusta camera.drama.dolly_m, camera.drama.lateral_m, camera.drama.shake.pos_m |
| ✔ | landmark «ruin_field» | kit ruin_field/monument_garden — sus comportamientos animados (giro, humo, cesión) esperan a A14 |
| ✔ | daño de la ciudad 0.80 | city_style.damage (A12) |
| ✔ | encuadre | cámara a 317 m, 60 m de altura: el héroe (8 m) ocupa ~30% del cuadro |
| ✔ | personas «individual» | people/individual/night_walkers (A15, repartidas por el solver sobre suelo visible) |
| ✔ | objeto «weather» | capa weather — su colocación la rellena `cli layout` |
| ✔ | objeto «rubble_heap» | detalle rubble_heap/collapsed_masonry_mound |
| ✔ | objeto «facade_fragment» | detalle facade_fragment/scattered_pieces |
| ✔ | plano mid | receta «mid_collapsed_block» |
| ✔ | plano xfg | receta «xfg_rubble_and_glass» |
| ✔ | evento «dust_wave» | receta dust_wave en k2 (t = 8.6 s) |
| ✔ | evento «facade_collapse» | receta facade_collapse en k1 (t = 2.5 s) |
| ✔ | cámara «orbit» | rig move (arc_deg 35.0) × ritmo slow |

## Distinción por eje (métrica C10 de `src/metrics/distinction.py`, regrupada)

Estructural = grupos de landmark, capas y recetas de plano (+ composición y saliencia si hay fotograma); estético = looks y atmósferas (+ color); narrativo = tipos y tiempos de evento (un fotograma no ve el tiempo). 0 = idénticas, 1 = nada en común.

### structural (solo configuración)

| | p1 | p2 | p3 | p4 | p5 | p6 |
|---|---|---|---|---|---|---|
| **p1** | · | 0.67 | 0.67 | 0.67 | 0.60 | 0.60 |
| **p2** | 0.67 | · | 0.67 | 0.67 | 0.67 | 0.67 |
| **p3** | 0.67 | 0.67 | · | 0.67 | 0.67 | 0.67 |
| **p4** | 0.67 | 0.67 | 0.67 | · | 0.67 | 0.67 |
| **p5** | 0.60 | 0.67 | 0.67 | 0.67 | · | 0.33 |
| **p6** | 0.60 | 0.67 | 0.67 | 0.67 | 0.33 | · |

### aesthetic (solo configuración)

| | p1 | p2 | p3 | p4 | p5 | p6 |
|---|---|---|---|---|---|---|
| **p1** | · | 0.83 | 0.50 | 1.00 | 0.83 | 0.83 |
| **p2** | 0.83 | · | 1.00 | 0.93 | 0.50 | 0.93 |
| **p3** | 0.50 | 1.00 | · | 0.83 | 1.00 | 0.93 |
| **p4** | 1.00 | 0.93 | 0.83 | · | 0.93 | 0.93 |
| **p5** | 0.83 | 0.50 | 1.00 | 0.93 | · | 0.93 |
| **p6** | 0.83 | 0.93 | 0.93 | 0.93 | 0.93 | · |

### narrative (solo configuración)

| | p1 | p2 | p3 | p4 | p5 | p6 |
|---|---|---|---|---|---|---|
| **p1** | · | 1.00 | 1.00 | 0.33 | 0.25 | 0.62 |
| **p2** | 1.00 | · | 1.00 | 1.00 | 1.00 | 0.75 |
| **p3** | 1.00 | 1.00 | · | 1.00 | 1.00 | 1.00 |
| **p4** | 0.33 | 1.00 | 1.00 | · | 0.25 | 0.62 |
| **p5** | 0.25 | 1.00 | 1.00 | 0.25 | · | 0.58 |
| **p6** | 0.62 | 0.75 | 1.00 | 0.62 | 0.58 | · |

### Con los fotogramas renderizados

**structural**

| | p1 | p2 | p3 | p4 | p5 | p6 |
|---|---|---|---|---|---|---|
| **p1** | · | 0.48 | 0.54 | 0.55 | 0.44 | 0.63 |
| **p2** | 0.48 | · | 0.53 | 0.56 | 0.50 | 0.68 |
| **p3** | 0.54 | 0.53 | · | 0.60 | 0.48 | 0.69 |
| **p4** | 0.55 | 0.56 | 0.60 | · | 0.59 | 0.71 |
| **p5** | 0.44 | 0.50 | 0.48 | 0.59 | · | 0.46 |
| **p6** | 0.63 | 0.68 | 0.69 | 0.71 | 0.46 | · |

**aesthetic**

| | p1 | p2 | p3 | p4 | p5 | p6 |
|---|---|---|---|---|---|---|
| **p1** | · | 0.59 | 0.43 | 0.93 | 0.52 | 0.62 |
| **p2** | 0.59 | · | 0.62 | 0.86 | 0.34 | 0.59 |
| **p3** | 0.43 | 0.62 | · | 0.82 | 0.64 | 0.56 |
| **p4** | 0.93 | 0.86 | 0.82 | · | 0.88 | 0.87 |
| **p5** | 0.52 | 0.34 | 0.64 | 0.88 | · | 0.61 |
| **p6** | 0.62 | 0.59 | 0.56 | 0.87 | 0.61 | · |

**overall**

| | p1 | p2 | p3 | p4 | p5 | p6 |
|---|---|---|---|---|---|---|
| **p1** | · | 0.51 | 0.52 | 0.69 | 0.38 | 0.57 |
| **p2** | 0.51 | · | 0.51 | 0.72 | 0.44 | 0.55 |
| **p3** | 0.52 | 0.51 | · | 0.73 | 0.50 | 0.56 |
| **p4** | 0.69 | 0.72 | 0.73 | · | 0.68 | 0.77 |
| **p5** | 0.38 | 0.44 | 0.50 | 0.68 | · | 0.45 |
| **p6** | 0.57 | 0.55 | 0.56 | 0.77 | 0.45 | · |

### Seis conceptos frente a cinco semillas

| eje | media entre los 6 conceptos | media de p1 con semillas 2–5 frente a la semilla 1 |
|---|---|---|
| structural | 0.636 | 0.0 |
| aesthetic | 0.86 | 0.0 |
| narrative | 0.761 | 0.0 |

Con la configuración sola, otra semilla no mueve ningún eje (el descriptor no ve posiciones ni guiñadas). Con el fotograma renderizado, sí algo:

| eje | media entre los 6 conceptos (con fotograma) | p1 con semillas 2 y 3 frente a la semilla 1 (con fotograma) |
|---|---|---|
| structural | 0.563 | 0.042 |
| aesthetic | 0.66 | 0.014 |
| overall | 0.572 | 0.029 |

El eje narrativo es aquí una aproximación gruesa: tipos de evento del motor y sus tiempos (las recetas de `src/events_lib` se reducen a `flash` y `explosion` hasta A14), de modo que dos recetas distintas del mismo tipo parecen iguales. Un fotograma tampoco ve el tiempo.
