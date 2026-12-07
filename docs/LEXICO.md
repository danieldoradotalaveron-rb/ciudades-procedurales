# Léxico artístico

Generado desde `presets/grammar/lexicon.json` con `python -m src.grammar lexicon-doc` (no se edita a mano; el test `tests/grammar/test_lexicon.py` falla si se desincroniza). Cada término traduce una palabra del usuario a efectos en varias dimensiones a la vez. Se amplía, nunca se reescribe.

**66 términos.** Palabras en español primero; entre paréntesis, las inglesas.

## Cómo se lee un término

- **Intención (suave):** rellena lo que el usuario dejó abierto (`style.look`, `style.atmosphere`, `motion.pace`, `world.damage`, `axes.*`, `composition.*`). Una lista es un orden de preferencia. Un candado o un valor explícito del usuario siempre gana.
- **Escena (numérico):** operaciones `×factor`, `+suma` o `=valor` sobre claves de `scene.json` (`grading.*`, `atmosphere.*`, `smoke.density`, `fires.global_intensity`, `weather.rain_strength`, `camera.drama.*`, `pixel_art.palette_size`) y `planes.density` (multiplica la densidad de todos los planos). Varios términos se combinan multiplicando y sumando, con tope.
- **Eventos y objetos:** recetas que se favorecen o se evitan, y objetos que se añaden.
- **Choca con:** términos que se anulan; la validación avisa si el usuario pide ambos.

## Ánimo

### melancólico (`melancholic`)
Tristeza quieta: colores apagados, aire frío, ritmo lento, poca gente y gestos pequeños.
- Sinónimos: melancólica, melancolía; (melancholic, melancholy)
- Ejes: aesthetic, narrative
- Intención: `style.look` ← `grey-dawn` > `mist` > `overcast` > `blue-night`; `style.atmosphere` ← `cold_fog` > `dust_dawn` > `falling_ash`; `motion.pace` ← `"slow"`; `axes.narrative` ← `"aftermath"`
- Escena: `grading.saturation` ×0.8; `grading.exposure` ×0.96; `grading.vignette` ×1.15; `camera.drama.dolly_m` ×0.6; `camera.drama.lateral_m` ×0.7; `camera.drama.shake.pos_m` ×0.5; `planes.density` ×0.8
- Eventos: prefer `distant_siren`, `birds_takeoff`; avoid `car_fire_burst`, `aftershock`
- Objetos: `individual`/`lone_waiters`
- Choca con: `frantic`

### opresivo (`oppressive`)
Peso sobre el encuadre: cielo bajo, contraste duro, viñeta fuerte, humo denso.
- Sinónimos: opresiva, agobiante; (oppressive, suffocating)
- Ejes: aesthetic
- Intención: `style.look` ← `storm` > `collapse-noir-pixel` > `ashen-noon`; `style.atmosphere` ← `oil_pall` > `reddish_haze` > `falling_ash`; `motion.pace` ← `"slow"`; `composition.horizon` ← `"high"`; `composition.framing` ← `["low_angle"]`
- Escena: `grading.contrast` ×1.18; `grading.vignette` ×1.5; `grading.exposure` ×0.9; `atmosphere.haze_density` ×1.6; `smoke.density` ×1.4; `camera.drama.crane_m` ×0.5
- Choca con: `hopeful`, `serene`

### reverente (`reverent`)
Respeto ante algo mayor que las personas: luz cenital, quietud y la gente mirando al héroe.
- Sinónimos: reverencial, sagrado, sagrada; (reverent, sacred)
- Ejes: aesthetic, narrative
- Intención: `style.look` ← `golden-hour` > `amber-dusk` > `dawn`; `style.atmosphere` ← `light_shafts_smoke` > `dust_dawn`; `motion.pace` ← `"slow"`; `composition.framing` ← `["centered", "low_angle"]`; `axes.narrative` ← `"vigil"`
- Escena: `grading.exposure` ×1.02; `grading.warm_bias` +0.05; `camera.drama.dolly_m` ×0.8; `camera.drama.shake.pos_m` ×0.3; `atmosphere.ash_density` ×0.6
- Eventos: prefer `distant_siren`; avoid `car_fire_burst`, `cable_spark`, `aftershock`
- Objetos: `mourning_group`/`candle_vigil`
- Choca con: `frantic`

