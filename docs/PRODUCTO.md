# Mapa de capacidades (P1)

Para quién: el usuario y los agentes. Qué puede pedir hoy un usuario, con qué comando o pantalla se consigue, qué
existe sin camino de uso y qué está duplicado. Verificado sobre `generator` en `0589dc0` (25 oct 2026, noche: tras s/s7, g/g9, A14, A15, kits en el motor y `pixel_art.style`) ejecutando
`cli catalogue`, `cli catalog --json`, `cli mood --list`, los `__main__` de `src/` y leyendo `src/agent/commands`,
`src/mcp`, `src/studio/app.py` y las skills. Agente PRODUCTOR (P). Se actualiza en cada bloque.

Tres puertas de entrada al mismo sistema: la **CLI** (`python -m src.cli`, 27 subcomandos), los **MCP** (`python -m
src.mcp pipeline|catalog`, 17 + 2 herramientas, cada una un subcomando de la CLI) y **STUDIO** (`python -m
src.studio`, web local con rondas de 5 propuestas). Las skills de `.claude/skills/` son el manual del orquestador y
solo conocen la CLI.

## 1. Qué puede pedir hoy un usuario

| Petición | Comando o pantalla | Skill | Estado |
| --- | --- | --- | --- |
| **Escena nueva** desde un prompt, un lugar y tres siluetas | `cli new <slug> --keys k1,k2,k3 [--times] [--place \| --latlon] [--brief] [--region] [--look] [--landmark t/p] [--mood m] [--no-layout]` | `new-scene` | Funciona. Geocodifica (Nominatim, caché), busca mar (Overpass), elige cadena DEM, elige héroe por catálogo, aplica el mood y, si ya hay OSM, hace `layout`. STUDIO: asistente **Nuevo vídeo** (3 rondas: brief, lugar con hasta 8 candidatos, sujeto) |
| **Preparar siluetas** (JPG, dibujo, grises) | `python -m src.keys_prep a.jpg b.png c.png --out scenes/<slug>/keys` | `new-scene` | Funciona; contrato en `src/scene/keys.py`. Siluetas de prueba: pack `data/silhouettes/pack_v1` (108) y `python -m src.silgen --scenes N --out DIR [--view perspective] [--labels]` |
| **Lugar**: OSM y relieve | `cli fetch <slug> [--force] [--json]` | `new-scene` | Funciona; caché por escena (`data/*.json`) y DEM en `~/.cache/pac/dem`. Overpass tarda de 100 a 1.200 s (prueba a ciegas) y es el paso más lento |
| **Validar** escena, referencias y siluetas | `cli validate <slug>` (`python -m src.scene validate` es lo mismo; `resolve` escribe `resolved.json`) | todas | Funciona |
| **Cámara**: encuadre a mano | parche sobre `camera` → `cli plan-change` → `cli apply` → `cli frame --stage viewport` | `place-and-camera` | Funciona. Rigs: `orbit_pivot`, `circle`, `move`, `descend`, `crane`, `orbit`, `dolly`, `spline`. Presets de movimiento en `presets/cameras/` (10), usados por los moods |
| **Cámara**: que la silueta mande (solo cámara) | `cli camera-fit <slug> [--write] [--budget N] [--render]` | ninguna | Funciona (proxy de arcilla; `--render` lo valida con GPU). STUDIO etapa 4 lo usa con varias semillas |
| **Cámara + blocking**: que las tres siluetas manden | `cli key-fit <slug> [--write] [--n N] [--evals N] [--dry]` y `cli run --fit key` (por defecto) | ninguna | Funciona (CMA-ES sobre mapas de clases de arcilla, A16). El banco K5d mide 0/12 keys ≥ 0,6 con `camera-fit`; con `key-fit` no está medido aún |
| **Blocking**: ver y medir | `cli frame <slug> --stage blocking --frames F1,F2,F3` y `cli evaluate <slug>` (hoja de siluetas con IoU) | `place-and-camera` | Funciona |
| **Playblast** (450 frames en arcilla) y su métrica | `cli playblast <slug>`; `cli playblast-eval <slug>` o `cli evaluate --playblast` | `place-and-camera`, `timeline-and-text` | Funciona. `cli run` lo usa como puerta de keys |
| **Capas** (fuego, humo, multitudes, blindados, drones, dieselpunk, clima, horizonte, prensa, rave, dressing, details, bandadas, chispas, motas, papeles) | `cli layout <slug> [--write] [--refine [--render] [--rounds] [--max-seconds]]`, después parches con `{"place": {...}}` | `layout-layers` | Funciona. 16 capas registradas; `layout` omite las que no tienen requisitos (sin plaza, sin puente) y lo dice |
| **Planos de profundidad** (xfg, fg, mid, bg, far + atmósfera) | `scene.json::planes` (18 recetas en `presets/planes/`); el motor las expande solo (`resolve.expand_planes`). `cli planes <slug>` las expande a `details.groups` explícitos | ninguna | Funciona. `cli planes --write` ya no hace falta (`--force` lo admite) |
| **Detalles y personas** (escombros, vehículos, barricadas, cables, 12 tipos de gente) | por planos o por `scene.json::details` y `people` | ninguna (está en `docs/BIBLIOTECA.md`) | 41 presets de detalle y 36 de personas en el catálogo |
| **Eventos** | `scene.json::timeline` con los 8 tipos del motor (`flash`, `flare`, `blackout_wave`, `landmark_lights_fail`, `explosion`, `teargas_volley`, `police_charges`, `molotov_throws`) más los tipos registrados de `src/event_types/` (A14; referencia `building_collapse`, que se expande en efectos); 11 recetas en `presets/events/` (`python -m src.events_lib expand`), que entran por los moods | `timeline-and-text` | Funciona; las recetas se traducen a tipos del motor; B puede convertir las recetas `pending` en tipos registrados |
| **Efectos sobre edificios** (temblor, derrumbe) | `scene.json::effects = [{id, use, target, window, envelope, params, seed}]`; tipos en `src/effects/<tipo>/` (`tremor`, `collapse`) | ninguna | Funciona en el motor (A18–A22); sin comando que lo liste ni skill que lo use. E lo amplía |
| **Mood** (look + atmósfera + daño + cámara + planos + eventos de una vez) | `cli mood <slug> <nombre> [--write] [--seed] [--density]`; `cli mood --list` (9); `cli new --mood` | ninguna | Funciona. Es el «arranque» más cercano a una receta de producción |
| **Intención en texto** (gramática: seis dimensiones, 66 términos, kits) | `python -m src.grammar parse "<texto>" --out intent.json` → `validate` → `compose --scene <slug> --out patch.json` → `cli plan-change` → `cli apply` | ninguna | Funciona en CPU; los kits se dibujan solo con `engine_shim` (el motor no enruta `kit:`). Sin `cli intent` (G→B pendiente) |
| **Look** (12 presets) y atmósferas (11); estilos `pixel_art.style` = `pixel`, `smooth`, `mono`, `halftone` y paleta por look `pixel_art.palette` (rampas y tinte) | `extends: ["looks/<id>"]` o parche sobre `grading`, `pixel_art`, `atmosphere`; `cli post` sobre la caché de AOV | `look-dev` | Funciona (estilos y paleta entregados esta noche por A; los 12 looks aún no los usan: hueco para B/G, `etched-night` y `sepia-ruin`). STUDIO etapa 7: ronda de looks sobre AOV en segundos |
| **Texto** y traducciones | bloque `text` y `translations.json`; `cli frame` con texto; `cli deliver` hace los bucles por idioma | `timeline-and-text` | Funciona |
| **Sonido** | se genera en `cli deliver`; `python -m src.audio.analyze --wav` mide | `soundtrack` | Funciona; sin comando para oír la mezcla antes de entregar (STUDIO lo tiene: `/api/scenes/<slug>/audio`) |
| **Render y entrega** | `cli render`, `cli post`, `cli deliver`, `cli version`; `cli run <slug> --until deliver [--allow-full]` lo encadena con caché y puertas | `deliver` | Funciona. `run` se niega a más de 30 frames sin `--allow-full`. Dos fallos de `deliver` abiertos (S→A: `verify` importa `TextLayer` y busca `<base>_credits.md`) |
| **Cambios** con coste antes de aplicar | `cli plan-change <slug> patch.json` → `cli apply`; `cli status` dice qué caducó | todas | Funciona. La estimación de tiempo de `run` sobrestima ~40× el render (B lo anotó) |
| **Versiones y comparación** | `cli versions <slug> [--compare vA vB]`, `cli evaluate` hace hoja A/B con la anterior | `deliver` | Funciona |
| **Evaluación** (hallazgos localizados, IoU, movimiento, costura, interfaz de Instagram, distinción) | `cli evaluate <slug> [--json] [--keys-only] [--list-frames] [--verify-suggestions] [--distinction]` | `look-dev`, `deliver` | Funciona |
| **Catálogo** | `cli catalog [--for "texto"] [--kind k] [--json]` (12 clases, 198 fichas: 10 módulos, 12 capas, 6 regiones, 40 landmarks, 12 looks, 6 entregas, 2 escenas, 41 detalles, 36 personas, 11 eventos, 10 atmósferas, 18 planos) | `new-scene`, `layout-layers`, `new-layer` | Funciona. No indexa moods, kits (23 presets), efectos ni cámaras |
| **Rondas de 5 y preguntas** (elegir, «más como esta», mezclar, texto libre, editor de intención, eje por ronda, memoria de gusto) | `python -m src.studio` → `http://127.0.0.1:8765`; árbol de versiones por decisión; cola GPU/CPU con cancelación | ninguna (`docs/STUDIO.md`) | Funciona (prueba de aceptación S6; S7 fusionada). Los agentes pequeños requieren Ollama. Siluetas propuestas: `src.silgen.propose_keys` (K7d) está listo para el asistente, falta conectarlo |
| **Inferencia delegada** | `python -m src.infer capabilities \| run \| report \| eval`; capacidades `echo_structured`, `scene_patch`, `intent_parse` | ninguna | **Sin uso posible hoy: Ollama no está instalado en esta máquina** (`which ollama` vacío, puerto 11434 cerrado). Todo lo que depende de un modelo local cae al camino determinista |
| **Banco de siluetas** | `python -m src.silbench run --split test [--fitter key-fit]` | ninguna | Funciona (CPU). Necesita escenas base con OSM en disco (`presets/silbench/bases.json`: las `smoke-*`, que son git-ignoradas y solo existen en el árbol principal) |
| **Prueba de humo de ciudades** | `PAC_SMOKE=1 pytest tests/test_cities_smoke.py` (Barcelona, Nueva York, Tokio, Lisboa) | ninguna | Funciona con red y GPU |
| **París bit a bit** | `python -m src.validation.golden check [--fresh]` | `deliver`, `new-layer` | Hoy `cli status paris-after-collapse` da todas las etapas **stale** (0/450 en caché): la puerta exige `--fresh` (render completo, GPU) |

