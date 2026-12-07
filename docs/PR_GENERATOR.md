# PR: `generator` → base (borrador, no abierto)

Para quién: el dueño del proyecto, que revisará el PR y conoce los objetivos pero no cada fase. Es un borrador: el PR **no se ha abierto** ni se ha hecho push. Lo mantiene la sesión B; la última revisión es del cierre de B (4.4 de `INSTRUCCIONES_B.md`), 25 de octubre de 2026, sobre `generator` en `9c6ba54`.

Qué está verificado y qué no: cada cifra de este documento sale de un comando ejecutado el 25 oct (`--help` de la CLI, los registros de la biblioteca, `git`, los tests de documentación), de un archivo leído, o lleva escrito de dónde viene (otra sesión, *Coordinación*, un commit). Lo que no he podido repetir lo digo en la sección 7.

Nota sobre la rama base: el repositorio local no tiene `main`, solo `master`. Los rangos usan `master..generator`: 399 commits (241 con `--first-parent`), 1.237 archivos, +101.761 / −1.784 líneas (`git diff --shortstat master generator`). Si el remoto llama a la base `main`, hay que confirmar que es la misma historia antes de abrir el PR; no hay remoto consultado. **La base la decide el usuario** (sección 6). Estas cifras cambian cada vez que otra sesión fusiona en `generator`.

## 1. Resumen

1. Convierte el repositorio de una animación de París en un **generador**: el usuario da un texto y tres siluetas en blanco y negro, y el sistema produce el vídeo en bucle de otra ciudad con solo datos (escena, presets, parches), sin programar para esa petición.
2. París es una escena más (`scenes/paris-after-collapse/`); ni el motor ni las capas llevan nombres ni valores de París por defecto. `scene.json` v2 con validación, `extends`, relieve real, mar desde la costa y landmarks como datos.
3. **Capa agente completa** (`cli new` → `layout` → `fetch` → `key-fit` → `run`, más `evaluate`, `plan-change`/`apply`, `versions`, `mood`, `planes`, `catalog`), servidores MCP y guías para el usuario y para los agentes.
4. **Las siluetas mandan** (línea nueva de esta tanda): `cli key-fit` descompone cada silueta, asigna cada mancha a un elemento de la biblioteca y optimiza cámara y colocación sobre mapas de clases de arcilla. Es el paso de ajuste por defecto de `cli run`. En el piloto, el IoU medio de render pasó de 0,503 a 0,647 (el ajuste solo de cámara llegaba a 0,572).
5. **Biblioteca de variedad** con diseño por planos: 10 generadores de detalle (41 presets), 12 tipos de personas (36 presets), 11 recetas de evento, 10 atmósferas, 12 looks, 18 recetas de plano, 8 niveles de daño, 10 movimientos de cámara, 9 moods y 4 capas plugin; una métrica de distinción en `evaluate` mide que dos escenas no se parezcan.
6. **Prueba a ciegas de 10 ciudades**: documentada, con un resultado que hay que leer con honestidad: ninguna produjo un vídeo válido con `cli run` (keys provisionales idénticas, la puerta de siluetas para en todas). Se arreglaron los fallos de B; se está repitiendo con `key-fit` por defecto (sección 4, condición 2).
7. **Estado de la definición de hecho** (sección 4, ocho condiciones): dos hechas (la documentación, y el test de humo, este sin repetir sobre este `generator`), cuatro parciales, una sin verificar por B (París bit a bit, de A) y una que necesita al usuario (keys reales). Ningún vídeo ha pasado todavía la puerta de las siluetas con keys reales.

## 2. Cambios por área

Las fases son las de `PLAN.md` (0–7). Los hashes salen de `git log --first-parent master..generator`.

### Fases

