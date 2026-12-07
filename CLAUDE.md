# CLAUDE.md

Generador agéntico de animaciones 3D en bucle, pensado para Instagram. Nació de *Paris, After the Collapse*
(`scenes/paris-after-collapse/`) y ahora convierte una petición en lenguaje natural más tres siluetas en un vídeo
publicable de otra ciudad cualquiera. Tú, Claude Code, orquestas; el motor es procedural (GLSL deferred, pixel art,
audio sintético) y corre en la GPU local. Plan completo: `PLAN.md`. Reparto de trabajo y canal entre agentes:
`BLOQUE_FINAL.md` (sección *Coordinación*). Estado para el usuario: `docs/ESTADO.md`. Qué se puede pedir hoy:
`docs/PRODUCTO.md`. Prosa en español; el código, en inglés.

## Reglas fijas

1. **Nada de IA generativa para imagen, vídeo ni audio.** Todo es geometría procedural, shaders y síntesis. Los
   modelos locales (`src/infer`) solo deciden o comprueban operaciones acotadas; nunca producen píxeles ni sonido.
2. **Determinismo.** Misma escena, mismo resultado, bit a bit. Toda aleatoriedad sale de `rng(cfg["seed"], id, k)`;
   nada de `random` sin semilla, de la hora ni del orden de un diccionario o de un pool de procesos.
3. **Bucle perfecto.** 450 frames a 30 fps, 15 s; el frame 449 enlaza con el 0. Todo movimiento periódico tiene un
   número entero de ciclos por bucle, y lo que no es periódico queda cubierto por `output.loop_blend_frames`.
4. **París no se rompe.** La puerta dorada (`tests/golden/paris.json`) compara París bit a bit.
   `python -m src.validation.golden check` (con `--fresh` tras tocar el motor). Si tu cambio puede mover un píxel de
   París, no lo hagas sin avisar; si no lo sabes, es que puede. Cualquier edición fuera de `NOT_ENGINE`
   (`src/pipeline/graph.py`) cambia la clave de render y deja huérfanas las cachés de AOV de todos.
5. **Regla contra el sobreajuste** (PLAN.md, sección homónima). Lo propio de un lugar es dato (`presets/`,
   `scene.json`), nunca código: en `src/` no aparece ningún nombre de ciudad, monumento o calle nuevos. El código
   nuevo solo entra si sirve, solo con parámetros, para al menos otros dos lugares o ideas distintos del que lo
   motivó. Si falta algo para una escena, es un hueco de la biblioteca: se documenta y se cierra con una pieza
   genérica. Los adaptadores por proveedor de datos (ICGC, IGN, USGS) son la única excepción.
6. **Tres siluetas obligatorias.** Sin tres PNG en blanco y negro puro (negro = lo que se lee, 9:16, `t_s`
   separados al menos 2 s y entre 1,0 y 14,0 s) no se crea la escena: se las pides al usuario (`docs/GUIA_SILUETAS.md`).
   El IoU de cada key (≥ 0,6 en su frame, ≥ 0,5 en ±0,3 s) bloquea las etapas 4 y 7. Si las keys son provisionales,
   escríbelo así en `brief.md` (`PROVISIONAL`): `cli run` pasa entonces a `--key-gate warn` y avisa en vez de parar.
7. **Barato primero y bucle cerrado con presupuesto.** Viewport antes que blocking, blocking antes que final; el
   render completo solo en la etapa 10. Cada bucle de corrección tiene máximo de iteraciones y condición de parada.
   Ojo: hoy `key-fit` y la puerta del playblast miden la silueta sobre arcilla y aprueban lo que `evaluate` rechaza
   sobre los frames finales (ensayo del 25 oct: 0,73 frente a 0,38). Antes de dar por buena una cámara, renderiza
   los 3 frames de las keys (`render --frames` + `post` + `evaluate`): cuesta 20 s.
8. **GPU.** Renders cortos (`frame`, `playblast`, `render --frames` de 1 a 5 frames, `key-fit`) sí; renders completos
   (`--allow-full`) y modelos de inferencia, avisando antes. La GPU la comparten otras sesiones: si `run` dice que se
   saltó `key-fit` por GPU ocupada, repite más tarde, no sigas sin ajuste.
