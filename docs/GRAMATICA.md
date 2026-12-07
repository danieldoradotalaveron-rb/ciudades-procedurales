# Gramática visual: análisis de lo que existe (G1, primer borrador)

> Las secciones 1 a 7 son el análisis G1 (el estado **antes** de G2–G8; ya no describen lo que falta). La sección 8, al final, es el estado actual: qué existe, cómo se usa y qué queda.

Para quién: los agentes que componen escenas (G, B, STUDIO) y el dueño del proyecto. Es el punto de partida de `AGENTE_GRAMATICA.md`: qué hay en cada una de las seis dimensiones, qué es fijo y qué es parametrizable, y qué falta para seis prompts del tema. Lo marcado **(verificado)** se ha comprobado en el código de `generator` (ab06552); lo marcado **(del doc)** viene de `docs/BIBLIOTECA.md`, `docs/PLANOS.md` o `BLOQUE_FINAL.md` y no lo he vuelto a ejecutar. Las peticiones a otros bloques están en la sección 5 y se copiarán a *Coordinación*.

## 1. Mapa por dimensión

Leyenda: **P** parametrizable desde `scene.json`/presets (dato); **F** fijo en código o de París; **—** no existe.

### 1.1 World (mundo)

| Pieza | Dónde | Estado |
| --- | --- | --- |
| Lugar, origen, geocodificación, extracto OSM | `place`, `src/geography/fetch_osm.py`, `cli new/fetch` | P |
| Relieve | `place.relief` (`analytic`, `dem` con fuentes de `presets/dem_sources.json`); `water_level_m` existe en la especificación del relieve (`src/core/geo.py`) **(verificado)** | P |
| Agua / costa | OSM + `src/geo/coast.py`; sin río/mar solo si el lugar los tiene. No hay «inundar la ciudad hasta cota X» como orden de alto nivel | P a medias |
| Tejido urbano | `city_style` (fachada, tejado, alturas, plantas) + `presets/regions/*.json` (6 regiones con `extends`) | P |
| Landmark | `landmarks[]` con 5 generadores de `src/procgen` (`spire_cluster`, `lattice_tower`, `dome`, `bridge`, `fountain`) y 40 presets, o `osm_extrude`; `eiffel` es un tipo propio | P (5 familias de forma) |
| Daño de la ciudad | `city.py` calcula un `damage` por edificio (beta aleatoria + quemado) pero **no es dato de escena**; A12 (`city_style.damage`) pendiente | F |
| Cámara de lugar (rumbo, distancia, altura, `look_at`) | `camera.from`, `camera.look_at` | P |

Huecos de la dimensión: no hay generadores de arquitectura propiamente dicha (catedral, bloque brutalista, planta industrial); los landmarks son siluetas SDF de una sola malla. `spire_cluster` es lo más cercano a una catedral (gótica) y `dome` a un templo de cúpula.

### 1.2 Props (objetos)

| Pieza | Dónde | Estado |
| --- | --- | --- |
| Detalles | `src/details`: 10 generadores, 41 presets, contrato `generate(params, seed, lod)` → `Mesh`/`Instance` (**del doc**) | P |
| Personas y masas | `src/people`: 12 tipos, 36 presets. Aún sin consumo por el motor (A15 pendiente); las multitudes reales siguen siendo `crowds` | P en biblioteca, F en motor |
| Planos | `planes` + `src/planes_lib`: 18 recetas por franja (xfg, fg, mid, bg, far); A11 parcial | P |
| Instanciador | `src/architecture/instancer.py` (A10): `details.groups` con `depth_m`, `on`, `count`, `scale`… | P |
| Vehículos, armaduras, aviones, drones, prensa, rave | capas `armour`, `dieselpunk`, `drones`, `press`, `rave`… ids 1–99 | P por capa, pero cada capa es una pieza con su propia forma |
| Materiales | `MATERIALS` de la ciudad y 90–97 de detalles: sin metal limpio, sin madera pulida, sin agua como material de objeto | F |