| Fase | Qué entrega | Commits / merges verificables |
| --- | --- | --- |
| 0 Puerta dorada | Referencias de frames y hash del wav de París | `7fb0579`, `1de9a14`; `tests/golden/paris.json`, `src/validation/golden.py` |
| 1 Escena como dato | París se mueve a `scenes/paris-after-collapse/`; geografía desde `scene.json::place`; `--scene` en todos los puntos de entrada | `6e216d7`, `a5339bf`; paquetes Codex C1–C9 en `5afef51` |
| 2 Registro y esquema | Registro de capas y de módulos, timeline declarativa, `scene.json` v2 y contrato de tres siluetas | `271237b`, `379c3c6`, `e9662d4`, `c04fa32`; `src/modules.py`, `src/timeline.py`, `src/scene/` |
| 3 Caché y CLI | Caché de AOV, grafo de tareas por hash, manifiesto, versiones, playblast, `src/cli.py` | `c28d77a` |
| 4 Datos y perfiles | Perfiles regionales, relieve, mar, alturas, créditos | `0a68b65`, `b256ac5`, `b814c89`, `c48d445`, `ae91b05` y los merges `t3/t1`…`t3/t13` (`6608190`…`55b7fcd`) |
| 5 Procgen y capas sin París | Landmarks, solver de colocación, capas sin valores de París, `extends`, relieve `dem`, mar | `7963e37`, `7e46e5c`, `94bfd63`, `efe13ca`, `b732fe9`, `d96f4bd`, `4e1fc13`, `ea105e0`, `d3df8d2`, `3316394`, `cf8e22a`, `b2c7a0c`, `4bd3e82` |
| 6 Agente local | `cli new/layout/fetch/run/evaluate/...`, catálogo, MCP, skills, inferencia delegada | merges `b/b1`…`b/b18` y `b/bl1`…`b/bl5` |
| 7 Piloto Barcelona | Escena creada, OSM, DEM, frames, playblast y 4 rondas de `run --until evaluate`; **sin entrega** | `9579c4c`; ver sección 4 |
| 8 Silueta → blocking y biblioteca (esta tanda) | `key-fit` (K0 huellas, K1 descomponer/asignar/optimizar), biblioteca C1–C7, moods, `cli planes`, prueba a ciegas, arreglos | ramas `b/k0`, `b/k1a`, `b/k1b`, `b/c6`, `b/c7`, `b/c10`, `b/moods`, `b/planes`, `b/blind`, `b/blind-fixes`, `b/studio-grammar`, todas fusionadas en `generator` |

Los bloques de trabajo se coordinan en `BLOQUE_FINAL.md` (A = motor, B = agente) y `BLOQUE_B2.md`; la tabla de estado de B está en el segundo. El `generator` incluye además el trabajo de otras sesiones en sus propias carpetas, que **este borrador no revisa línea a línea**: STUDIO (`src/studio/`, `web/`, `docs/STUDIO.md`), GRAMÁTICA (`src/grammar/`, `src/kits/`, `src/taste/`, `docs/GRAMATICA.md`), INFER (`src/infer/`, `docs/INFER.md`), EFECTOS (`src/effects/`), SILUETAS (`src/silgen/`, `src/silbench/`, `docs/SILUETAS.md`) y PRODUCTOR (`docs/PRODUCTO.md`, `docs/ESTADO.md`, `docs/PRESUPUESTO.md`).

### Motor (bloque A; mapeo aproximado, sin verificación línea a línea)

- Solver de colocación `{"place": {...}}` con oclusión, `at_s`, `see_height_m` y `clear_focus`: `src/core/placement.py` (también `project`, `unproject`, `scatter`).
- Capas sin datos de París por defecto: `src/layers/builtin.py`, `src/crowds/flow.py` y las capas de aire y suelo. Capas plugin descubiertas solas en `src/layers/library/`.
- Relieve `dem` y mar desde la costa; landmarks procedurales y de tipo `kit`; `camera.look_at` / `camera.from` / `offset_xy_m`; rigs de cámara (`src/core/camera_rigs.py`); rejillas derivadas; texto desde `translations.json`; estilo de ciudad y daño desde datos; atmósfera por capas (`src/rendering/atmosphere_stack.py`); personas de la biblioteca (`src/crowds/library_people.py`); tipos de evento registrados (`src/event_types/`); runtime de efectos (`src/rendering/effects_runtime.py`, `src/effects/`); estilos de render `pixel`, `smooth`, `mono`, `halftone` y paleta por look.
- Arcilla con mapa de clases y proxies de blocking para `key-fit`: `src/pipeline/classes.py`, `src/pipeline/proxies.py`; generador de pares sintéticos: `src/pipeline/synth_data.py`.
- Máscaras de foco y texto: `src/pipeline/` (`0d577c8`).

### Agente y CLI (bloque B; `src/agent/`, `src/agent/commands/`, `src/cli.py`)

Comandos reales, de `python -m src.cli --help` (25 oct): `status`, `validate`, `catalogue`, `frame`, `playblast`, `render`, `post`, `deliver`, `version`, `clean` (motor) y `apply`, `camera-fit`, `catalog`, `evaluate`, `fetch`, `key-fit`, `layout`, `mood`, `new`, `plan-change`, `planes`, `playblast-eval`, `run`, `versions` (agente).