9. **Cada decisión queda en `brief.md`** de la escena, con el porqué (`apply`, `layout`, `mood` y `key-fit` lo hacen solos).

## Dónde está cada cosa

| Qué | Dónde |
| --- | --- |
| Puertas de entrada | CLI `python -m src.cli` (`src/cli.py`; subcomandos del agente en `src/agent/commands`); MCP `python -m src.mcp pipeline\|catalog` (los mismos subcomandos); web `python -m src.studio` (`docs/STUDIO.md`) |
| Escena (datos) | `scenes/<slug>/`: `scene.json`, `brief.md`, `keys/`, `translations.json`, `data/`, `cache/`, `previews/`, `renders/`, `evaluations/`, `patches/`, `output/`, `versions/` |
| Esquema y resolución de la escena | `src/scene/schema.py`, `src/scene/resolve.py` (planos → detalles, `extends`), `src/scene/keys.py` |
| Grafo de tareas, claves de etapa, manifiesto | `src/pipeline/graph.py` (`NOT_ENGINE`), `src/pipeline/run.py`; arcilla con mapa de clases `src/pipeline/classes.py`, proxies `src/pipeline/proxies.py` |
| Previews (frame, playblast) y máscaras | `src/pipeline/preview.py`, `src/pipeline/masks.py` |
| Capas (registro y contrato) | `src/layers/__init__.py`, `src/layers/builtin.py`; cada sistema en su paquete (`src/fire`, `src/smoke`, `src/crowds`, `src/armour`, `src/drones`, `src/dieselpunk`, `src/weather`, `src/horizon`, `src/press`, `src/rave`); capas de biblioteca en `src/layers/library/<nombre>/` (`details`, `people`, y los plugin `dust_motes` FX 100, `paper_drift` FX 101, `bird_flock` FX 102, `cable_sparks` FX 103–104; FX 105–199 libres; reglas en `src/layers/library/README.md`) |
| Notas de integración de cada capa | `src/<capa>/INTEGRATION.md` (dieselpunk, horizon, press, rave, weather) |
| Biblioteca de variedad | detalles `src/details` + `presets/details` (41); personas `src/people` + `presets/people` (36); recetas de evento `src/events_lib` + `presets/events` (11); atmósferas `presets/atmospheres`; recetas de plano `src/planes_lib` + `presets/planes` (18); daño `presets/damage` (8); cámaras `presets/cameras` (10); moods `presets/moods` (9). Manual con las cifras comprobadas: `docs/BIBLIOTECA.md`; planos: `docs/PLANOS.md`; formas que ningún generador sabe dibujar (pagoda, estupa, mezquita con minaretes, estatua, teleférico): `docs/HUECOS_BIBLIOTECA.md` |
| Kits recursivos (catedral, bloque brutalista, planta industrial, torre, campo de ruinas, torre escalonada, barco, noria, molino, tramo de puente) | `src/kits`, `presets/kits`; `docs/GRAMATICA_KITS.md`. Landmark `{"type": "kit", "preset": "<kit>/<preset>"}`; grupo de detalles `"generator": "kit:<kit>"` |
| Efectos sobre edificios y escena | `scene.json::effects`; runtime `src/rendering/effects_runtime.py` (contrato en su docstring); tipos en `src/effects/<tipo>/` (`tremor`, `collapse`) |
| Línea de tiempo y eventos | `src/timeline.py`, `src/events.py` (tipos del motor), `src/event_types/` (tipos registrados, p. ej. `building_collapse`, que se expanden en efectos) |
| Gramática (texto → intención → parche) | `src/grammar` (`python -m src.grammar parse\|validate\|compose`), `presets/grammar`, `docs/GRAMATICA.md`, `docs/LEXICO.md`; memoria de gusto `src/taste` |
| Siluetas | contrato `src/scene/keys.py`; preparar `python -m src.keys_prep`; descomponer y ajustar `src/keyfit` (`cli key-fit`); pack de prueba `data/silhouettes/pack_v1` y generador `python -m src.silgen` (`propose_keys`); banco `python -m src.silbench`; `docs/SILUETAS.md`, `docs/GUIA_SILUETAS.md` |
| Módulos intercambiables (rigs de cámara, relieve) | `src/modules.py`, `src/core/camera_rigs.py` (`python -m src.cli catalogue`) |
| Render, shaders, compositor | `src/render_frame.py`, `src/rendering`, `src/shaders`, `src/compositor` (`pixel_art.style`: `pixel`, `smooth`, `mono`, `halftone`; `pixel_art.palette`) |
| Geografía y relieve | OSM y cuña: `src/geography/fetch_osm.py`; relieve, costa, alturas y calles: `src/geo` |
| Generadores de landmark | `src/procgen` (`spire_cluster`, `lattice_tower`, `dome`, `bridge`, `fountain`) + `presets/landmarks` (43) |
| Presets de escena | `presets/regions` (6 ciudades + `generic`, que `cli new` aplica solo si no pasas `--region`), `presets/looks` (12), `presets/deliver`, `presets/scene_templates/default.json` |
| Métricas y evaluación | `src/metrics` (`cli evaluate` las usa; `python -m src.metrics` es la herramienta de bajo nivel) |
| Texto y traducciones | `src/typography`, `scenes/<slug>/translations.json` |
| Audio | `src/audio` (`python -m src.audio.analyze`); los efectos y los eventos declaran su sonido |
| Entrega, créditos, QC | `src/deliver`, `src/validation/encode.py`, `src/validation/verify.py` |
| Inferencia delegada | `src/infer` (`python -m src.infer capabilities\|run\|report\|eval`), `config/infer/models.lock.json`, `docs/INFER.md`. Necesita Ollama instalado; sin él todo cae al camino determinista |
| Puerta dorada de París | `src/validation/golden.py`, `tests/golden/README.md` |
| Medidas del sistema | `docs/ENSAYO_2026-10-25.md` + `scripts/producto/ensayo.py` (ensayo repetible en 3 ciudades), `docs/PRESUPUESTO.md`, `docs/PRUEBA_CIEGA.md` (10 ciudades a ciegas: 0 vídeos válidos por `cli run` con keys provisionales) |