Huecos: el vocabulario de props es de **calle** (escombro, coche, barricada, farola); falta lo **industrial** (depósito, tubería, chimenea, grúa), lo **monumental** (nave, contrafuertes) y la **chatarra de gran escala**.

### 1.3 Events (eventos)

| Pieza | Dónde | Estado |
| --- | --- | --- |
| Tipos de motor | `flash`, `flare`, `blackout_wave`, `landmark_lights_fail`, `explosion` y los de París (`teargas_volley`, `police_charges`, `molotov_throws`) en `src/scene/schema.py` **(verificado)** | F (lista cerrada) |
| Recetas | `src/events_lib` + `presets/events`: 11 recetas; `expand` produce entradas de `timeline` y kicks de cámara. Las partes sin motor quedan en `_pending` | P |
| Anclaje | `t_s` o `{"event": id}`, ligado a las keys | P |
| Registro de tipos nuevos | A14 pendiente | — |

Huecos: «drones inspeccionando», «bandada», «derrumbe parcial que se ve» solo existen como `flash` o `explosion`. Un evento de estructura que cede necesita daño (A12) y A14.

### 1.4 Style (estilo)

| Pieza | Dónde | Estado |
| --- | --- | --- |
| Looks | `presets/looks`: 12, con `grading` y `pixel_art` (`extends`) | P |
| Atmósferas | `presets/atmospheres`: 10; hoy solo se aplica el parche `now` (A13 `stack` pendiente) | P parcial |
| Pixel art | bloque `pixel_art`: `palette_size`, `cluster_sizes`, dither, `edge_preserve` | P; el post siempre asume pixel art de 540×960 |
| Paleta | `src/post/colour`: `extract_palette` (k-means Oklab) a partir de imagen, `read_hex/gpl`, LUT **(verificado)** | P en la librería; **no hay cable «imagen de referencia → grading»** en `scene.json` |
| Estilos de render alternativos (monocromo, halftone, sin pixel art) | — | — (límite documentado en `presets/looks/README.md`: la paleta fija impide tonos sepia o azul puro) |

### 1.5 Motion (movimiento)

| Pieza | Dónde | Estado |
| --- | --- | --- |
| Rigs de cámara | Módulos `camera.rig`: **solo `orbit_pivot` (dolly, crane, lateral, shake, kicks) y `circle`** **(verificado con `cli catalogue`)** | P, 2 rigs |
| Bucle | todo armónico de 1/15 Hz (regla 3) | F por contrato |
| Capas animadas | cada capa con su ritmo (`drones.pts` con waypoints, `crowds`, `fires`, `weather`) | P por capa, no por comportamiento abstracto |
| Comportamientos de gente | funciones puras `position_at`, `pose_at`… en `src/people` | P en biblioteca |

Huecos: no hay «descenso lento hacia el interior», ni grúa, ni spline cerrado, ni travelling vertical con parámetros propios (un `crane_m` sí sube y baja en bucle, pero no desciende y atraviesa). Los drones siguen una polilínea fija; no hay «inspeccionar» (orbitar un objetivo, barrer con el foco).

### 1.6 Composition (composición)

| Pieza | Dónde | Estado |
| --- | --- | --- |
| Tres siluetas (K1–K3) y su IoU | `scene.keys`, `cli evaluate` | F por contrato (regla 6) |
| `camera-fit`, `key-fit` | `src/agent/camera_fit.py`, `src/keyfit` (K0, K1a) | P; K1 completo espera A16 |
| Solver de colocación | `{"place": {...}}`, `src/core/placement.py`: `see_height_m`, `at_s`, `band`, `dark` | P |
| Planos y profundidad | `planes` | P |
| Foco, texto y zonas seguras | `src.pipeline.masks`, `text` | P |