### íntimo (`intimate`)
Escala humana: cámara baja y cercana, pocos elementos y un foco claro.
- Sinónimos: íntima, recogido; (intimate, close)
- Ejes: structural, aesthetic
- Intención: `composition.framing` ← `["low_angle", "deep"]`; `motion.pace` ← `"slow"`; `composition.focus` ← `"people"`
- Escena: `camera.drama.dolly_m` ×0.5; `camera.drama.lateral_m` ×0.5; `planes.density` ×0.7; `grading.vignette` ×1.2
- Objetos: `small_group`/`huddles`
- Choca con: `elevated`, `monumental`

### desolado (`desolate`)
Nadie queda: espacio abierto, escombro, polvo y cielo grande.
- Sinónimos: desolada, desolación, yermo; (desolate, barren)
- Ejes: structural, narrative
- Intención: `style.look` ← `ashen-noon` > `overcast` > `noir-day`; `style.atmosphere` ← `dust_dawn` > `dirty_snow` > `falling_ash`; `motion.pace` ← `"slow"`; `axes.narrative` ← `"aftermath"`; `world.damage` ← `0.7`; `axes.structural` ← `"ruin_field"`
- Escena: `planes.density` ×0.6; `grading.saturation` ×0.7; `atmosphere.ash_density` ×1.3
- Eventos: prefer `dust_wave`, `birds_takeoff`
- Objetos: `rubble_heap`/`collapsed_masonry_mound`, `dead_tree`/`charred_trunk`
- Choca con: `crowded`

### tenso (`tense`)
Algo va a pasar: ritmo contenido que acelera, contraste alto, luz cortada.
- Sinónimos: tensa, tensión, amenazante; (tense, threatening)
- Ejes: narrative
- Intención: `motion.pace` ← `"tense"`; `axes.narrative` ← `"tension"`; `style.look` ← `storm` > `collapse-noir-pixel` > `blue-night`
- Escena: `grading.contrast` ×1.12; `camera.drama.shake.pos_m` ×1.8; `camera.drama.dolly_m` ×1.2; `grading.vignette` ×1.2
- Eventos: prefer `partial_blackout`, `drone_sweep`, `distant_siren`; avoid `birds_takeoff`
- Objetos: `patrol`/`checkpoint`
- Choca con: `serene`, `slow`, `still`

### sereno (`serene`)
Calma sin amenaza: luz suave, movimiento mínimo, aire limpio.
- Sinónimos: serena, apacible, en calma; (serene, peaceful, calm)
- Ejes: narrative
- Intención: `motion.pace` ← `"slow"`; `axes.narrative` ← `"calm"`; `style.look` ← `dawn` > `golden-hour` > `mist`; `style.atmosphere` ← `light_shafts_smoke` > `salt_mist` > `cold_fog`
- Escena: `grading.contrast` ×0.94; `camera.drama.shake.pos_m` ×0.2; `smoke.density` ×0.6; `fires.global_intensity` ×0.5
- Eventos: prefer `birds_takeoff`; avoid `facade_collapse`, `car_fire_burst`, `aftershock`
- Choca con: `catastrophic`, `frantic`, `harsh`, `oppressive`, `tense`

### inquietante (`eerie`)
Incomodidad sin causa visible: luz que no cuadra, silencio, cosas fuera de sitio.
- Sinónimos: siniestro, siniestra, extraño; (eerie, uncanny, sinister)
- Ejes: aesthetic
- Intención: `style.look` ← `bruised-violet` > `blue-night` > `mist`; `style.atmosphere` ← `cold_fog` > `oil_pall`; `motion.pace` ← `"slow"`
- Escena: `grading.saturation` ×0.85; `grading.warm_bias` +-0.05; `atmosphere.haze_density` ×1.3; `grading.shadow_lift` ×1.3
- Eventos: prefer `distant_siren`, `partial_blackout`, `green_flare`

### nostálgico (`nostalgic`)
Mirar atrás: luz dorada gastada, grano suave, color descolorido.
- Sinónimos: nostálgica, añoranza; (nostalgic, wistful)
- Ejes: aesthetic
- Intención: `style.look` ← `golden-hour` > `amber-dusk` > `dawn`; `style.atmosphere` ← `dust_dawn` > `light_shafts_smoke`
- Escena: `grading.warm_bias` +0.06; `grading.saturation` ×0.82; `grading.halation_amount` ×1.5; `grading.bloom_amount` ×1.2

### solemne (`solemn`)
Gravedad ceremonial: simetría, quietud, poco color.
- Sinónimos: grave, austero; (solemn, austere)
- Ejes: aesthetic
- Intención: `composition.framing` ← `["centered"]`; `motion.pace` ← `"slow"`; `style.look` ← `noir-day` > `overcast` > `blue-night`
- Escena: `grading.saturation` ×0.75; `camera.drama.lateral_m` ×0.4; `camera.drama.shake.pos_m` ×0.3
- Eventos: avoid `cable_spark`, `car_fire_burst`
- Objetos: `lantern_bearers`/`slow_procession`