- `cli new` (`src/agent/new_scene.py`): escena desde texto, lugar y tres siluetas; elige región, cadena de relieve, héroe del catálogo (o la huella OSM extruida) y `--mood`; aplica la región `generic` si no se pasa `--region`.
- `cli layout` y `--refine` (`src/agent/layout.py`, `src/agent/suggest.py`), `cli fetch` y `cli run` (`src/agent/runner.py`), `cli evaluate` (`src/agent/evaluate.py`), `cli playblast-eval` (`src/agent/playblast_eval.py`), `cli camera-fit` (`src/agent/camera_fit.py`), `cli plan-change` / `cli apply` (`src/agent/patch.py`), `cli versions` (`src/agent/versions.py`), `cli mood` (`src/agent/mood.py`), `cli planes` (`src/agent/planes_cmd.py`).
- Etapas de `cli run`: `validate`, `fetch`, `playblast`, `render`, `post`, `evaluate`, `deliver`; entre `fetch` y `playblast`, el ajuste `--fit key|camera|none` (por defecto `key`). `--key-gate error|warn|off`: `warn` automático cuando `brief.md` marca las keys como `PROVISIONAL`. Se niega a renderizar más de 30 frames sin `--allow-full`; al entregar crea una versión (`--no-version` lo evita).
- Inferencia delegada (`scene_patch`, Ollama): `src/infer/` (`22dcff9`). Recomendado `qwen3.5:9b` sin razonamiento: 14/14 válidos, 13/14 exactos (cifras de `BLOQUE_B2.md`, medidas cuando había pesos). Comprobado el 25 oct a las 21:50: los pesos de `qwen3.5:9b`, `qwen3.5:4b` y `gpt-oss:20b` están en `~/.ollama/models` (23 GB) y el binario en `~/.local/ollama`, pero este no está en el `PATH` (hay que arrancarlo con su ruta completa). Un informe anterior decía que `~/.ollama` estaba vacío; era un error.
- Catálogo y MCP: `src/catalog/search.py`, `src/mcp/pipeline.py`, `src/mcp/catalog.py`. Con este cierre el servidor `pipeline` ofrece también `key_fit`, `camera_fit`, `mood`, `planes` y `versions`, y `new`, `run` y `evaluate` aceptan los flags nuevos (`--mood`, `--landmark`, `--fit`, `--key-gate`, `--keys-only`...). `tests/mcp` comprueba cada flag contra el `argparse` real.
- Skills y manual del agente: `CLAUDE.md`, `.claude/skills/` (ocho skills). `tests/agent/test_skills.py` comprueba que cada comando, flag y ruta citados existen.
- API pública para otras sesiones (`src/agent/public_api.md`, `tests/agent/test_public_api.py`): métrica de distinción, huellas de silueta, `geocode_candidates`, `camera-fit --n --json`, `alternatives` en `evaluate --json`.

### Key-fit: las siluetas mandan (K0 / K1)

- **K0, huellas** (`src/keyfit/footprints.py`, datos en `presets/footprints/`): qué forma de pantalla puede producir cada elemento de la biblioteca (proporción, apoyo en suelo o cielo, tamaño en px de arte por distancia, opacidad sólida/humo/dispersa). 136 elementos verificados con el registro: 43 landmarks, 41 detalles, 36 tipos de persona, 11 eventos y 5 FX. La geometría se deriva de los generadores; lo que no se puede derivar (etiquetas, distancias plausibles) es dato. Límite: las distancias son convenciones por familia, no medidas.
- **K1a, descomponer** (`src/keyfit/decompose.py`): componentes conexas de cada key, clasificadas por forma y posición (torre, masa baja, grupo de torres sobre masa, columna de humo, banda del horizonte, anillo, puntos sueltos) y su relación con el horizonte y con el texto.
- **K1b, `cli key-fit`** (`src/keyfit/assign.py`, `fit.py`, `report.py`, `engine.py`): asigna cada mancha a un elemento (el landmark es la torre que mejor encaja con su huella; el resto va por huella, etiquetas del brief y clase de proxy), propone un blocking con proxies de arcilla y optimiza con CMA-ES la cámara y los proxies sobre los mapas de clases de las tres keys a la vez. El parche lleva `camera` y `details.groups` con `at_s`; el informe trae el IoU por key y, para la que no llega a 0,6, el bloque **`no alcanzable`** (manchas sin cubrir, cuánto dibuja la escena fuera de la key, alternativa más cercana y sugerencias). Salidas: código 2 si la GPU está ocupada, 3 si `--write` empeora la puntuación.
- **Números reales (K0/K1)**: sobre una copia del piloto con keys provisionales, IoU de render medio **0,503 → 0,647** con `key-fit` (197 evaluaciones, 600 renders, unos 41 s, reproducible; ninguna key bajo 0,6) frente a **0,503 → 0,572** con `camera-fit --render` (27 frames reales). Fuente: commit `72da170` y *Coordinación* (B→A de K1b); **no repetido hoy** (la máquina está cargada y la GPU compartida).
- **Límite que importa**: el IoU de `key-fit` se mide sobre arcilla y es el más optimista de tres medidas distintas. En el ensayo de PRODUCTOR, con las mismas keys: `key-fit` 0,73–0,80, puerta del playblast 0,57–0,77 y frames finales de `evaluate` 0,38–0,52 (`docs/ENSAYO_2026-10-25.md`, `docs/ESTADO.md`). Manda la tercera. Unificar la definición de máscara es una petición abierta a B (sección 8).
- **K2** (modelo de visión local, `silhouette_read`): en curso en la rama `b/k2`, **no fusionado**. **K3** (modelo propio): los datos existen (30.000 pares en `~/.cache/pac/keyfit/silgen_v1`, de la sesión SILUETAS, `docs/SILUETAS_DATOS_K3.md`) pero no hay modelo entrenado ni activado. El banco `python -m src.silbench` solo tiene la línea base de `camera-fit` (`docs/SILUETAS_BENCH.md`: 0/12 keys ≥ 0,6, IoU medio 0,14, con alzados de skyline que ningún landmark alcanza); `key-fit` no se ha medido aún en el banco.

