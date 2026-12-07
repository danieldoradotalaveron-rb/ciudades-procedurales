# Bloque B2: de «una escena válida» a «un vídeo sin programar»

Para: la sesión B. Sigue las mismas reglas, la misma propiedad de archivos y la misma *Coordinación* que `BLOQUE_FINAL.md`; la coordinación sigue en ese archivo.

## Dónde estamos (25 oct, `generator`)

- **B1–B8** fusionados y revisados: el grep contra el sobreajuste sale limpio y la suite pasa, salvo los 3 fallos de siempre.
- **Bloque A, ya en el motor:**
  - ninguna capa trae datos de París: sin sus claves, cada parte de la capa no se construye;
  - el solver `{"place": {...}}` (`src/core/placement.py`);
  - `extends`;
  - relieve `dem` (con aplanado de DSM y nivel del agua);
  - mar a partir de la costa;
  - landmarks de procgen con preset;
  - `camera.look_at {landmark}` y `camera.from {bearing_deg, distance_m}`;
  - rejillas derivadas;
  - texto desde `translations.json`;
  - créditos y relieve en el manifiesto.
- **Prueba hecha por A:** `scenes/smoke-barcelona` (fuera de git; mira su `scene.json`). Es tu plantilla con relieve `dem`, el preset `spire_cluster/sagrada_familia`, `look_at`/`from` y `sea_point`. Renderiza Barcelona entera: 29.946 edificios de OSM, Collserola detrás y la basílica, sin código propio de Barcelona.

Lo que falta es que **`cli new` produzca una escena completa y bonita sin que nadie escriba datos a mano**. Las capas ya no tienen valores por defecto: necesitan que alguien rellene su bloque (arena, frentes, marchas, layout de prensa, rutas…). Ese alguien tiene que ser el pipeline (solver, grafo de calles, catálogo), no un agente programando.

---

## B11. Plantilla v2 (pequeña, primero)

`presets/scene_templates/default.json` (y lo que genera `cli new`):
- relieve `dem` con la cadena de fuentes por país (ICGC delante en Cataluña, CNIG en España, Copernicus en el resto); el analítico plano solo como último recurso sin red;
- sin `terrain_grid`, `detail_region` ni `river`, porque ahora se derivan;
- `landmarks` con el landmark héroe, elegido del catálogo de presets por el brief (`cli catalog --for`) o como `osm_extrude` del edificio geocodificado;
- `camera.look_at {landmark, z_m}` + `camera.from {bearing_deg, distance_m}` + `height_m`;
- `sea_point` cuando el lugar es costero (busca agua en OSM o geocodifica «mar» cerca);
- todas las capas activas, con sus bloques rellenados por B12;
- el texto solo en `translations.json` (las líneas pueden ir sin `text`).

`cli new` sigue terminando en `validate`.

## B12. Auto-layout de capas (`src/agent/layout.py`, `cli layout <slug>`) — **la pieza clave**

Rellena los bloques de las capas a partir de los datos del lugar, la cámara y el landmark, **sin coordenadas escritas a mano y sin nombres de lugar en el código**. Usa:
- el solver: `src.core.placement.solve`, o devolver peticiones `{"place": {...}}` en el propio `scene.json`;
- el grafo de calles: `src/geo/streets`;
- las features de la escena (`paths().features`);
- la proyección: `src.core.placement._project`, o pide en *Coordinación* una API pública.

Mira el bloque de cada capa en `scenes/paris-after-collapse/scene.json` para conocer las claves.

- **`crowds.arena` {origin, toward}:** el mayor espacio abierto en cuadro (parques y plazas de OSM) entre la cámara y el landmark, con `toward` = el landmark.
- **`crowds.fronts`, `streams`, `runner_corridors`, `far_masses`:** posiciones relativas al arena, con proporciones tomadas de París (escaladas a la longitud del arena) y comprobadas con el solver para que caigan en cuadro y fuera del texto.
- **`crowds.marches`:** las 2–4 calles con nombre más largas que cruzan el cuadro, del grafo de calles por clase y longitud visible.
- **`crowds.bridge`:** un puente de OSM en cuadro si lo hay.
- **`crowds.convoy`:** una ruta por la calzada principal más visible.
- **`armour.road_names` (o `fallback_path`):** la avenida principal en la mitad inferior del cuadro.
- **`press.layout`:** la estatua, el camión y la policía, como peticiones `place` en la franja media e inferior, sobre plazas o calzadas.
- **`rave.centre`:** `{"place": DEFAULT_REQUEST}`, que está en `src/rave/placement.py`.
- **`dieselpunk.paths`, `hero_pass.path`, `drones.*`, `horizon`, `weather.lightning`, `weather.leaflets`:** relativos a la cámara y al landmark, con las proporciones de París como regla.
- **`fires.large`:** 3–5 fuegos, en calzadas y plazas en cuadro, uno anclado a la explosión de la timeline.