### solitario (`lonely`)
Una persona frente a lo enorme: gente mínima y espacio vacío alrededor.
- Sinónimos: solitaria, soledad, aislado; (lonely, isolated, solitary, lone)
- Ejes: structural, narrative
- Intención: `composition.framing` ← `["wide"]`; `motion.pace` ← `"slow"`; `composition.focus` ← `"person"`
- Escena: `planes.density` ×0.55; `camera.drama.dolly_m` ×0.6
- Objetos: `individual`/`night_walkers`
- Choca con: `crowded`

### sombrío (`bleak`)
Sin esperanza visible: cielo apagado, tonos terrosos y negros.
- Sinónimos: sombría, lúgubre, tétrico; (bleak, gloomy, grim)
- Ejes: aesthetic
- Intención: `style.look` ← `collapse-noir-pixel` > `ashen-noon` > `storm`; `style.atmosphere` ← `oil_pall` > `falling_ash` > `dirty_snow`
- Escena: `grading.exposure` ×0.9; `grading.saturation` ×0.7; `grading.contrast` ×1.1; `atmosphere.haze_density` ×1.3
- Choca con: `hopeful`

### cansado (`weary`)
Cuerpos que no pueden más: gente sentada o arrastrando el paso, ritmo lento.
- Sinónimos: cansada, agotado, fatigado; (weary, exhausted)
- Ejes: narrative
- Intención: `motion.pace` ← `"slow"`; `axes.narrative` ← `"aftermath"`
- Escena: `camera.drama.dolly_m` ×0.7
- Eventos: avoid `facade_collapse`
- Objetos: `seated`/`waiting_rows`, `exodus`/`night_trek`
- Choca con: `frantic`

### esperanzador (`hopeful`)
Una apertura: luz que entra, color algo más vivo, gente que reconstruye.
- Sinónimos: esperanza, luminoso, luminosa; (hopeful, luminous)
- Ejes: narrative, aesthetic
- Intención: `style.look` ← `dawn` > `golden-hour`; `style.atmosphere` ← `light_shafts_smoke` > `dust_dawn`; `axes.narrative` ← `"transformation"`
- Escena: `grading.saturation` ×1.1; `grading.exposure` ×1.05; `smoke.density` ×0.6
- Eventos: prefer `birds_takeoff`; avoid `facade_collapse`
- Objetos: `rubble_clearing`/`bucket_chain`
- Choca con: `bleak`, `oppressive`

## Luz

### frío (`cold`)
Luz azulada y sombras frías.
- Sinónimos: fría, gélido; (cold, icy)
- Ejes: aesthetic
- Intención: `style.look` ← `blue-night` > `grey-dawn` > `mist`; `style.atmosphere` ← `cold_fog` > `dirty_snow` > `salt_mist`; `style.light` ← `["cold"]`
- Escena: `grading.warm_bias` +-0.08; `grading.saturation` ×0.88
- Choca con: `golden`, `reddish`, `warm`

### cálido (`warm`)
Luz ámbar y sombras tostadas.
- Sinónimos: cálida, ámbar, ambar; (warm, amber)
- Ejes: aesthetic
- Intención: `style.look` ← `amber-dusk` > `golden-hour`; `style.atmosphere` ← `reddish_haze` > `dust_dawn`; `style.light` ← `["warm"]`
- Escena: `grading.warm_bias` +0.08; `grading.halation_amount` ×1.3
- Choca con: `cold`, `monochrome`, `snowy`

### rojizo (`reddish`)
Cielo y aire teñidos de rojo; fiebre, alarma o brasas.
- Sinónimos: rojiza, rojo, carmesí; (reddish, crimson, red)
- Ejes: aesthetic
- Intención: `style.look` ← `amber-dusk` > `collapse-noir-pixel` > `ashen-noon`; `style.atmosphere` ← `reddish_haze` > `oil_pall`; `style.light` ← `["reddish"]`
- Escena: `grading.warm_bias` +0.12; `atmosphere.ember_density` ×1.5; `fires.global_intensity` ×1.2
- Choca con: `cold`, `monochrome`, `snowy`

### dorado (`golden`)
Sol bajo y largo: sombras alargadas, polvo en el aire.
- Sinónimos: dorada, hora dorada; (golden, golden hour)
- Ejes: aesthetic
- Intención: `style.look` ← `golden-hour` > `amber-dusk`; `style.atmosphere` ← `dust_dawn` > `light_shafts_smoke`; `style.light` ← `["golden"]`
- Escena: `grading.warm_bias` +0.1; `grading.exposure` ×1.05; `grading.bloom_amount` ×1.3
- Choca con: `cold`, `monochrome`, `nocturnal`