### Biblioteca de variedad, planos, moods y capas plugin (C1–C7)

Cifras comprobadas el 25 oct ejecutando los registros (`src.details.discover()`, `src.people.discover()`, `src.events_lib.names()`, `src.planes_lib.list_recipes()`, `cli catalog --json`) y fijadas por `tests/agent/test_library_docs.py` contra `docs/BIBLIOTECA.md`:

| Pieza | Cuántas | Dónde |
| --- | --- | --- |
| Generadores de detalle | 10 generadores, 41 presets | `src/details/`, `presets/details/` |
| Tipos de personas | 12 tipos, 36 presets | `src/people/`, `presets/people/` |
| Recetas de evento | 11 | `src/events_lib/`, `presets/events/` |
| Atmósferas | 10 (más un archivo de pruebas que no cuenta) | `presets/atmospheres/` |
| Looks | 12 | `presets/looks/` |
| Recetas de plano | 18 (4 xfg, 4 fg, 4 mid, 3 bg, 3 far) | `src/planes_lib/`, `presets/planes/` |
| Presets de landmark | 5 generadores, 43 presets | `presets/landmarks/` |
| Kits recursivos | 10 kits, 43 variantes (sesión GRAMÁTICA) | `src/kits/`, `presets/kits/` |
| Niveles de daño | 8 | `presets/damage/` |
| Movimientos de cámara | 10 | `presets/cameras/` |
| Moods | 9 | `src/agent/mood.py`, `presets/moods/` |
| Capas plugin | 4 (`dust_motes` FX 100, `paper_drift` 101, `bird_flock` 102, `cable_sparks` 103–104) | `src/layers/library/` |
| Fichas del catálogo | 209 en 12 clases | `cli catalog --json` |

- **Planos** (`docs/PLANOS.md`): `scene.json::planes` define cinco bandas de profundidad más la atmósfera; el motor las expande con las recetas (`cli planes` es el respaldo y detecta ese caso). El mood ya pone una receta por plano. El catálogo indexa detalles, personas, eventos, atmósferas y planos; **no** indexa todavía moods, daño, cámaras, kits ni efectos.
- **Moods** (`cli mood --list`, `cli new --mood`): look + atmósfera + daño + cámara + recetas de plano + eventos en un solo parche. Límite conocido: el compositor ya admite paleta por look, pero los 12 looks y los 9 moods todavía no la usan, así que `blue_blackout` puede salir ámbar (sección 8).
- **Métrica de distinción (C10)** (`src/metrics/distinction.py`, integrada en `cli evaluate --distinction`): compara una escena con las demás de `scenes/` y levanta como mucho un hallazgo medio. Umbral 0,12, calibrado entre re-grades suaves (hasta 0,11) y el par distinto más cercano (0,17). **Es una primera calibración**, con París como único render real.
- **Huecos conocidos** (`docs/HUECOS_BIBLIOTECA.md`): pagoda, estupa, mezquita con minaretes, estatua sobre pedestal, rascacielos agrupados, teleférico; cada uno con parámetros propuestos y tres presets que debe servir (los kits de GRAMÁTICA cubren ya `tiered_tower`, `ship`, `wheel`, `windmill` y `bridge_span`, según *Coordinación*).
- **Estimaciones calibradas** (`src/agent/patch.py`, `src/agent/runner.py`): tras la prueba a ciegas, el render se estima a 0,20 s/frame (rango observado 0,129–0,334 en 11 manifiestos), el post a 0,45 s/frame y los bucles a 0,19 s/frame; un completo ronda los 640 s en vez de los 2.452 s que prometía antes (sobrestimaba ×40). Con manifiesto, usa su `s_per_frame`.

### Resto del agente (sin cambios respecto al borrador anterior)

- **Procgen** (`src/procgen/`): fuentes, torres de celosía, cúpulas, puentes, agujas, manzanas de cuadrícula; estilos como datos (`src/procgen/grammar.py`, `44137bf`).
- **Geo** (`src/geo/`): relieve con cadena de fuentes por región (`presets/dem_sources.json`; adaptador ICGC de 2 m; el de 1 m, T12, sin probar con datos reales), costa y mar (`src/geo/coast.py`, con el arreglo de dársenas), calles, alturas con k-d tree; perfiles regionales en `presets/regions/` (6 ciudades más `generic`).
- **Métricas** (`src/metrics/`): IoU de siluetas, temporales, hoja A/B, `evaluate` con umbrales calibrados; preparación de siluetas en `src/keys_prep/`.
- **Entrega** (`src/deliver/`): créditos de escena (`cf8e22a`), QC y máscaras de interfaz; perfiles en `presets/deliver/`.
- **Docs**: guías de usuario en español (`docs/GUIA_USUARIO.md`, `docs/GUIA_SILUETAS.md`), manuales de la biblioteca (`docs/BIBLIOTECA.md`, `docs/PLANOS.md`, `docs/HUECOS_BIBLIOTECA.md`), prueba a ciegas (`docs/PRUEBA_CIEGA.md`) y los READMEs por módulo.