**Resultado:** un parche JSON Merge Patch que se aplica con `cli apply`, o `cli layout --write`.

**Tests (sin GPU):**
- París sin sus bloques de capas recupera algo razonable: todo en cuadro, nada encima del texto, la arena en un parque.
- Una escena sintética pequeña da bloques válidos.

## B13. `cli run <slug> --until <etapa>`: el bucle de producción

`validate → fetch (OSM + DEM) → playblast → render → post → evaluate → deliver`. Respeta las claves: lo cacheado no se rehace. Se para en la primera puerta que falle, la explica e imprime el `plan-change` del arreglo sugerido.

Añade `cli fetch <slug>`, que envuelve `src.geography.fetch_osm` más la precarga del DEM.

## B14. Test de humo de ciudades (preparación; el render lo ejecuta y arregla A)

`tests/test_cities_smoke.py` es opt-in con `PAC_SMOKE=1`, porque usa GPU y red. Para París (la escena real), Barcelona, Nueva York, Tokio y Lisboa:
1. crea la escena con `cli new` (keys sintéticas), `cli layout` y `cli fetch`, con caché de OSM y DEM en `~/.cache/pac`;
2. renderiza un frame en `blocking` con `cli frame`;
3. comprueba que hay edificios, que el landmark está en cuadro (`masks.focus_mask` sobre `render_aov`), que no hay nada flotando y que no hay errores.

Elige cada landmark de los presets que ya existen (celosía, cúpula, agujas, puente), sin crear código. Lo que falle por culpa del motor va a *Coordinación* como `B→A` con el error exacto.

## B15. Piloto de Barcelona (B10 actualizado)

`scenes/barcelona-sagrada/` con `cli new` + `cli layout` + `cli fetch`, keys provisionales (marcadas así en `brief.md`) y `cli run --until evaluate`. Tienes GPU para playblast y para renders de hasta 30 frames, avisando en *Coordinación*. El render completo y la entrega los decide el usuario cuando lleguen sus keys.

Itera con `evaluate`: hallazgos de foco, keys, interfaz y eventos. Apunta en `scenes/barcelona-sagrada/notes.md` qué funcionó y qué no, porque esas lecciones van al catálogo. **Ninguna línea de código con nombre de Barcelona:** lo que falte es un hueco de la biblioteca y se pide o se generaliza.

## B16. Guía de usuario (`docs/GUIA_USUARIO.md`, en español)

De punta a punta, para el usuario:
- cómo pedir un vídeo (prompt + tres siluetas, con un enlace a `docs/GUIA_SILUETAS.md`);
- qué hace cada etapa y qué ve en cada puerta ★;
- cómo pedir cambios en lenguaje natural (el agente los traduce a `plan-change` y `apply`);
- dónde están las versiones y las hojas A/B;
- cómo entregar en Instagram.

Una página por sección, con ejemplos reales de París.

## B17. Skills y MCP al día

Actualiza `.claude/skills/*`, `CLAUDE.md` y las herramientas MCP con lo nuevo:
- `look_at`/`from`;
- `{"place": {...}}`;
- `extends`;
- landmarks con preset;
- `cli layout`, `cli run` y `cli fetch`.

La skill `layout-layers` debe decir **primero `cli layout`, después ajustar con parches**, nunca escribir coordenadas a mano.

## B18. Inferencia delegada (antes B9; opcional, con GPU coordinada)

Sin cambios respecto a `BLOQUE_FINAL.md`. Además hay una primera capacidad real: `scene_patch`, que convierte una petición de cambio en lenguaje natural en un JSON Merge Patch válido. Sus casos de evaluación salen de los parches de París (`git log -p scenes/paris-after-collapse/scene.json`) y su validador es `cli plan-change`.

---

## Orden sugerido

B11 → B12 → B13 → B14 → B15, y B16/B17 en paralelo cuando haya huecos. B12 es lo que más acerca el objetivo.

## Lo que hace A mientras tanto (para que no lo dupliques)

- Fachadas, tejados y alturas del perfil regional y de `src/geo/heights`, para que Barcelona no salga con fachadas haussmannianas.
- Probar el mar desde la costa en un encuadre costero.
- Ejecutar y arreglar `test_cities_smoke` con lo que prepares en B14.
- El render completo de París a la clave actual (tu calibración de `evaluate`).
- Las peticiones de *Coordinación*.