### tenue (`dim`)
Poca luz y contraste de puntos: los focos mandan.
- Sinónimos: penumbra, oscuro, oscura; (dim, dark, low-key)
- Ejes: aesthetic
- Intención: `style.look` ← `collapse-noir-pixel` > `blue-night`; `style.atmosphere` ← `clean_night_embers` > `cold_fog`
- Escena: `grading.exposure` ×0.85; `grading.shadow_lift` ×0.8; `grading.vignette` ×1.25

### áspero (`harsh`)
Luz dura sin suavizar: sombras cortadas, alto contraste.
- Sinónimos: áspera, cruda, duro; (harsh, raw, stark)
- Ejes: aesthetic
- Intención: `style.look` ← `noir-day` > `ashen-noon` > `storm`
- Escena: `grading.contrast` ×1.2; `grading.s_curve` ×1.2; `grading.bloom_amount` ×0.7; `grading.saturation` ×0.85
- Choca con: `foggy`, `serene`

### nocturno (`nocturnal`)
Noche cerrada con luces puntuales.
- Sinónimos: nocturna, noche, de noche; (nocturnal, night, at night)
- Ejes: aesthetic
- Intención: `style.look` ← `collapse-noir-pixel` > `blue-night` > `bruised-violet`; `style.atmosphere` ← `clean_night_embers` > `cold_fog`
- Escena: `grading.exposure` ×0.88; `fires.global_intensity` ×1.1
- Choca con: `golden`

### amanecer (`dawn`)
Luz baja y fría que sube: horizonte claro.
- Sinónimos: alba, madrugada; (dawn, daybreak)
- Ejes: aesthetic
- Intención: `style.look` ← `grey-dawn` > `dawn`; `style.atmosphere` ← `dust_dawn` > `cold_fog` > `light_shafts_smoke`
- Escena: `grading.exposure` ×1.0; `grading.saturation` ×0.8

### atardecer (`dusk`)
Última luz cálida contra el cielo que se apaga.
- Sinónimos: crepúsculo, ocaso; (dusk, sunset, twilight)
- Ejes: aesthetic
- Intención: `style.look` ← `amber-dusk` > `bruised-violet` > `golden-hour`; `style.atmosphere` ← `dust_dawn` > `reddish_haze`
- Escena: `grading.warm_bias` +0.07

### a contraluz (`backlit`)
El héroe como silueta contra un cielo claro.
- Sinónimos: contraluz, silueta; (backlit, silhouetted)
- Ejes: aesthetic
- Intención: `composition.framing` ← `["centered"]`; `style.look` ← `amber-dusk` > `grey-dawn` > `dawn`
- Escena: `grading.bloom_amount` ×1.5; `grading.halation_amount` ×1.5; `grading.contrast` ×1.1

### violeta (`violet`)
Cielo y sombras violáceos.
- Sinónimos: morado, morada, púrpura; (violet, purple)
- Ejes: aesthetic
- Intención: `style.look` ← `bruised-violet` > `blue-night` > `mist`; `style.light` ← `["violet"]`
- Escena: `grading.saturation` ×0.92; `grading.warm_bias` +-0.03

## Ritmo

### lento (`slow`)
Movimiento de cámara y eventos espaciados.
- Sinónimos: lenta, despacio, pausado; (slow, unhurried)
- Ejes: narrative
- Intención: `motion.pace` ← `"slow"`
- Escena: `camera.drama.dolly_m` ×0.6; `camera.drama.lateral_m` ×0.6; `camera.drama.shake.pos_m` ×0.5
- Choca con: `frantic`, `tense`

### quieto (`still`)
Casi nada se mueve; solo lo vivo del aire.
- Sinónimos: quieta, inmóvil, estático; (still, static, motionless)
- Ejes: narrative
- Intención: `motion.pace` ← `"still"`
- Escena: `camera.drama.dolly_m` ×0.0; `camera.drama.crane_m` ×0.0; `camera.drama.lateral_m` ×0.0; `camera.drama.shake.pos_m` ×0.2
- Choca con: `frantic`, `restless`, `tense`