Una escena se elige con el argumento `slug` de cada comando, con `$SCENE` o, si no, `paris-after-collapse`.

## Comandos

`cli` es `python -m src.cli` (`cli --help` lista todos). El `slug` es opcional en todos (si falta: `$SCENE`, y si no
`paris-after-collapse`). Los del motor: `status`, `validate`, `catalogue` (módulos y capas), `frame`, `playblast`,
`render`, `post`, `deliver`, `version`, `clean`. Los del agente (`src/agent/commands`):

- `cli new <slug> --keys k1.png,k2.png,k3.png [--times t1,t2,t3] [--place "Lugar" | --latlon lat,lon] [--brief "texto"] [--region id] [--look id] [--landmark tipo/preset] [--mood nombre] [--no-layout]`:
  crea la escena desde la plantilla, geocodifica, busca agua, elige la cadena DEM, elige el héroe (catálogo, o la
  huella OSM extruida si nada pasa de 0,25) y aplica el mood. Sin `--times` propone unos. **Comprueba el héroe que
  eligió** (`brief.md`, línea «Subject»): el catálogo se equivoca si el brief no coincide con el nombre del preset.
- `cli fetch <slug> [--force] [--json]`: extracto OSM y DEM, con caché por escena e idempotente. Overpass tarda 3–4
  min; si los tres espejos fallan, tarda 23 min en rendirse: si otra escena tiene el mismo origen y cuña, copia su
  `data/*.json` antes de `fetch`.
- `cli layout <slug> [--write | --out patch.json] [--refine [--render] [--rounds N] [--max-seconds S]] [--proportions f.json]`:
  rellena los bloques de **todas** las capas desde el lugar, la cámara y el landmark (40–80 s); solo cuentan las de
  `scene.json::layers`. `--refine --render` comprueba con arcilla.