Lo que **no** existe en ninguna dimensión: un documento que reúna las seis. Hoy el «significado» del usuario vive en `brief.md` (prosa) y en parches sueltos; no hay manera de comprobar que lo que pidió está o no en la escena, ni de fijar lo que no se debe cambiar.

## 2. Qué se ve hoy desde fuera (puntos de entrada)

- Prompt → parche: `scene_patch` en `src/infer` (qwen3.5 9b/4b, gpt-oss 20b) convierte una petición en un JSON Merge Patch. Sin Ollama instalado en esta máquina **(del doc, `STUDIO_ANALISIS.md`)**.
- Catálogo: `cli catalog --for` indexa módulos, capas, regiones, landmarks, looks, entregas y escenas; **no** detalles, personas, eventos, atmósferas ni planos.
- `new_scene.py` crea la escena desde `presets/scene_templates/default.json`; los `_new_scene` de la plantilla (rumbo 200°, distancia 900 m, evento `explosion` en la key 1) son valores por defecto, no intención.

## 3. Los seis prompts de G1

Prompt 1 es el de `AGENTE_GRAMATICA.md` §1; los otros cinco los propongo yo, dentro del tema (ciudad semidestruida, masas, melancolía) y distintos en los tres ejes. Estado de cada pieza: ✅ existe, 🟡 se aproxima con lo que hay, ❌ falta.

### P1. Catedral brutalista sumergida

> Una catedral brutalista abandonada, parcialmente sumergida, rodeada de estructuras industriales oxidadas. Pixel art oscuro, luz rojiza, drones inspeccionando las ruinas y una cámara que desciende lentamente hacia el interior.

| Parte | Estado | Con qué / qué falta |
| --- | --- | --- |
| Catedral brutalista | ❌ | `spire_cluster` solo da góticas; **kit `cathedral` y `brutalist_block`** (G7) |
| Abandonada / ruinas | 🟡 | `rubble_heap`, `facade_fragment`; daño de edificio pendiente (A12); **deterioro del kit** (G7) |
| Parcialmente sumergida | 🟡 | `water_level_m` del relieve + agua de OSM si el lugar la tiene; nada que fije «nivel de agua respecto al kit» → **G→A** o decidir por datos |
| Estructuras industriales oxidadas | ❌ | **kit `industrial_plant`** (G7); `metal_burnt` es el único metal |
| Pixel art oscuro, luz rojiza | ✅ | `collapse-noir-pixel` + `reddish_haze` (`now`) |
| Drones inspeccionando | 🟡 | capa `drones` con waypoints; sin comportamiento «inspeccionar» → **G→A** |
| Cámara que desciende hacia el interior | ❌ | rig `descent` y entrar en un interior → **G→A** (rigs); interior de un kit → G7 |

### P2. Éxodo bajo la ceniza

> Una columna de gente huye por una avenida cubierta de ceniza al amanecer; humo en el horizonte, una farola doblada en primer plano, la cámara sube lenta.

| Parte | Estado |
| --- | --- |
| Gente en columna | 🟡 `people/exodus` existe, pero A15 no la dibuja; hoy `crowds` |
| Ceniza, amanecer | ✅ `falling_ash` o `dust_dawn`, look `grey-dawn` |
| Humo en el horizonte | ✅ `smoke`, `far_horizon_glow` |
| Farola doblada | ✅ `street_furniture_down/lamp_post_bent` en `fg_exodus_road` |
| Cámara que sube | 🟡 `orbit_pivot.crane_m` (periódico, no ascenso monótono) |

Hueco principal: ninguno de G; es el prompt «fácil», sirve de línea base.

### P3. Vigilia de velas en una plaza vaciada

> Una plaza de piedra de noche, miles de velas, gente de pie en silencio y una torre apagada al fondo.