### frenético (`frantic`)
Cámara nerviosa y eventos seguidos.
- Sinónimos: frenética, caótico, caótica, caos; (frantic, chaotic, frenzied, chaos)
- Ejes: narrative
- Intención: `motion.pace` ← `"frantic"`; `axes.narrative` ← `"catastrophe"`
- Escena: `camera.drama.shake.pos_m` ×2.5; `camera.drama.dolly_m` ×1.6; `grading.contrast` ×1.1
- Eventos: prefer `car_fire_burst`, `aftershock`, `facade_collapse`
- Choca con: `melancholic`, `reverent`, `serene`, `slow`, `still`, `vigil`, `weary`

### a la deriva (`drifting`)
Deslizamiento suave y continuo, sin golpes.
- Sinónimos: flotante, etéreo, etérea; (drifting, floating, ethereal)
- Ejes: narrative
- Intención: `motion.pace` ← `"slow"`; `motion.camera_moves` ← `["orbit"]`
- Escena: `camera.drama.lateral_m` ×1.3; `camera.drama.dolly_m` ×0.4; `camera.drama.shake.pos_m` ×0.2

### inquieto (`restless`)
Cámara que no se asienta y gente que no para.
- Sinónimos: inquieta, nervioso; (restless, uneasy)
- Ejes: narrative
- Intención: `motion.pace` ← `"tense"`
- Escena: `camera.drama.shake.pos_m` ×1.5
- Eventos: prefer `drone_sweep`, `partial_blackout`
- Choca con: `still`

## Escala y espacio

### monumental (`monumental`)
El héroe domina: encuadre amplio y bajo, escala enorme frente a la gente.
- Sinónimos: colosal, imponente; (monumental, imposing)
- Ejes: structural, aesthetic
- Intención: `composition.framing` ← `["wide", "low_angle"]`; `composition.focus` ← `"landmark"`; `composition.horizon` ← `"mid"`
- Escena: `camera.drama.crane_m` ×1.3; `camera.drama.dolly_m` ×0.8; `grading.contrast` ×1.08; `atmosphere.haze_density` ×1.1
- Choca con: `claustrophobic`, `intimate`

### inmenso (`vast`)
Horizonte grande y poco en cuadro.
- Sinónimos: inmensa, vasto, vasta, abierto; (vast, expansive, open)
- Ejes: structural
- Intención: `composition.framing` ← `["wide"]`; `composition.horizon` ← `"low"`
- Escena: `planes.density` ×0.7; `camera.drama.crane_m` ×1.2
- Choca con: `claustrophobic`

### claustrofóbico (`claustrophobic`)
Muros cerca, cielo tapado, poco aire.
- Sinónimos: claustrofóbica, angosto, encerrado; (claustrophobic, confined, cramped)
- Ejes: structural
- Intención: `composition.framing` ← `["deep", "low_angle"]`; `composition.horizon` ← `"high"`
- Escena: `planes.density` ×1.3; `atmosphere.haze_density` ×1.3; `grading.vignette` ×1.4
- Choca con: `monumental`, `vast`

### vacío (`empty`)
Sin gente: la ciudad sola.
- Sinónimos: vacía, despoblado, nadie, sin gente, casi sin gente, sin nadie; (empty, deserted, abandoned streets, no people, without people, nobody)
- Ejes: structural
- Intención: `world.damage` ← `0.5`
- Escena: `planes.density` ×0.6; `fires.global_intensity` ×0.6
- Choca con: `crowded`

### multitudinario (`crowded`)
Mucha gente: la masa como material.
- Sinónimos: multitud, masa, abarrotado, llena de gente, lleno de gente; (crowded, massed, teeming)
- Ejes: structural
- Intención: `composition.focus` ← `"crowd"`
- Escena: `planes.density` ×1.3
- Objetos: `dense_mass`/`packed_square`, `exodus`/`road_flight`
- Choca con: `abandoned`, `desolate`, `empty`, `lonely`

### elevado (`elevated`)
Cámara alta que lee la ciudad como plano.
- Sinónimos: desde arriba, cenital, a vista de pájaro; (elevated, aerial, from above)
- Ejes: structural
- Intención: `composition.framing` ← `["wide"]`; `motion.camera_moves` ← `["rise"]`
- Escena: `camera.drama.crane_m` ×1.5
- Choca con: `intimate`

### a ras de suelo (`low_angle`)
Cámara baja: el mundo se alza sobre quien mira.
- Sinónimos: contrapicado, desde abajo; (low angle, ground level, from below)
- Ejes: structural
- Intención: `composition.framing` ← `["low_angle"]`; `composition.horizon` ← `"high"`
- Escena: `camera.drama.crane_m` ×0.4

## Materia