---

## Estado (lo mantiene la sesión B)

| Tarea | Estado | Rama / commit | Notas |
| --- | --- | --- | --- |
| B11 plantilla v2 | hecha | `b/b10` · e0907bb + `b/b11` · 4c7ac4a, fusionadas | Cadena de relieve por región (`presets/dem_sources.json`), `place.sea_point` en costa, héroe elegido del catálogo o `osm_extrude`, `--layout` |
| B12 `cli layout` | hecha | `b/b12` · ebb06b8, fusionada en 55a894a | 77 tests en `tests/agent`; peticiones a A en *Coordinación* |
| B13 `cli run` / `cli fetch` | hecha | `b/b13` · 21acc0c, fusionada en 67f40f3 | 64 tests en `tests/agent` |
| B14 test de humo de ciudades | hecha | `b/b14` · 11575a4 + `b/fix-smoke`, fusionadas | `PAC_SMOKE=1`: las 5 ciudades pasan en una ejecución de 6 min 36 s (25 oct, motor 13d2bdb); landmark en cuadro 1.090–37.735 px, flotando <0,05 % |
| B15 piloto de Barcelona | parcial | `b/b10` · e0907bb | Escena creada, OSM (29.939 edificios), DEM ICGC 2 m, frames y playblast OK; IoU de keys 0,32–0,39 con keys provisionales sin ajustar; `evaluate` completo bloqueado (necesita secuencia contigua). Falta: `cli layout`, ajuste de cámara, `run --until evaluate` |
| B16 guía de usuario | hecha | `b/b16` · c4f9a45, fusionada en a119c57 | `docs/GUIA_USUARIO.md` |
| B17 skills y MCP al día | hecha | `b/b17` · e8198ea, fusionada | 99 tests en `tests/agent` + `tests/mcp`; MCP con `layout`, `fetch`, `run` |
| B18 inferencia delegada | hecha | `b/b18` · eb6ba63, fusionada | `scene_patch`; recomendado `qwen3.5:9b` sin razonamiento (14/14 válidos, 13/14 exactos, p50 0,66 s); Ollama en `~/.local/ollama`, pesos 23 GB en `~/.ollama` |
| Backlog 1 pulido de layout | hecho | `b/bl1` · 060ef75, fusionada | `src/agent/suggest.py` (parche sugerido por tipo de hallazgo) y `cli layout --refine` (máx. 3 rondas, 600 s, ≤30 frames) |
| Backlog 4 presets | hecho | `b/bl4` · 91b6e36, fusionada | 27 landmarks y 4 looks; huecos de generadores en el informe |
| Backlog 2 playblast con evaluación | hecho | `b/bl2` · cef3067, fusionada | `evaluate --keys-only` (7 frames por key) y `cli playblast-eval`; `cli run` lo usa como puerta tras el playblast |
| Backlog 3 cámara por keys | hecho | `b/bl3` · 82d2262, fusionada | `cli camera-fit`; en el piloto (objetivo proxy, 600 evaluaciones, 43 s) IoU medio 0,118 → 0,438; `--render` sin probar (GPU ocupada) |
| Backlog 5 versiones y A/B | hecho | `b/bl5` · ecf44e0, fusionada | `cli run` crea versión al entregar, `evaluate` compara con la anterior, `cli versions` |
| Backlog 7 borrador del PR | hecho | `b/bl7` · 1fa5f7a, fusionada | `docs/PR_GENERATOR.md`; el PR no se abre. El repo local no tiene `main`, solo `master`: confirmar la base |
| Fixes del piloto (compact brief, camera-fit, suggest, explosión en cuadro, alturas por perfil) | hecho | `b/fix-pilot`, fusionada | 245 tests en agent/geo/heights/metrics/mcp |
| Fix `cli fetch` | hecho | `b/fix-fetch`, fusionada | pasaba el slug posicional a `fetch_osm`, que solo acepta `--scene` |
| Layout con oclusión (`b/lay2`) | hecho | `b/lay2` · fd32f0d, fusionada | Fuegos y explosión con `at_s`/`see_height_m` (25–30 m), relajación acotada (máx. 4 pasos), plantilla con `heights` y `floodlight` 1,5; 198 tests agent+mcp. Crowds y press siguen geométricos |
| B15 piloto con lo nuevo | pendiente de `b/lay2` | | `layout --refine`, `camera-fit --render`, `run --until evaluate` con la secuencia completa |
| Prueba de aceptación (`docs/ACEPTACION.md`) | pendiente de `b/lay2` | | Ciudad nueva solo con la CLI/MCP |
| Catastro / Overture en `src/geo/heights/clients.py` | backlog | | Alturas medidas |
| Prueba a ciegas de 10 ciudades (`docs/PRUEBA_CIEGA.md`), encargo del usuario vía A | pendiente de `b/lay2` | | Absorbe la prueba de aceptación (`docs/ACEPTACION.md`, la primera ciudad al detalle). 10 ciudades sin usar, repartidas por continentes, tamaños y relieve, con OSM; hoja de contacto de un frame por ciudad |
| Agente C, fase C0: C1–C4 | hechas | `c/base`, `c/c1a`, `c/c1b`, `c/c2`, `c/c3`, `c/c4`, fusionadas | 10 generadores de detalle, 12 tipos de personas, 11 eventos, 10 atmósferas, 7 looks; C5 hecha (`c/c5`, 18 recetas, `src/planes_lib`); adaptador de diccionario del instanciador (`c/adapt`); C6 (`docs/BIBLIOTECA.md`) pendiente |
| Fix `sea_polygons` en dársenas (`b/coast-port`) | hecho | `b/coast-port` · 43c2d94, fusionada | 22 tests en `tests/geo`; extracto real: 248,8 km² / 100 % de edificios → 111,6 km² / 0 % |
| Layout con oclusión (`b/lay2`) | hecho | ver arriba | |
| B15 piloto con la secuencia completa (`b/b15b`) | hecho (sin entrega) | `b/b15b` · af7b84e, fusionada | 4 rondas de `run --until evaluate`, ~480–600 s cada una. IoU 0,426/0,364/0,414 → 0,464/0,428/0,474; quedan 9 altos (contraste móvil, siluetas, texto k3) que dependen de las keys reales y del texto final |
| Fixes del piloto 2 (`b/fix-pilot2`) | hecho | `b/fix-pilot2` · ba0c88b, 395abf0, 0fda813, 21ca4e4, fusionada | `camera-fit --render` completo (27 frames reales: IoU medio 0,503 → 0,572), sugerencias de cámara validadas con proxy (`validated`) y `--verify-suggestions`, arena de calles en `layout` (`arena: street_fallback`). Sin probar: el camino real de `--verify-suggestions` y cómo se ve la arena de calles en un render |