| Parte | Estado |
| --- | --- |
| Plaza, torre apagada | ✅ `landmark_lights_fail`, `lattice_tower` o `spire_cluster` |
| Velas | 🟡 `lantern_bearers`, `mourning_group` (luz TRIM); el motor aún no consume `people` |
| Masa quieta | 🟡 `dense_mass/vigil_mass`, `mid_vigil_square` |
| Silencio / ritmo lento | 🟡 sin término de léxico que baje ritmo de cámara y eventos a la vez → **léxico** (G3) |

### P4. Puerto industrial hundido, monocromo

> Grúas y depósitos sobre agua negra, niebla fría, sin color, casi sin gente; una sirena lejana y una grúa que gira.

| Parte | Estado |
| --- | --- |
| Grúas, depósitos, tuberías | ❌ **kit `industrial_plant`** con sockets (grúa sobre depósito) |
| Agua negra, niebla fría | 🟡 `cold_fog`/`salt_mist` + agua de OSM; sin nivel como dato de alto nivel |
| Monocromo sin color | ❌ estilo alternativo (límite de paleta fija) → **G→A** |
| Grúa que gira | ❌ comportamiento de kit ejecutado por A14 o capa plugin |
| Sirena lejana | ✅ `distant_siren` (sonido pendiente) |

### P5. Ciudad de torres a medio caer, atardecer

> Rascacielos con el tercio superior derrumbado, polvo ámbar, un puente cortado y pájaros que despegan.

| Parte | Estado |
| --- | --- |
| Torres | ✅ `spire_cluster/supertall_*`; **kit `tower`** con deterioro daría variantes |
| Tercio superior derrumbado | ❌ estados de deterioro (G7) y A12 |
| Puente cortado | 🟡 `bridge` sin variante rota → deterioro del kit `bridge` es de B (`src/procgen`); lo pido en **G→B** o lo cubre `ruin_field` |
| Polvo ámbar, atardecer | ✅ `amber-dusk` + `dust_dawn`/`reddish_haze` |
| Pájaros | 🟡 `birds_takeoff` (`flash` hoy, `_pending` la bandada) |

### P6. Campo de monumentos bajo la lluvia

> Un campo abierto de ruinas con estatuas y arcos caídos, lluvia fina, cielo violeta, una persona sola caminando entre ellos, la cámara orbita despacio.

| Parte | Estado |
| --- | --- |
| Campo de monumentos | ❌ eje estructural distinto: **kit `ruin_field`** + fuentes/arcos como `fountain`/`dome`/`bridge` caídos |
| Lluvia | ✅ capa `weather` (`rain_over_smoke`) |
| Cielo violeta | ✅ `bruised-violet` |
| Persona sola | ✅ `individual/lone_waiters`, `night_walkers` (A15 pendiente) |
| Órbita despacio | ✅ `orbit_pivot` (`lateral_m`) |

Esta escena difiere de P1–P5 en el **eje estructural** (campo, no ciudad) y en el **narrativo** (consecuencias, no catástrofe), que es lo que G8 debe medir.

## 4. Qué está fijo y qué es parametrizable (resumen)

- **Parametrizable ya, sin tocar nada:** look, atmósfera (`now`), región, cámara base, rigs `orbit_pivot`/`circle`, landmarks en 5 familias, 10 generadores de detalle, planos, eventos de los tipos del motor, colocación por solver, entrega.
- **Parametrizable sólo en la biblioteca (el motor no lo consume):** personas (A15), atmósfera `stack` (A13), recetas de evento con efectos propios (A14), daño de edificio (A12).
- **Fijo:** el pixel art de paleta fija y su resolución, la lista cerrada de tipos de evento, `damage` aleatorio de la ciudad, el metal solo `metal_burnt`, el contrato del bucle y las tres keys.
- **No existe:** documento de intención, léxico, reglas de compatibilidad, memoria de gusto, generadores recursivos con deterioro y sockets.

## 5. Peticiones (a copiar a *Coordinación*)