### oxidado (`rusted`)
Metal comido: ocres, rojos sucios y verdín.
- Sinónimos: oxidada, herrumbroso, corroído; (rusted, corroded)
- Ejes: aesthetic, structural
- Intención: `style.look` ← `amber-dusk` > `ashen-noon`; `world.damage` ← `0.5`
- Escena: `grading.warm_bias` +0.04; `grading.saturation` ×0.9
- Objetos: `wrecked_vehicle`/`van_burnt_out`

## Estado

### abandonado (`abandoned`)
Hace tiempo que nadie cuida esto.
- Sinónimos: abandonada, deshabitado; (abandoned, derelict)
- Ejes: narrative, structural
- Intención: `world.damage` ← `0.5`; `axes.narrative` ← `"aftermath"`; `motion.pace` ← `"slow"`
- Escena: `planes.density` ×0.8; `fires.global_intensity` ×0.5
- Eventos: prefer `dust_wave`, `birds_takeoff`; avoid `car_fire_burst`
- Objetos: `dead_tree`/`bare_broken_tree`, `stain_puddle`/`ash_drift`
- Choca con: `crowded`

### en ruinas (`ruined`)
Estructuras rotas y escombro a todas las escalas.
- Sinónimos: arruinado, arruinada, derruido, derruida, ruinas, roto, rota, derrumbado, derrumbada, derrumbados, derrumbadas, destruido, destruida, destruidos, destruidas, colapsado, colapsada, colapsados, devastado, devastada; (ruined, in ruins, crumbling, ruins, destroyed, devastated, collapsed)
- Ejes: structural, narrative
- Intención: `world.damage` ← `0.8`; `axes.narrative` ← `"aftermath"`; `axes.structural` ← `"ruin_field"`
- Escena: `planes.density` ×1.2
- Eventos: prefer `dust_wave`, `facade_collapse`
- Objetos: `rubble_heap`/`collapsed_masonry_mound`, `facade_fragment`/`scattered_pieces`

### quemado (`burnt`)
Fuego reciente o pasado: negros, brasas, humo.
- Sinónimos: quemada, calcinado, incendiado, ardiendo, en llamas, llamas; (burnt, charred, burning, in flames, on fire)
- Ejes: narrative, aesthetic
- Intención: `style.atmosphere` ← `reddish_haze` > `falling_ash` > `oil_pall`; `world.damage` ← `0.7`
- Escena: `fires.global_intensity` ×1.4; `atmosphere.ember_density` ×1.6; `atmosphere.ash_density` ×1.4; `smoke.density` ×1.3
- Eventos: prefer `smoke_column_born`, `car_fire_burst`
- Objetos: `wrecked_vehicle`/`bus_burnt_out`, `dead_tree`/`charred_trunk`
- Choca con: `flooded`

### sumergido (`flooded`)
El agua ha subido sobre lo construido.
- Sinónimos: sumergida, inundado, inundada, anegado; (submerged, flooded, drowned)
- Ejes: structural, aesthetic
- Intención: `world.water` ← `"partial"`; `style.atmosphere` ← `salt_mist` > `cold_fog`; `axes.structural` ← `"waterfront"`
- Escena: `atmosphere.haze_density` ×1.2; `smoke.density` ×0.8
- Eventos: prefer `birds_takeoff`
- Objetos: `stain_puddle`/`rain_puddle`
- Choca con: `burnt`

### polvoriento (`dusty`)
Aire cargado de polvo ocre.
- Sinónimos: polvo, empolvado; (dusty, dust-choked)
- Ejes: aesthetic
- Intención: `style.atmosphere` ← `dust_dawn` > `light_shafts_smoke`; `style.look` ← `ashen-noon` > `grey-dawn`
- Escena: `atmosphere.haze_density` ×1.5; `grading.warm_bias` +0.04
- Eventos: prefer `dust_wave`

### mojado (`wet`)
Superficies brillantes y charcos.
- Sinónimos: mojada, húmedo, empapado; (wet, damp, soaked)
- Ejes: aesthetic
- Intención: `style.atmosphere` ← `rain_over_smoke` > `cold_fog` > `salt_mist`
- Escena: `weather.rain_strength` ×1.0; `grading.contrast` ×1.05
- Objetos: `stain_puddle`/`rain_puddle`

### industrial (`industrial`)
Tuberías, depósitos, chimeneas y grúas.
- Sinónimos: fabril, fábrica; (industrial, factory)
- Ejes: structural
- Intención: `axes.structural` ← `"industrial_complex"`; `style.look` ← `ashen-noon` > `storm` > `collapse-noir-pixel`; `style.atmosphere` ← `oil_pall` > `reddish_haze`
- Escena: `smoke.density` ×1.3; `grading.saturation` ×0.8
- Objetos: `industrial_plant`

## Tiempo atmosférico