## Agente B unificado (`INSTRUCCIONES_B.md`)

| Tarea | Estado | Rama | Notas |
| --- | --- | --- | --- |
| 4.1 Prueba a ciegas de 10 ciudades + aceptación | en curso | `b/blind` | Informe pendiente |
| 4.1 B14 (5 ciudades), B15 (piloto sin entrega) | hechas | ver arriba | |
| 4.2 C6 `docs/BIBLIOTECA.md` + `docs/PLANOS.md` | hecha | `b/c6` · 6b51a63, fusionada | 21 tests de docs; 6 escenas de ejemplo validadas. Descubrió: `expand_planes` no resuelve rangos/`choice`, no lee `people`/`events`/`pair_*`, y no protege foco ni keys |
| 4.2 C7–C9 (capas plugin, materiales/FX, expansión completa) | bloqueada por A12–A15 | | |
| 4.2 C10 métrica de distinción en `evaluate` | hecha | `b/c10` · 0f19ba4, fusionada | 233 tests metrics+agent; umbral 0,12 (por encima de re-grades suaves hasta 0,11, por debajo del par distinto más cercano, 0,17). Calibración con solo París como render real: es una primera calibración |
| 4.2 C11 prueba de variedad | pendiente | | Tras C10 y la prueba a ciegas |
| 4.3 K0 huellas de silueta | hecha | `b/k0` · 0f88830, fusionada | 133 elementos (landmark, detail, people, event, fx); `candidates_for_blob` explicable y determinista; 384 tests keyfit+catalog. Límites: las distancias son convenciones por familia, no medidas |
| 4.3 K1 `cli key-fit`: descomponer (K1a) | hecha | `b/k1a` · 2211306, fusionada | 14 tests. Limitación: las torres que salen de una masa quedan en una sola mancha (solo se ven en `peaks`); falta partir la masa por picos del perfil. Asignar/proponer/optimizar esperan a K0 y A16 |
| 4.3 K2 `silhouette_read` | pendiente | | Tras K1 |
| 4.3 K3 modelo propio | bloqueada por A17 | | |
| 4.4 Cierre (PR, guías, skills con key-fit y planos) | pendiente | | |