## 3. Cómo revisar

Desde un worktree de `generator`, con el intérprete del proyecto (`PYTHONPATH=` vacío):

```
PYTHONPATH= .venv/bin/python -m pytest -q tests/agent/test_pr_doc.py tests/agent/test_guide.py tests/agent/test_skills.py tests/agent/test_library_docs.py tests/agent/test_public_api.py tests/mcp
```

- **Ejecutado para este cierre (25 oct):** los tests de documentación, skills y MCP de arriba, en verde. Cubren que cada ruta, comando y flag citados en las guías, en `CLAUDE.md`, en las skills y en este documento existen en el código real, y que las cifras de la biblioteca coinciden con los registros.
- **No ejecutado para este cierre:** la suite entera. La máquina está cargada y `CLAUDE.md` cifra la suite en 2.589 tests con más de 25 minutos en la máquina compartida. El último recuento completo que consta es el de `26ed4f9` (126 s, `tests/` sin golden): fallaban únicamente `test_ground_function_consistency`, `test_rave_layer` y `test_multilingual_text_layer`, los tres en `tests/test_pipeline.py`. Hay que repetirlo sobre la rama final antes de abrir el PR.
- **Puerta dorada de París** (la ejecuta A; usa GPU): `python -m src.validation.golden check --fresh` debe dar PASS. El mensaje del commit `3aa1c13` (A, 25 oct) dice que pasa; no la he repetido.
- **Test de humo de ciudades** (`PAC_SMOKE=1 pytest tests/test_cities_smoke.py`; red y GPU; París más Barcelona, Nueva York, Tokio y Lisboa): pasó el 25 oct con el motor `13d2bdb` en 6 min 36 s; A repitió tres ciudades tras `e7ab09e`. No repetido sobre este `generator`.
- **Flujo principal** (red para OSM y relieve, GPU para `render`): `cli new <slug> --keys … --place … --mood …` → `cli layout <slug> --write` → `cli fetch <slug>` → `cli run <slug> --until deliver` (el ajuste `key-fit` va incluido). El bucle de cambios: `cli plan-change` → `cli apply`. Detalle: `docs/GUIA_USUARIO.md`. No se ha ejecutado de punta a punta con keys definitivas.
- **Contra el sobreajuste**: buscar nombres de ciudad, monumento o calle en `src/` (excepto datos en `presets/` y `scene.json`). `BLOQUE_B2.md` declara el grep limpio tras B1–B8; no se ha vuelto a pasar sobre las ramas de esta tanda. Los presets de landmark traen nombres propios solo como etiqueta de su forma.

## 4. Definición de hecho (sección 1 de `INSTRUCCIONES_B.md`, ocho condiciones)