### brumoso (`foggy`)
Niebla baja que borra los planos lejanos.
- Sinónimos: brumosa, niebla, neblina; (foggy, misty, fog)
- Ejes: aesthetic
- Intención: `style.atmosphere` ← `cold_fog` > `salt_mist`; `style.look` ← `mist` > `grey-dawn`
- Escena: `atmosphere.haze_density` ×2.2; `smoke.density` ×0.8; `grading.contrast` ×0.92
- Choca con: `harsh`

### lluvioso (`rainy`)
Lluvia fina y superficies mojadas.
- Sinónimos: lluvia, lloviendo, bajo la lluvia; (rainy, rain, under rain)
- Ejes: aesthetic
- Intención: `style.atmosphere` ← `rain_over_smoke`; `style.look` ← `storm` > `blue-night`
- Escena: `weather.rain_strength` =0.7; `grading.contrast` ×1.05
- Objetos: `weather`

### cenizo (`ashen`)
Ceniza cayendo despacio sobre todo.
- Sinónimos: cenizas, ceniza, ceniciento; (ashen, ashfall)
- Ejes: aesthetic
- Intención: `style.atmosphere` ← `falling_ash` > `dirty_snow`; `style.look` ← `ashen-noon` > `grey-dawn`
- Escena: `atmosphere.ash_density` ×2.0; `grading.saturation` ×0.8

### nevado (`snowy`)
Nieve sucia sobre los escombros.
- Sinónimos: nevada, nieve, nieve sucia; (snowy, snow, dirty snow)
- Ejes: aesthetic
- Intención: `style.atmosphere` ← `dirty_snow`; `style.look` ← `mist` > `overcast` > `blue-night`
- Escena: `grading.warm_bias` +-0.05; `atmosphere.ash_density` ×1.2
- Choca con: `reddish`, `warm`

### humeante (`smoky`)
Columnas y cortinas de humo.
- Sinónimos: humo, ahumado; (smoky, smoking)
- Ejes: aesthetic
- Intención: `style.atmosphere` ← `oil_pall` > `reddish_haze` > `light_shafts_smoke`
- Escena: `smoke.density` ×1.7; `atmosphere.haze_density` ×1.2
- Eventos: prefer `smoke_column_born`

## Estilo

### brutalista (`brutalist`)
Masas de hormigón desnudo, geométricas, sin adorno.
- Sinónimos: hormigón, hormigon; (brutalist, concrete)
- Ejes: structural, aesthetic
- Intención: `style.look` ← `noir-day` > `overcast` > `ashen-noon`; `world.landmark.traits` ← `["brutalist"]`
- Escena: `grading.saturation` ×0.7; `grading.contrast` ×1.1
- Objetos: `brutalist_block`

### gótico (`gothic`)
Agujas, arbotantes y verticalidad.
- Sinónimos: gótica, catedralicio; (gothic, cathedral-like)
- Ejes: structural, aesthetic
- Intención: `world.landmark.traits` ← `["gothic"]`; `world.landmark.family` ← `"spire_cluster"`; `style.look` ← `blue-night` > `grey-dawn` > `amber-dusk`
- Escena: `grading.contrast` ×1.05

### monocromo (`monochrome`)
Sin color, solo valor.
- Sinónimos: monocromático, blanco y negro, sin color, sin colores; (monochrome, black and white)
- Ejes: aesthetic
- Intención: `style.render` ← `"mono"`; `style.look` ← `noir-day` > `mist`
- Escena: `grading.saturation` =0.0
- Choca con: `golden`, `reddish`, `warm`

### noir (`noir`)
Contraste teatral, sombras profundas, luz motivada.
- Sinónimos: de cine negro, cine negro; (noir, film noir)
- Ejes: aesthetic
- Intención: `style.look` ← `collapse-noir-pixel` > `noir-day`; `style.render` ← `"pixel"`
- Escena: `grading.contrast` ×1.15; `grading.vignette` ×1.3; `grading.saturation` ×0.75

### óleo (`painterly`)
Tonos apagados y pastosos, bordes blandos.
- Sinónimos: pictórico, pictórica, acuarela; (painterly, oil-painted)
- Ejes: aesthetic
- Intención: `style.render` ← `"plain"`; `style.look` ← `overcast` > `mist` > `amber-dusk`
- Escena: `grading.saturation` ×0.72; `grading.bloom_amount` ×1.4; `pixel_art.palette_size` ×1.3