## 2. Qué existe pero nadie usa (sin camino desde la CLI, las skills o STUDIO)

Medido con el grafo de imports (`grep` de `src.<paquete>` fuera del propio paquete) y con las menciones en skills y `CLAUDE.md`.

| Pieza | Dónde | Qué le falta | Dueño |
| --- | --- | --- | --- |
| `src/infer` entero (router, lock, gestor de recursos, telemetría, arnés) | `src/infer` | Ollama instalado y un modelo aprobado en `models.lock.json`. Hasta entonces, `scene_patch`, `intent_parse` y los agentes pequeños de STUDIO no se ejecutan nunca | usuario (instalar), I |
| Gramática (`parse`, `validate`, `compose`), léxico y kits (10 kits tras g/g9) | `src/grammar`, `src/kits`, `presets/grammar`, `presets/kits` | Un subcomando `cli intent`. Los kits ya llegan al motor (`type: kit`, `generator: kit:<n>`, A→G de esta noche); faltan sus comportamientos. Ninguna skill nombra la gramática ni los kits; STUDIO sí tiene editor de intención (s/s7) | B (`cli intent`), P (skills) |
| Memoria de gusto | `src/taste` | STUDIO ya la usa en todas sus rondas (s/s7). Desde la CLI no hay camino: `key-fit`, `mood` y `catalog --for` no la leen | B (opcional) |
| Efectos (`scene.json::effects`) | `src/effects`, `src/rendering/effects_runtime.py` | Entrada en el catálogo, mención en `look-dev` o `timeline-and-text`, y propuestas en las rondas de STUDIO | B (catálogo), P (skills), S |
| Huellas de silueta y descomposición | `python -m src.keyfit footprints \| decompose` | Las usa `key-fit` por dentro; como diagnóstico para el usuario no las nombra ninguna skill | P (skills) |
| Moods | `cli mood`, `presets/moods` | No están en el catálogo ni en ninguna skill; son la base natural de las recetas de producción (P5) | B (catálogo), P |
| Presets de cámara | `presets/cameras` (10) | Solo entran por los moods; `place-and-camera` no los nombra | P (skills) |
| `camera-fit --render`, `layout --refine --render` | `src/agent` | Comprueban con GPU lo que el proxy promete; nadie los pasa (en la prueba a ciegas Dubái salió «landmark en cuadro» sin estarlo) | P (skills: hacerlos el valor por defecto con GPU libre) |
| `cli evaluate --verify-suggestions`, `--list-frames`, `--keys-only`, `--distinction` | `src/agent/commands/evaluate.py` | Sin mención en skills | P (skills) |
| Extracción de paleta de una imagen de referencia | `src/post/colour` | Sin cable a `grading` (lo anota `compose`: «G→A»); el paquete `src/post` no lo importa ningún código, solo sus tests | A |
| Datos sintéticos para K3 | `python -m src.pipeline.synth_data`, `~/.cache/pac/keyfit/silgen_v1` | Entrenar el modelo (K3) y un camino de inferencia | B |
| Servidores MCP | `python -m src.mcp pipeline\|catalog` | Están registrados en esta sesión (`mcp__pipeline__*`), pero las skills dicen siempre `python -m src.cli`. Sin herramienta MCP para `key-fit`, `camera-fit`, `mood`, `planes`, `playblast-eval`, `versions` ni `catalog` (solo `search`/`get`) | B |
| `cli clean`, `--drop-versions` | `src/cli.py` | Sin skill que diga cuándo limpiar (las cachés de `smoke-*` y `blind-*` suman GB) | P (skills) |
| `README.md` de `presets/looks`, `presets/planes`, `src/details`, `src/events_lib`, `src/keyfit` | varios | Son buenos y no están enlazados desde `CLAUDE.md` | P |