| Tarea (agente B) | Estado | Rama | Notas |
| --- | --- | --- | --- |
| `cli planes` + catálogo de detalles, personas, eventos, atmósferas y planos | hecha | `b/planes` · 314bb8f, fusionada | 159 tests (cli planes, planes_lib, catálogo, docs). El motor ya expande planes con las recetas (79f94e3): `cli planes` es respaldo y detecta ese caso. Falta el campo `footprint` en las entradas de detalles y conectar `cli planes` a `cli run` |
| C7+C8 capas plugin `paper_drift`, `bird_flock`, `cable_sparks` | hecha | `b/c7` · 1cb5e79, fusionada | FX 101–104; 173 tests tras la fusión con planes. Sin verificar: las chispas se aclararon pero la imagen no se volvió a mirar |
| 4.3 K1b `cli key-fit` | hecha | `b/k1b` · 72da170, fusionada | 79 tests en las áreas tocadas (sin la batería completa: máquina saturada). Real: IoU de render 0,503 → 0,647 (`camera-fit` 0,503 → 0,572), 197 evaluaciones, 600 renders, ~41 s, reproducible. Escena de piloto con keys provisionales: ninguna key bajo 0,6 |
| Moods, daño y cámaras como datos (`b/moods`) | hecha | `b/moods` · d08e79d, fusionada | 8 daños, 10 cámaras, 9 moods, `cli mood`, `cli new --mood`; 122 tests tras la fusión. Pendiente: indexar damage/cameras/moods en el catálogo |
| Prueba a ciegas de 10 ciudades | hecha, con mal resultado | `b/blind` · f532b1c, fusionada | Ninguna produjo vídeo válido por `cli run` (keys provisionales idénticas); 9 completaron la cadena a mano; Venecia, error del motor. Arreglos de B en `b/blind-fixes` |
| Peticiones de STUDIO y GRAMÁTICA en archivos de B (`b/studio-grammar`) | hecha (6 de 11 puntos) | `b/studio-grammar` · 13e54d8, 9450681, 3d2bf4d, 8db0d6a, fusionada | `geocode_candidates`, `camera-fit --n/--json`, `public_api.md`, `alternatives` en `evaluate --json`, `register_validator`, puentes con `damage`. Un conflicto en `src/infer/capabilities.py` con el agente INFER resuelto conservando ambas funciones; 69 tests de `tests/infer`. Pendientes de GRAMÁTICA (esperan su diseño): `intent.json`, `intent_parse`/`silhouette_read`, kits en el catálogo, distinción por eje |
| Arreglos de la prueba a ciegas (`b/blind-fixes`) | hecha | `b/blind-fixes` · 37c7385, fusionada | `cli run` sobrevive a un plan-change que falla; `--key-gate error|warn|off` (warn automático con keys provisionales); `layout` sin `fetch` da mensaje claro; estimaciones calibradas (render 0,20 s/frame, completo ~640 s en vez de 2452 s: post, loops, audio y encode con una o ninguna muestra); consulta de agua con 3 mirrors y caché de fallos; sinónimos en `cli catalog`; `regions/generic.json` (valida con `jsonschema`) que `cli new` aplica sin `--region`; `docs/HUECOS_BIBLIOTECA.md`. 115 tests en las áreas tocadas. Resto: Cairo sin arena de multitudes (calles cortas en el pasillo) y `crowds.bridge` saltado en 3 de las 4 ciudades repetidas |
| 4.4 Cierre: borrador del PR, guías, skills, CLAUDE.md y MCP (`b/close`) | hecho | `b/close` · f9f1a94 + corrección de Ollama, fusionada | 71 tests de docs, skills y MCP. El PR no se abre. Casillas de la definición de hecho: 1 parcial, 2 parcial (0/10 vídeos válidos por `run` en la ronda 1), 3 hecha el 25 oct (6 min 36 s), 4 parcial (K2 en curso, K3 sin modelo), 5 parcial (falta C11), 6 necesita al usuario, 7 la pasa A, 8 hecha |
| Disco lleno (aviso) | resuelto el 25 oct 21:5x | — | `/` llegó al 100 % por las cachés de AOV de 450 frames (~24 GB por ciudad: 213 GB de la ronda 1 de la prueba a ciegas, 102 GB de la ronda 2 en curso, 95 GB del piloto). Borrado `renders/` de las 10 escenas de la ronda 1 (211 GB, finalizada y documentada); libres 217 GB. `b/blind2` borra `renders/` de cada ciudad tras registrarla. Queda `pac-b-b15b` (95 GB de renders del piloto) por borrar si hace falta |