- `cli key-fit <slug> [--write] [--n N] [--evals N] [--max-renders N] [--seed S] [--dry] [--out f] [--json]`: **el paso de
  ajuste por defecto**. Descompone cada key en manchas, asigna cada mancha a un elemento de la biblioteca por su huella
  (`src/keyfit/footprints.py`) y optimiza con CMA-ES la cámara y los grupos de detalle sobre mapas de clases de arcilla.
  El parche que devuelve lleva `camera` y `details.groups` (con `at_s`); el informe trae el IoU por key y, para la que no
  llega a 0,6, el bloque **`no alcanzable`** (qué mancha no se cubre, cuánto dibuja la escena fuera de la key y la
  alternativa más cercana: otro héroe, añadir un elemento o pedir otra silueta). `--n 3` da tres soluciones distintas para
  la puerta ★; `--dry` solo descompone y asigna (sin GPU). Códigos de salida: 2 = GPU ocupada (no corrió), 3 = `--write`
  se negó porque el parche empeora la puntuación. Cifras medidas: en el piloto con keys provisionales, IoU de render medio
  0,503 → 0,647 (197 evaluaciones, 600 renders, ~41 s); `camera-fit` daba 0,503 → 0,572.
  `cli camera-fit <slug> [--n N] [--render] [--budget N] [--json]` se conserva por compatibilidad (solo cámara, objetivo
  proxy en CPU): úsalo cuando la GPU está ocupada o con `cli run --fit camera`.
- `cli mood <slug> <nombre> [--write] [--seed N] [--density d]`; `cli mood --list`: look + atmósfera + daño + cámara +
  recetas de plano + eventos en un parche. Es el arranque más completo que existe; también `cli new … --mood`.
- `cli planes <slug> [--out f] [--write] [--apply-look] [--apply-events] [--no-apply-atmosphere] [--park-planes] [--force]`:
  enseña cómo se expanden las recetas de `scene.json::planes` (el motor ya lo hace solo; esto es la vista previa y el
  respaldo, y avisa cuando el motor ya expande).
- `cli evaluate <slug> [--playblast] [--keys-only] [--list-frames] [--verify-suggestions] [--distinction] [--json]`:
  hallazgos localizados con parche sugerido, hoja de siluetas con IoU, hoja A/B con la versión anterior.
- `cli plan-change <slug> patch.json` → `cli apply <slug> patch.json`: coste de un parche, y aplicarlo (valida y anota).
- `cli versions <slug> [--compare vA vB] [--no-sheets] [--json]`: lista las versiones inmutables o compara dos (resumen y
  hoja A/B); `cli run` crea una al entregar.
- `cli catalog [--for "texto"] [--kind k] [--top N] [--json]`: 209 fichas de 12 clases (`module`, `layer`, `region`,
  `landmark`, `look`, `deliver`, `scene`, y las familias de la biblioteca: `detail` 41, `people` 36, `event` 11,
  `atmosphere` 10, `plane` 18). No indexa moods, daño, cámaras, kits ni efectos todavía: para esos, `ls presets/<carpeta>`
  o `cli mood --list`. `--for` entiende sinónimos (`presets/catalog_synonyms.json`) y lo dice cuando aproxima.
- `cli run <slug> [--until validate|fetch|playblast|render|post|evaluate|deliver] [--frames 0,10,20-24] [--fit key|camera|none] [--key-gate error|warn|off] [--allow-full] [--no-version]`:
  la cadena cacheada hasta la etapa pedida (por defecto `evaluate`): validate → fetch → **fit** (`--fit key`, por
  defecto: `cli key-fit`, una vez por estado de la escena; `camera` = `cli camera-fit`; `none` lo salta) → playblast con su puerta → render → post → evaluate con su puerta → deliver (crea una
  versión). Se detiene en la primera puerta que falla y sugiere un parche. **Se niega a renderizar más de 30 frames**
  sin `--allow-full`, que solo se pasa si el usuario lo ha aprobado; con `--frames` se acota. `--key-gate error|warn|off`
  decide qué hace la puerta de las siluetas (por defecto `error`, y `warn` solo si `brief.md` marca las keys como
  `PROVISIONAL`); con `warn` la cadena sigue y el IoU bajo queda como aviso. Si un `plan-change` sugerido falla, `run`
  lo cuenta y se detiene en la puerta sin traceback. Sus estimaciones usan `s_per_frame` del manifiesto o, sin él,
  render 0,20 s/frame y post 0,45 s/frame (calibrado el 25 oct; un completo ronda los 640 s).