| # | Condición | Estado | Evidencia y fecha |
| --- | --- | --- | --- |
| 1 | `cli new` → `layout` → `fetch` → `key-fit` → `run --until deliver` funciona solo con datos, para cualquier ciudad con OSM | **Parcial** | Cada comando existe y tiene tests. La cadena corrió hasta `evaluate` en 9 de las 10 ciudades de la prueba a ciegas (a mano tras la puerta de keys; 25 oct) y en el piloto (4 rondas de `run --until evaluate`, ~480–600 s cada una). STUDIO hizo un render de 450 frames, post, evaluate y deliver sobre una copia del piloto (mp4 de 1350 frames, 44 comprobaciones de `verify`); `run.deliver` devolvió 1 por dos fallos de `verify` que A corrigió después (`TextLayer`, `CREDITS.md`); queda uno por el límite de colores del fotograma héroe (*Coordinación*). **Falta** un `run --until deliver` limpio tras esos arreglos, con keys alcanzables |
| 2 | La prueba a ciegas de 10 ciudades documentada en `docs/PRUEBA_CIEGA.md`, con hoja de contacto, y la mayoría produce un vídeo válido | **Parcial: documentada, resultado malo** | Documento y hoja (`docs/prueba_ciega_contact.png`) hechos el 25 oct (`f532b1c`). Resultado: **0 de 10 vídeos válidos por `cli run`** (las keys provisionales idénticas no se parecen a ningún landmark y la puerta de IoU para siempre); 9 completaron la cadena a mano; Venecia falló por un error del motor, ya corregido por A. Calidad visual de las 9 con frame: 4 bien, 3 regular, 2 mal. Arreglos de B en `37c7385` (`--key-gate`, estimaciones, región `generic`, agua con tres espejos). La repetición con `key-fit` por defecto y `--key-gate warn` está en curso en la rama `b/blind2`: **sin resultados fusionados** |
| 3 | `PAC_SMOKE=1 pytest tests/test_cities_smoke.py` con las 5 ciudades | **Hecho el 25 oct, sin repetir en este HEAD** | 5 ciudades en una ejecución de 6 min 36 s (motor `13d2bdb`); landmark en cuadro 1.090–37.735 px, flotando < 0,05 %. A: 3 passed tras `e7ab09e` |
| 4 | Las siluetas mandan: `key-fit` alcanza IoU ≥ 0,6 en siluetas razonables o explica por qué no se puede; K2 y K3 mejoran el punto de partida | **Parcial** | K0, K1a y K1b hechos: 0,503 → 0,647 en el piloto con keys provisionales, ninguna key bajo 0,6 en el IoU de arcilla (25 oct); «no alcanzable» con su explicación, implementado y con tests. **Pero** el IoU de arcilla no predice el de los frames finales (0,73 frente a 0,38 en el ensayo): con keys del pack, `evaluate` mide 0,38–0,52. K2: pendiente (rama `b/k2`). K3: datos listos, modelo sin entrenar |
| 5 | La variedad es medible: una escena solo con `planes` muestra detalle en los cinco planos más la atmósfera, y escenas distintas dan métricas distintas | **Parcial** | C10 hecha (`b/c10`, umbral 0,12; primera calibración con un solo render real). Planos: 18 recetas y `docs/PLANOS.md` con ejemplos validados. **Falta** C11, la prueba de variedad (el documento VARIEDAD, de la tarea C11, no existe), y la garantía de que un plano no tapa el foco ni una key (límite de A11) |
| 6 | El piloto de Barcelona se entrega con las keys reales cuando el usuario las dé | **Necesita al usuario** | `scenes/barcelona-sagrada/` usa keys provisionales (`brief.md`). Sin las definitivas no hay entrega ni versión |
| 7 | París sigue bit a bit idéntico | **Sin verificar por B** | Es de A y exige render. A informa PASS con `--fresh` tras sus últimos cambios (`3aa1c13`, 25 oct). `docs/ESTADO.md` avisa de que la caché de París del árbol principal está caducada y de que hay que repetir la puerta con `--fresh` tras cada cambio de motor |
| 8 | Documentación al día; el PR **no** se abre | **Hecho con este cierre** | Este borrador, `docs/GUIA_USUARIO.md`, `docs/GUIA_SILUETAS.md`, `docs/BIBLIOTECA.md`, `docs/PLANOS.md`, `docs/HUECOS_BIBLIOTECA.md`, `docs/PRUEBA_CIEGA.md`, `CLAUDE.md` y las ocho skills; 25 oct. Los tests de documentación pasan |

Resumen: hechas, la 8 y la 3 (esta con la reserva de no haberla repetido); parciales, la 1, la 2, la 4 y la 5; sin verificar por B, la 7; y la 6 necesita al usuario.

## 5. Límites conocidos

- **Ningún vídeo ha pasado la puerta de las siluetas con keys reales.** Con las del pack, `evaluate` mide IoU 0,38–0,52 y el texto sobre la silueta cae al 82–99 %. La escalera «barato primero» no predice la cara: `key-fit` y el playblast aprueban lo que `evaluate` rechaza.
- **Una silueta con muchos edificios finos en alzado no se alcanza** (banco `docs/SILUETAS_BENCH.md`, solo `camera-fit`): es el límite de la ciudad en arcilla, no un fallo. `docs/GUIA_SILUETAS.md` explica qué formas sí se alcanzan.
- **Overpass es un punto único de fallo.** Con los tres espejos caídos, `cli fetch` tardó 23 minutos en rendirse; la caché de OSM es por escena, no compartida (petición F1 a B).
- **El héroe del catálogo se equivoca sin preguntar** (puente de piedra para un arco de hierro; una caja para una cúpula). `new` toma el mejor si pasa de 0,25.
- **Un plano se evalúa solo en t = 0** y nada lee las keys: puede tapar el foco o la silueta en otro instante (`docs/PLANOS.md` da mitigaciones).
- **El color de los looks y moods no llega al que promete** (paleta fija del compositor; el campo `palette` existe pero ningún look lo usa); el héroe sale liso, sin ventanas ni textura.
- **Ollama no está en el `PATH`**: los pesos existen (`~/.ollama/models`, 23 GB), pero el binario solo se arranca con su ruta (`~/.local/ollama/bin`); mientras no haya un servidor en marcha, la inferencia delegada, los agentes pequeños de STUDIO y el parser con modelo de GRAMÁTICA caen al camino determinista.
- **Por probar**: recorte real del adaptador ICGC de 1 m (T12); `evaluate` calibrado sobre más de un render completo; `--verify-suggestions` con render real; cómo se ve en un render la arena de calles de `layout`; las chispas de `cable_sparks` (se aclararon y la imagen no se volvió a mirar).
- **Disco**: la unidad `/` está al 100 % (5,9 GB libres el 25 oct, `df -h /`); un render completo ocupa unos 24 GB de AOV (`cli clean --dry-run` dice qué sobra).
- Las escenas de humo (`smoke-*`, `ensayo-*`) viven fuera de git.