### granulado (`gritty`)
Grano y suciedad visibles.
- Sinónimos: sucio, áspero y sucio, crudo; (gritty, grainy, dirty)
- Ejes: aesthetic
- Intención: `style.look` ← `collapse-noir-pixel` > `ashen-noon`
- Escena: `grading.contrast` ×1.08; `grading.s_curve` ×1.1; `pixel_art.palette_size` ×0.85

### pixel art (`pixelated`)
Paleta cerrada y píxel visible.
- Sinónimos: pixelado, retro; (pixel art, pixelated, retro)
- Ejes: aesthetic
- Intención: `style.render` ← `"pixel"`
- Escena: `pixel_art.palette_size` ×0.9

## Narrativa

### catastrófico (`catastrophic`)
El desastre ocurre ahora.
- Sinónimos: catástrofe, derrumbe, colapso; (catastrophic, collapse, disaster)
- Ejes: narrative
- Intención: `axes.narrative` ← `"catastrophe"`; `motion.pace` ← `"tense"`; `world.damage` ← `0.8`
- Escena: `camera.drama.shake.pos_m` ×1.6; `fires.global_intensity` ×1.4
- Eventos: prefer `facade_collapse`, `dust_wave`, `car_fire_burst`, `aftershock`; avoid `birds_takeoff`
- Choca con: `serene`

### después (`aftermath`)
Lo que queda cuando el ruido ha pasado.
- Sinónimos: secuelas, tras el desastre, consecuencias; (aftermath, after the collapse)
- Ejes: narrative
- Intención: `axes.narrative` ← `"aftermath"`; `motion.pace` ← `"slow"`; `world.damage` ← `0.7`
- Escena: `fires.global_intensity` ×0.6; `smoke.density` ×0.8
- Eventos: prefer `dust_wave`, `distant_siren`; avoid `facade_collapse`
- Objetos: `rubble_clearing`/`search_team`

### vigilia (`vigil`)
Gente reunida en silencio con luces pequeñas.
- Sinónimos: velas, duelo, homenaje; (vigil, candles, mourning)
- Ejes: narrative
- Intención: `axes.narrative` ← `"vigil"`; `motion.pace` ← `"slow"`; `style.look` ← `blue-night` > `collapse-noir-pixel`; `composition.focus` ← `"crowd"`
- Escena: `grading.warm_bias` +0.02
- Eventos: prefer `distant_siren`; avoid `car_fire_burst`, `aftershock`
- Objetos: `lantern_bearers`/`dense_candlelight`, `mourning_group`/`candle_vigil`
- Choca con: `frantic`

### transformación (`transformative`)
De un estado a otro dentro del bucle.
- Sinónimos: cambio, renace, renacer; (transformation, rebirth)
- Ejes: narrative
- Intención: `axes.narrative` ← `"transformation"`
- Escena: `camera.drama.crane_m` ×1.1
- Eventos: prefer `smoke_column_born`, `dust_wave`

### vigilado (`surveilled`)
Algo observa las ruinas.
- Sinónimos: vigilancia, inspeccionando, inspección; (surveilled, inspecting, surveillance)
- Ejes: narrative
- Intención: `motion.behaviours` ← `["inspect"]`; `axes.narrative` ← `"tension"`
- Escena: `camera.drama.shake.pos_m` ×0.8
- Eventos: prefer `drone_sweep`
- Objetos: `drones`

## Movimiento

### descenso (`descending`)
La cámara baja hacia el sujeto.
- Sinónimos: desciende, descendiendo, bajando; (descending, descent, sinking in)
- Ejes: narrative
- Intención: `motion.camera_moves` ← `["descend"]`; `motion.pace` ← `"slow"`; `composition.framing` ← `["low_angle"]`
- Escena: `camera.drama.crane_m` ×1.2

### órbita (`orbiting`)
La cámara rodea al sujeto.
- Sinónimos: orbitando, rodea, circular; (orbiting, orbit, circling)
- Ejes: narrative
- Intención: `motion.camera_moves` ← `["orbit"]`; `motion.pace` ← `"slow"`
- Escena: `camera.drama.lateral_m` ×1.5

### asciende (`rising`)
La cámara gana altura.
- Sinónimos: sube, ascendente, ascenso; (rising, ascending, tilt up)
- Ejes: narrative
- Intención: `motion.camera_moves` ← `["rise"]`; `motion.pace` ← `"slow"`
- Escena: `camera.drama.crane_m` ×1.4

### entra (`entering`)
La cámara pasa al interior.
- Sinónimos: entrar, interior, adentro; (enters, enter, interior, inside)
- Ejes: structural, narrative
- Intención: `motion.camera_moves` ← `["enter_interior"]`; `world.landmark.interior` ← `true`; `motion.pace` ← `"slow"`