Una petición de cambio siempre pasa por `plan-change` antes de `apply`. Un cambio de look es `post` + `deliver`; de
cámara o capa, `render` + `post` + `deliver`; `status` dice qué está caducado. Los frames de una key son
`round(t_s * 30)`. Tiempos medidos (`docs/PRESUPUESTO.md`): primera arcilla en 2–5 min; evaluar 5 frames en 6–8 min;
render completo 1–6 min, post 3–6, evaluate 2–4, entrega 4–8.

## La escena como datos (`scene.json`)

Todo lo propio de un lugar o de una idea va aquí, nunca en `src/`. Las referencias se resuelven en
`src/scene/resolve.py`.

- **`extends`**: capas de presets, de más débil a más fuerte; gana el propio `scene.json`: `looks/<id>` (a la raíz:
  `grading`, `pixel_art`...), `regions/<id>` (a `region`) y `deliver/<id>` (a `deliver`). Un preset puede heredar de
  otro de su familia con su propio `extends`.
- **Cámara**: `camera.look_at` es `{"landmark": id, "z_m": h}` (o `{"xy": [x, y]}`); `camera.from` es
  `{"bearing_deg", "distance_m"}`; `camera.height_m` sobre el suelo; `camera.rig` es un módulo `camera.rig`
  (`orbit_pivot`, `circle`, `move`, `descend`, `crane`, `orbit`, `dolly`, `spline`; `cli catalogue` los describe) y
  los presets de `presets/cameras` los rellenan. Una órbita grande sale de la cuña OSM: amplía `geo.half_angle_deg`.
- **Peticiones `{"place": {...}}`**: en vez de coordenadas, un criterio (`band`, `x`, `dark`, `on`, `far_from`,
  `distance_m`, `radius_m`, `text`); el solver (`src/core/placement.py`) elige el punto proyectando todo el bucle.
- **`landmarks`**: `{"id", "type", "preset", "params", "material", "yaw_deg", "at", "role", "replaces_osm"}`. `type`
  es `eiffel`, `osm_extrude`, un generador de `src/procgen` o `kit` (`preset` = `<kit>/<preset>`). El id `hero` ya vale
  (los buffers del motor llevan el espacio de nombres `landmark_<id>`). Un `osm_extrude` sin `height_m` se extruye a 30 m y
  el motor avisa: si el héroe es una catedral o una cúpula, ponle `height_m` o cámbialo por un tipo procedural (`dome`,
  `kit:cathedral`); `cli new` todavía no lo hace solo.
- **`keys`**: `[{"id", "t_s", "image", "note", "polarity": "figure"|"void"}]`.
- **`planes`**: una receta por banda (`extreme_foreground`, `foreground`, `midground`, `background`, `far`,
  `atmosphere`) con `seed` y `density`; el motor las expande en `details`, `people` y atmósfera. `docs/PLANOS.md`.
- **`details`** (grupos con `generator`/`preset`, también `kit:<n>`), **`people.groups`** (`kind`, `preset`, `count`,
  `region` o forma dispersa), **`city_style.damage`** (`collapsed_share`, `lost_floors_share`, `gutted_share`...).
- **`timeline`**: eventos `{"id", "type", "t_s", ...}` con los tipos del motor (`flash`, `flare`, `blackout_wave`,
  `landmark_lights_fail`, `explosion`, `teargas_volley`, `police_charges`, `molotov_throws`) o los registrados en
  `src/event_types` (`building_collapse`...). Las recetas de `presets/events` se expanden a estos tipos
  (`python -m src.events_lib expand`). Anclar a una key: `"t_s": {"event": "k2"}`.
- **`effects`**: `[{"id", "use", "target": {landmark|region|buildings|screen}, "window": {t_s, dur_s | at_event, plus_s},
  "envelope": linear|ramp_hold|decay|pulse|stutter|hold, "params", "seed", "persist"}]`. Cada efecto puede emitir
  eventos, luces, golpes de cámara y sonido.