- **G→A:** (1) rigs de cámara `descent`, `orbit`, `vertical_travel`, `crane`, `closed_spline` y «entrar a un interior»; (2) A12: `city_style.damage` como dato (nivel 0–1 global y por zona) compatible con los estados de deterioro de los kits; (3) estilos de render alternativos dentro del tema (monocromo, halftone, sin pixel art) y paleta por look con salida a `grading`; (4) A14: que un kit pueda declarar un comportamiento (giro, humo, cesión) y el motor lo ejecute; (5) `drones`: comportamiento `inspect` (orbitar un punto o barrer el foco sobre él); (6) confirmar si `place.relief.water_level_m` es accesible como parche desde `scene.json` y si sube el agua sobre edificios.
- **G→B:** (1) `key-fit`/`layout` leen `intent.json` (candados, ejes, huellas); (2) capacidades `intent_parse` y `silhouette_read` en `src/infer` (o las pongo yo en `src/grammar/capabilities/` con el mismo contrato); (3) el catálogo indexa los kits y sus etiquetas; (4) variante «rota» del generador `bridge` y un `spire_cluster` brutalista si se prefiere en `src/procgen`; (5) la métrica de distinción de C10 por eje.
- **G→S:** editor de intención (seis dimensiones, adjetivos, candados, referencias), selector de eje en cada ronda, vista de «qué se entendió» y de la explicación de vuelta, y registro de elecciones para `src/taste`.

## 6. Plan que se deduce

| Tarea | Entrega | Depende de |
| --- | --- | --- |
| G2 | `src/grammar/intent.py` (pydantic) + `presets/grammar/compat.json` con explicaciones y alternativas | nada |
| G3 | `presets/grammar/lexicon.json` (≥ 40 términos) + `docs/LEXICO.md` | G2 |
| G4 | `src/grammar/compose.py` intención → parche; tests con P1–P6 | G2, G3; para P1, P4, P5 y P6, G7 y peticiones a A |
| G5 | parser por reglas y capacidad `intent_parse` + arnés de ≥ 30 prompts | G3, G4 |
| G6 | `src/taste` | API de STUDIO |
| G7 | contrato v2 y los cinco kits | `src/procgen.mesh.Mesh`, `src/details.base` |
| G8 | prueba de concepto con P1–P6 | todo lo anterior |

Orden propuesto: G2 → G3 → G7 (en paralelo con G4, porque G4 necesita los kits para P1) → G4 → G5 → G6 → G8. Los kits entran como generadores de **detalle** o de **landmark** vía `scene.json`; no se tocan `src/details` ni `src/procgen`: el adaptador vive en `src/kits` y se pide el cableado a A10 (instanciador) si hace falta.

## 7. Límites de este borrador

- No se ha ejecutado ningún render; las columnas «Estado» salen de leer código, presets y documentos.
- «Cómo se aproxima» (🟡) es una hipótesis hasta que G4 la pruebe en frames de baja resolución.
- Las cifras de la biblioteca (10 detalles, 12 personas, 11 eventos…) son de `docs/BIBLIOTECA.md` y las comprueba su propio test.

## 8. Estado actual (G2 a G8) y cómo se usa