## 6. Decisiones abiertas para el usuario

1. **Keys reales** para el piloto de Barcelona (o para una de las tres ciudades de ensayo): tres siluetas dibujadas (héroe + masa + humo) o elegidas de `propose_keys`. Sin ellas no hay entrega ni se puede medir la puerta con una entrada alcanzable.
2. **Los 3 tests antiguos de `tests/test_pipeline.py`** (`test_ground_function_consistency`, `test_rave_layer`, `test_multilingual_text_layer`): actualizarlos a los datos nuevos, retirarlos o arreglar el motor. No se han tocado.
3. **Rama base**: el repositorio local tiene `master`, no `main`. Decide cuál es la base y si coinciden las historias antes de abrir nada.
4. **Abrir el PR**: no se abre sin tu petición. Antes conviene repetir la suite entera y la puerta dorada (sección 3), y decidir qué hacer con las ramas sin fusionar: `perf/parallel` (2 commits por delante; toca `src/pipeline/run.py`, `src/validation/encode.py`, `src/metrics/core.py`; cambia las claves de etapa), `p/p1` (4), `b/k2` (1) y `s/s9` (2).
5. **Publicar en Instagram**: nada se publica; la entrega produce los archivos y `verify`, no la subida. Es manual (`docs/GUIA_USUARIO.md`, sección 5).
6. **Render completo de una ciudad de ensayo** (`ensayo-florencia` o `ensayo-porto`, 10–25 min de reloj, GPU): hoy la puerta de keys lo bloquearía; haría falta aceptarlo con `--key-gate warn`.
7. **Poner Ollama en el `PATH` y arrancar el servidor** (el binario y los pesos ya existen) y aprobar un modelo del `models.lock.json`, o dar por buena la vía determinista durante un tiempo.
8. **Look de París**: las referencias doradas fijan el look actual; cambiarlo es decisión tuya.
9. **IA generativa de 3D** (si se quisiera usar): decisión tuya; la regla 1 de `CLAUDE.md` la prohíbe hoy.

## 7. Qué no he podido verificar

- Los números de `key-fit` (0,503 → 0,647), de `camera-fit --render` (0,572), de la prueba a ciegas, del test de humo y del banco proceden de commits, de *Coordinación* y de los documentos citados; no los he regenerado hoy (GPU compartida, máquina cargada).
- La puerta dorada de París y el ensayo de punta a punta tras los últimos cambios de A.
- La suite completa de tests (solo corrieron los de documentación, skills y MCP).
- Que las ramas de otras sesiones (STUDIO, GRAMÁTICA, INFER, EFECTOS, SILUETAS, PRODUCTOR) estén sin sobreajuste ni conflictos: no las he revisado línea a línea.
- El resultado de la repetición de la prueba a ciegas (`b/blind2`) y el de K2 (`b/k2`): no están fusionados.

## 8. Peticiones abiertas

Leídas de *Coordinación* en `BLOQUE_FINAL.md` y comprobadas contra el código el 25 oct.

### Motor (A) o de otras sesiones