## 3. Duplicados: dos maneras de hacer lo mismo

Propuesta de cuál se queda; no se borra nada, se pide al dueño.

| Qué | Camino A | Camino B | Propuesta | Dueño |
| --- | --- | --- | --- | --- |
| Catálogo | `cli catalogue` (módulos y capas, desde el registro) | `cli catalog` (todo, generado en `catalog/`, con `--for`) | Que `catalogue` sea un alias de `catalog --kind module,layer` o desaparezca de la ayuda; las skills nombran los dos | B |
| Métrica del playblast | `cli playblast-eval` | `cli evaluate --playblast` | Quedarse con `evaluate --playblast`; `playblast-eval` como alias no documentado | B |
| Ajuste a las siluetas | `cli camera-fit` (solo cámara, proxy CPU) | `cli key-fit` (cámara + blocking, GPU, incluye lo anterior) | `key-fit` es el camino (`run --fit key` ya es el valor por defecto); `camera-fit` queda como `--fit camera` para GPU ocupada. Que las skills lo digan así | P (skills), B |
| Planos | el motor expande `scene.json::planes` en `resolve` | `cli planes --write` los materializa en `details.groups` | Motor; `cli planes` solo como `--out` para inspeccionar (ya avisa con `--force`) | B |
| Del texto o del tono a la escena | `cli mood` (9 combinaciones fijas) | `src.grammar compose` (intención libre) y las rondas de STUDIO | Tres capas de la misma pila: mood = receta cerrada; gramática = receta abierta; STUDIO = elección. Que `cli intent` (pendiente) pueda partir de un mood, y que los moods entren en el catálogo | B, G |
| Validar | `cli validate` | `python -m src.scene validate` | Igual código; dejar `cli validate` en las skills y el otro solo en el docstring de `src/scene` | — (ya es así) |
| Métricas | `cli evaluate` | `python -m src.metrics <frames_dir> --keys ...` | El segundo es la herramienta de bajo nivel sobre un directorio; no nombrarlo en skills | — |
| Geocodificar | `src.agent.new_scene.nominatim_geocode` (1 resultado) | `src.studio.drafts.geocode_candidates` (hasta 5) | Que `new_scene` use `geocode_candidates` y `cli new` avise cuando hay más de uno plausible («¿esta Barcelona o la de Venezuela?») | B |
| Eventos | tipos del motor (`src/events.py`, 8 en el esquema) y tipos registrados (`src/event_types`, A14, validados en el mismo esquema) | recetas (`src/events_lib`, 11 presets) | Las recetas deberían convertirse en tipos registrados (A lo propone a B) para que haya una sola lista pública; `cli catalog` debe listar los tipos registrados | B |
| Capacidades de inferencia | `src/infer/capabilities/*.toml` | `src/grammar/capabilities/intent_parse.toml` | Un solo directorio o un registro que recorra los dos (I confirma cuál) | I, G |
| Geografía | `src/geography/fetch_osm.py` (OSM, Overpass, cuña) | `src/geo` (DEM, alturas, costa, calles) | Dos paquetes con nombre casi igual; que `CLAUDE.md` diga «OSM en `geography`, relieve y costa en `geo`» (hecho en P4) y a largo plazo uno solo | A, B |
| Créditos | `src/deliver/credits.py::build_credits` | `src/deliver/scene_credits.py::credits_for_scene` + `verify` buscando `<base>_credits.md` y `run.deliver` escribiendo `CREDITS.md` | Un nombre de fichero y una función; es el fallo S→A abierto | A, B |
| Lista de comandos | docstring de `src/cli.py` (solo 11) | tabla de `CLAUDE.md` y `docs/GUIA_USUARIO.md` §6 | Generar el docstring desde `discover()` (`cli --help` ya es completo); `CLAUDE.md` es la referencia; la guía enlaza | B, P |
| Siluetas sintéticas | `data/silhouettes/pack_v1/create_silhouettes.py` (original del usuario) | `src/silgen` (porta y amplía, bit a bit igual para las 36) | `src/silgen`; el original queda como procedencia | — (ya es así) |
| Looks y atmósferas | `presets/looks` (12) copian el preset entero | `presets/atmospheres` (11) y `presets/moods` | `extends` entre presets de una familia ya funciona (A, esta noche): reescribir los looks como diferencias | B |
| Puertas de entrada | CLI | MCP (mismos subcomandos por `subprocess`) y STUDIO (importa `src.agent` en proceso) | Mantener las tres; que las skills digan «CLI o su herramienta MCP equivalente» y que MCP cubra todos los subcomandos | B |

## 4. Lo que el usuario no puede pedir todavía

- Un landmark que no esté en los 40 presets ni en los presets de los 10 kits (estatua, mezquita, pagoda, estupa, obelisco claro, puente caído): huecos ya anotados por B y K.
- Una ciudad con perfil regional distinto de las 6 que existen (Barcelona, Lisboa, Madrid, Nueva York, París, Tokio); las demás salen con fachadas, alturas y farolas genéricas.
- Que los modelos locales decidan algo: sin Ollama no hay inferencia delegada.
- Oír el sonido antes de entregar desde la CLI.
- Un vídeo que pase la puerta de keys con siluetas del pack: el banco mide 0/12 con `camera-fit`; `key-fit` no está medido en el banco todavía (P2 lo mide en tres ciudades).