| Pieza | Dónde | Qué hace |
| --- | --- | --- |
| Documento de intención | `src/grammar/intent.py` | Las seis dimensiones, los tres ejes, adjetivos, referencias, lo que debe y no debe aparecer, candados. `scenes/<slug>/intent.json` es opcional. |
| Compatibilidad | `presets/grammar/compat.json`, `src/grammar/validate.py` | 15 reglas y 10 capacidades con su estado y su responsable. Rechaza lo contradictorio (con alternativas) y avisa de lo que aún no se puede dibujar (con quién debe entregarlo). Candados: `locked_violations`. |
| Léxico | `presets/grammar/lexicon.json`, `docs/LEXICO.md` | 66 términos (ánimo, luz, ritmo, escala, estado, tiempo, estilo, narrativa, movimiento) que mueven varias dimensiones a la vez. `resolve` los combina con tope y es independiente del orden. |
| Parser de prompt | `src/grammar/parse.py`, `presets/grammar/nouns.json` | Reglas: léxico y nombres de cosas (estructuras, objetos, eventos, comportamientos, agua, lugar, negaciones). Devuelve solo lo explícito y la evidencia («esta palabra → esto»). |
| Parser con modelo | `src/grammar/model_parse.py`, `capabilities/intent_parse.toml`, `presets/grammar/parser.json` | La capacidad `intent_parse` de `src/infer`: el modelo solo propone ids; el código los valida contra el catálogo. Solo se usa si un modelo ha pasado el arnés y las reglas dejaron frases sin reconocer. Hoy `approved` está vacío: nadie ha ejecutado el arnés con un modelo. |
| Arnés | `src/grammar/eval.py`, `tests/grammar/data/parse_cases.jsonl` | 32 prompts con la intención esperada, partidos en 20 de ajuste (`dev`) y 12 reservados (`held`). |
| Composición | `src/grammar/compose.py`, `presets/grammar/compose.json` | Intención → parche de `scene.json` (look, atmósfera, ajustes numéricos del léxico, héroe, daño A12, detalles, planos, eventos con su ancla, cámara con los rigs de A, capas) y **la explicación de vuelta**: qué pieza representa cada parte y qué no se pudo. Determinista. |
| Memoria de gusto | `src/taste/` | Preferencias Beta por rasgo (`look:x`, `term:y`, `param:z=low`…) con olvido, muestreo de Thompson y guarda de diversidad; visible (`explain`), corregible (`set_weight`) y borrable (`forget`). |
| Kits recursivos | `src/kits/`, `docs/GRAMATICA_KITS.md` | 10 kits, 43 presets, deterioro 0..1, sockets, comportamientos declarados y huella de silueta. |
| Prueba | `src/grammar/proof.py`, `docs/GRAMATICA_PRUEBA.md` | Seis escenas desde texto, hoja de contacto y distinción por eje. |

**Del texto a la escena**, en una línea de comandos cada paso (todo en CPU salvo el fotograma):

```bash
python -m src.grammar parse "Una catedral brutalista abandonada, luz rojiza, drones y una cámara que desciende" --out intent.json
python -m src.grammar validate intent.json            # contradicciones, nombres que no existen, lo que aún no se dibuja
python -m src.grammar compose intent.json --scene smoke-barcelona --md   # qué se entendió y con qué se representa
python -m src.grammar compose intent.json --scene smoke-barcelona --out patch.json
python -m src.cli plan-change smoke-barcelona patch.json && python -m src.cli apply smoke-barcelona patch.json
```

`compose` no escribe `scene.json`: entrega un parche que pasa, como cualquier otro, por `plan-change` y `apply` (regla de `CLAUDE.md`).

**Reglas de uso.** El usuario manda: lo que escribe o fija con un candado nunca lo cambia el léxico, la memoria de gusto ni ningún agente. El léxico solo rellena lo abierto. Lo que el motor no puede dibujar se acepta y se declara (`≈` aproximado, `✘` no representado), no se oculta ni se rechaza.

**Lo que queda, con dueño:** ejecutar los comportamientos declarados (el motor ya enruta `kit:`, `type: kit`, personas A15 y la lluvia sin luces) (A14: giro de grúa, humo, cesión; las partes animadas ya salen aparte en `KitResult.part_meshes`); entrada a interiores (A; los estilos de render y la paleta por imagen ya están cableados: `pixel_art.style` y `pixel_art.palette`); `cli intent` y que `key-fit` lea la intención y la huella de los kits (B); el editor de intención, el selector de eje, la vista «qué se entendió» y la llamada a `taste.record` en cada elección (STUDIO). Todo está pedido en *Coordinación* de `BLOQUE_FINAL.md`.