| Petición | Estado | Comprobación |
| --- | --- | --- |
| Entregado desde las peticiones de B: flare opcional, API pública de proyección (`project`, `unproject`), `chain_ways`, `ground_height`, `fallback_path`, eventos con `at: {place}` (`PosPlace`), capa `crowds` sin bloque, rutas de `preview`, tejados por perfil, `Horizon` robusto, `landmark_height`, `landmark_geometry`, `offset_xy_m` | **Hecho** | Funciones y tipos presentes en el código (`src/core/placement.py`, `src/crowds/flow.py`, `src/core/ground.py`, `src/architecture/landmarks.py`, `src/scene/schema.py`, `src/core/common.py`); hashes en *Coordinación* (`631901a`, `cf8e22a`, `b2c7a0c`) |
| `scatter` juzga ventana y franja de profundidad en `at_s`; clase de proxy `vehicle`; fuegos con `place` resueltos primero; recursión del solver con `dark`/`far_from`; `hero_pass.path` en pantalla | **Hecho** | Respuesta de A en *Coordinación* (25 oct); no repetida en el render |
| `expand_planes` con rangos, `choice`, `now` de la atmósfera, `pair_look` | **Hecho** | Respuesta de A: `planes` se expande con `src.planes_lib.expand_recipe`; `people` y `events` entregados con A14/A15 |
| A12–A22: daño, rigs de cámara, atmósfera por capas, eventos registrados, personas de la biblioteca, arcilla con clases, pares sintéticos, runtime de efectos, estilos de render y paleta | **Hecho** | Módulos presentes (`src/core/camera_rigs.py`, `src/rendering/atmosphere_stack.py`, `src/event_types/`, `src/crowds/library_people.py`, `src/pipeline/classes.py`, `src/pipeline/synth_data.py`, `src/rendering/effects_runtime.py`) |
| Id de landmark `hero` no se dibujaba (F19); escena sin la capa `fires` reventaba con `KeyError 'plumes'`; `osm_extrude` dibujado dos veces | **Hecho por A** (`e7ab09e`, `3aa1c13`) | Respuesta de A en *Coordinación*. Queda por B poner `height_m` al héroe extruido cuando es una catedral o una cúpula (tabla siguiente) |
| Venecia (`ribbon()` 1-D), `verify` (`TextLayer`, `CREDITS.md`), claves de etapa sin `src/studio`, `silgen`, `grammar`, `keyfit`... | **Hecho** | Respuesta de A; las claves, comprobadas en `src/pipeline/graph.py` |
| `verify`: 2.006 colores distintos en el fotograma héroe de París frente al límite de 799 | **Pendiente (A)** | Última respuesta de A: «lo miro» |
| Comportamientos de los kits (`rotate`, `sway`, `blink`, `emit`, `yield`) | **Pendiente (A/G)** | `part_meshes` entregado por G; A debe animarlas |
| Material de landmark con detalle (bandas, huecos) o LOD cercano; paleta por look en moods y looks | **Pendiente (A / B)** | Sin respuesta en *Coordinación*; ningún look usa `palette` (comprobado en `presets/looks`) |
| Alturas medidas (Catastro, Overture) en `src/geo/heights/clients.py` | **Pendiente (backlog de B)** | Sin adaptadores |
| Ramas `perf/parallel` (rendimiento) y `p/p1` sin fusionar; piden pasar la puerta dorada `--fresh` y anunciar el cambio de claves | **Pendiente (A / P)** | `git rev-list --count HEAD..<rama>` |

### Mías (B), las que cierran el trabajo

| Petición | Estado | Comprobación |
| --- | --- | --- |
| Una sola definición de la máscara de silueta para `key-fit`, la puerta del playblast y `evaluate` (F8) | **Pendiente** | Sin cambio en `src/keyfit`, `src/agent/playblast_eval.py` ni `src/agent/evaluate.py` |
| K2 `silhouette_read` | **En curso** | Rama `b/k2`, un commit sin fusionar |
| K3: entrenar el modelo propio (datos de SILUETAS) | **Pendiente** | No hay modelo ni script de entrenamiento |
| C11 prueba de variedad (documento VARIEDAD) | **Pendiente** | El archivo no existe en `docs/` |
| Repetir la prueba a ciegas con `key-fit` y `--key-gate warn` | **En curso** | Rama `b/blind2`, sin commits propios aún |
| Que `new` ponga altura (`height_m`) o un tipo procedural al héroe extruido de una catedral o cúpula | **Pendiente** | `src/agent/new_scene.py` solo escribe `osm_extrude` sin altura; A ya avisa |
| Que `new` enseñe los 3 mejores héroes con puntuación y pregunte si el mejor no pasa de 0,4 (F7, F16) | **Pendiente** | Hoy toma el mejor si pasa de 0,25 |
| `cli intent` y que `layout` y `key-fit` lean `intent.json` (GRAMÁTICA) | **Pendiente** | No existe el subcomando |
| El catálogo indexa kits, moods, daño y cámaras | **Pendiente** | `cli catalog --json` no los lista |
| `cli evaluate --json` revienta con `KeyError: 'sheets'` cuando no hay hojas | **Pendiente** | `src/agent/commands/evaluate.py` imprime `res["sheets"]` sin comprobar |
| Caché de OSM compartida entre escenas y tope de la etapa `fetch` (F1) | **Pendiente** | No existe `~/.cache/pac/osm` |
| `layout` rellena solo las capas activas (F15); playblast con zancada (F6 bis); `new --latlon` con geocodificación inversa para elegir cadena de relieve (F2) | **Pendiente** | Sin cambios en `src/agent/layout.py`, `playblast` ni `place_data.py` |
| `people.walk_phase_at` no cierra el bucle (zancada = `speed/1.4`, no entera por periodo) | **Pendiente** | `src/people/base.py`; el motor ya lo redondea en `LibraryPeople._walk` |
| `layout` debería abrir ventanas laterales si la cámara mira hacia arriba al héroe (Dubái) | **Pendiente** | Respuesta de A en *Coordinación* |
| Convertir las recetas de `events_lib` con `pending` en tipos registrados (A14) | **Pendiente** | Propuesta de A |