- **`pixel_art`**: `style` = `{"kind": pixel|smooth|mono|halftone, "levels", "black", "white", …}` y `palette` (`ramps`, `tint`); **`grading`**,
  **`atmosphere`**, **`smoke`**, **`fires`**, **`text`** (`bake: false` por defecto: el texto se añade en la entrega,
  por idioma; `cli frame` no lo pinta).

## Las 11 etapas

Una skill por etapa en `.claude/skills/`. No se sube de etapa sin cumplir el criterio. Solo preguntas al usuario en
las puertas ★ o ante una decisión sin vuelta atrás. `cli run` encadena 2, 3 (fit), 4 (puerta del playblast), 7
(puerta de `evaluate`), 10 y 11; las skills dicen qué hacer entre medias.

| # | Etapa | Skill | Comando | Criterio para seguir |
| --- | --- | --- | --- | --- |
| 1 | Brief ★ | `new-scene` | `cli catalog --for`, `cli mood --list`, `cli new … --mood` | Las 3 siluetas pasan el contrato; héroe y mood confirmados por el usuario en una pregunta |
| 2 | Lugar | `new-scene` | `cli fetch`, `cli layout --write`, `cli validate` | OSM con edificios en la cuña; relieve, agua y landmark correctos |
| 3 | Cámara | `place-and-camera` | `cli frame --stage viewport`, `cli key-fit --n 3`, `cli playblast` | Landmark entero en cuadro todo el bucle; horizonte en el tercio superior; playblast aprobado |
| 4 | Blocking ★ | `place-and-camera` | `cli frame --stage blocking`, `cli render --frames k1,k2,k3` + `post` + `evaluate` | IoU de cada key ≥ 0,6 **en los frames finales**; el usuario elige entre 2 o 3 encuadres |
| 5 | Capas | `layout-layers` | `cli layout`, `scene.json::layers`, `planes`, parches, `cli frame --stage blocking` | Capas en cuadro, fuera del texto, sin solapes; presupuesto de luces |
| 6 | Timeline | `timeline-and-text` | parches sobre `timeline` y `effects` (`plan-change` / `apply`), `cli playblast`, `cli evaluate --playblast` | Ningún evento cruza la costura salvo a propósito; cada evento se percibe |
| 7 | Look | `look-dev` | `cli mood`, parches sobre `grading`/`pixel_art`/`atmosphere`, `cli post --frames`, `cli evaluate` | IoU de las keys ≥ 0,6 (≥ 0,5 en ±0,3 s); sin hallazgos altos; oscuros ≥ 0,8 |
| 8 | Texto | `timeline-and-text` | `scene.json::text`, `translations.json`, `cli evaluate` (solape texto–silueta) | Dentro de zonas seguras; no tapa el héroe; solape con el negro ≤ 5 % |
| 9 | Sonido | `soundtrack` | `cli deliver` (genera el audio), `python -m src.audio.analyze --wav` | −16 LUFS ±1, true peak ≤ −1 dBTP, costura limpia |
| 10 | Render | `deliver` | `cli run --until post --allow-full` (con permiso) | Ningún frame falla; bucle 449→0 sin salto |
| 11 | Entrega ★ | `deliver` | `cli run --until deliver`, `cli versions` | `verify` pasa y ffprobe valida el perfil; el usuario ve contact sheet, preview y hallazgos abiertos |

Cuando falta una pieza, usa la skill `new-layer`: primero mira si un kit, un efecto, un tipo de evento registrado o
una receta lo cubre; una capa nueva es el último recurso, y su primera comprobación es la regla contra el sobreajuste.

## Tests

`PYTHONPATH= python -m pytest -q tests/<carpeta>` (con el `.venv` del proyecto). 2.589 tests; la suite entera tarda
más de 25 min con la máquina compartida, así que lanza la carpeta de lo que tocas (`tests/agent`, `tests/infer`,
`tests/grammar`, `tests/kits`, `tests/silgen`...). Los tests de capas, esquema y claves de etapa no usan GPU.
`PAC_SMOKE=1 pytest tests/test_cities_smoke.py` monta cuatro ciudades con red y GPU. Hay 3 fallos antiguos en
`tests/test_pipeline.py` (ver `tests/golden/README.md`); no son tuyos.
