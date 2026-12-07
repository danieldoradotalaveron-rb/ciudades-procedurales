# INFER: inferencia local fiable, medida y segura para la GPU

Agente INFER (I). Fuente: `deep-research-report(2).md` (raíz del repo) y `AGENTE_INFER.md` (instrucciones).
Estado vivo de cada tarea (I1–I10) al final de este documento. Prosa en español; el código, en inglés.

## 1. Qué hay (inventario a 25 oct, `f1de1fc`)

`src/infer` (≈1.100 líneas, 22 tests en `tests/infer`, sin GPU):

| Pieza | Fichero | Qué hace hoy |
| --- | --- | --- |
| Backend | `backend.py` | Un cliente OpenAI-compatible (`/v1/chat/completions`) para Ollama; `response_format` json_schema estricto, `temperature` 0, `keep_alive` de la config (hoy `"5m"`). Un solo reloj (`timeout_s`) para todo. |
| Router | `router.py` | Elige candidato por capacidad, hasta 2 reintentos que bajan por la lista de candidatos, presupuesto de tokens/euros/segundos, validación de esquema y semántica. Solo lanza `InferenceError` genérico. |
| Capacidades | `capabilities.py`, `capabilities/*.toml`, `src/grammar/capabilities/intent_parse.toml` | Contrato declarativo (esquemas, candidatos, presupuesto, visión, validador semántico). Hay `echo_structured`, `scene_patch` (B) e `intent_parse` (G). |
| Validación | `schema.py` | Subconjunto de JSON Schema propio. Validadores semánticos registrados (`echo_matches`, `scene_patch_valid`, `intent_items_valid`). |
| Telemetría | `telemetry.py` | JSONL por llamada en `~/.cache/paris-after-collapse/infer/calls.jsonl` (capacidad, modelo, backend, latencia, tokens, coste, válida, fallback, intento; `vram_peak_mb` siempre `null`). |
| Evaluación | `eval.py`, `evals/` | Casos JSONL, métricas `valid/exact/paths`, latencia, pico de VRAM (sondeo tras cada llamada), descarga entre modelos. Sin particiones ni versión del conjunto. |
| GPU | `gpu.py` | `acquire_gpu(kind, vram_mb, timeout_s=...)`: un `flock` entre procesos con un JSON informativo. **No tiene estados, no mira la VRAM, no descarga modelos.** |
| Interfaces | `cli.py`, `mcp.py` | `python -m src.infer capabilities|run|report|eval` y servidor MCP stdio (`infer_capabilities`, `infer_run`, `infer_report`). |

Quién llama al lease: `src/pipeline/run.py:99` (`render`, 3000 MB × workers), `src/pipeline/synth_data.py:135`,
`src/studio/jobs.py:193` (STUDIO, todos los trabajos con GPU) y `eval`. Quién usa el router: `src/grammar/model_parse.py`
(`intent_parse`) y `src/studio/agents.py` (agentes pequeños).

## 2. Qué falta según el informe

| # | Falta | Estado hoy |
| --- | --- | --- |
| 1 | Gestor con estados `IDLE → LLM_SHARED → PREVIEW_SHARED → DRAINING → RENDER_EXCLUSIVE` | Solo `flock`. Un render completo puede empezar con el modelo cargado. |
| 2 | `keep_alive` de 60 s y `keep_alive: 0` antes del render | 5 min; la descarga solo la hace `eval`. |
| 3 | Ganchos `before/after_preview` y `before/after_render_all` + test «ningún modelo residente» | No existen. |
| 4 | `models.lock.json` (digest, tamaño, versión de Ollama, `approved`, pico de VRAM) | No existe; no se registra el digest. |
| 5 | Telemetría completa (digest, versiones, `queue_ms`, `load_ms`, VRAM antes/pico/después) | Faltan todos; `vram_peak_mb` es `null`. |
| 6 | Router robusto: relojes separados, circuit breaker, cola máxima 8, `InferenceUnavailable` | Un solo reloj; sin breaker ni cola. |
| 7 | Evaluación con 70/30 desarrollo/*holdout*, puntuación, promoción automática | Casos planos; la promoción es una recomendación escrita a mano. |
| 8 | Benchmarks de infraestructura | Ninguno. Solo hay evals de calidad. |
| 9 | Contrato de capacidad con imagen | `requires_vision` existe en el contrato, pero el backend solo manda texto. |
| 10 | llama.cpp como segundo backend | No instalado; solo si I8 lo justifica. |

## 3. Medición actual

Ollama 0.40.11 en espacio de usuario (`~/.local/ollama/bin/ollama`, no está en el `PATH`; no hay servicio systemd; el
servidor no corre de forma permanente). Modelos en `~/.ollama/models` (23 GB). RTX 5070 Ti de 16 GB (≈1,4 GB ocupados
por el escritorio). Resultados de B18 en `src/infer/evals/results/`, 14 casos, temperatura 0, una pasada:

| Modelo | `scene_patch` válido | exacto | p50 | p95 | VRAM pico (GPU entera) |
| --- | --- | --- | --- | --- | --- |
| qwen3.5:4b | 13/14 | 10/14 | 0,46 s | 1,3 s | 5,1 GB |
| qwen3.5:9b | 14/14 | 13/14 | 0,66 s | 4,3 s | 7,7 GB |
| gpt-oss:20b (low) | 13/14 | 10/14 | 0,45 s | 2,7 s | 13,6 GB |

Con razonamiento activado (`medium`) los Qwen pequeños empeoran (4b 7/14, p50 14 s); por eso `reasoning_effort = "none"`.
`echo_structured` (6 casos): 4b y 9b 6/6; gpt-oss 3/6 en frío (la carga de 13 GB agotó el presupuesto de 20 s) y 6/6 en
caliente. Límites de lo medido: sin separar `holdout`, 14 casos (una diferencia de un caso es ruido), VRAM de la GPU
entera y no del proceso, sin latencia de carga separada, sin medir la convivencia con el renderer.

## 4. Plan (tareas del agente)

I1 inventario (este documento) → I2 `models.lock.json` → I3 gestor de recursos → I4 ganchos en el pipeline → I5 router
robusto → I6 telemetría y `gpu_watch.sh` → I7 arnés con *holdout* y promoción → I8 benchmarks (**pide GPU al usuario**) →
I9 visión → I10 llama.cpp solo si I8 lo pide.

Decisiones de diseño que se mantienen: Claude es el único orquestador; los modelos devuelven JSON validado y no tienen
herramientas, shell, ficheros ni MCP; el renderer nunca recibe prompts ni respuestas; la inferencia no entra en el bucle de
render; solo `127.0.0.1` y `OLLAMA_NO_CLOUD`. No se incorporan vLLM, LiteLLM, *sharding* ni paginación a NVMe.

## 5. Estado

| Tarea | Estado |
| --- | --- |
| I1 inventario | hecho (este documento) |
| I2 model lock | hecho: `config/infer/models.lock.json` (3 modelos, `approved: false`; la promoción es de I7), `src/infer/lock.py`, `scripts/infer/verify_models.py` (captura y verifica sin GPU), el router registra alias, digest, cuantización y versión de Ollama |
| I3 gestor de recursos | hecho: `src/infer/resource_manager.py` (estado persistente en `~/.cache/paris-after-collapse/infer/resource_state.json` + `flock`; un modelo residente, concurrencia 1, cola máxima 8, `acquire_full_render` = dejar de aceptar → drenar → descargar → esperar VRAM → exclusivo), `backends/ollama.py` (`/api/ps`, `keep_alive: 0`), `vram.py`, `errors.py`. `acquire_gpu(..., phase="render_all"\|"preview"\|"llm")`; sin `phase` es el `flock` de siempre. `preview_shared` en el lock: provisional sí para el 4B, no para 9B/20B hasta I8. 16 tests con backend y VRAM falsos |
| I4 ganchos | hecho: `src/infer/hooks.py`; `run.render` (≥31 frames = `render_all`), `synth_data` (`render_all`), `preview.frames`/`playblast` (`preview`). Studio no se toca: sus trabajos pasan por esos puntos. `tests/infer/test_hooks.py` demuestra que durante `run.render` no hay modelo residente. Desde I5 el router toma el lease `llm`, así que una inferencia en curso se drena antes del render |
| I5 router robusto | hecho: relojes separados (conexión 2 s en `backend.py`; cola 30 s en el gestor; carga por modelo con `lifecycle.load` y `[timeouts.load_s]` de `infer.toml`; generación = `budget.max_seconds` sin contar cola ni carga), `breaker.py` (3 fallos de transporte en 5 min → 60 s abierto, un intento de prueba), cola máxima 8, OOM = descarga + abierto + sin reintento, `keep_alive` 60 s, `default_reasoning_effort` por modelo en el lock. `Router()` de producción coordina con el gestor (lease `llm`); con clientes inyectados (tests) no. Todo agotamiento lanza `InferenceUnavailable` (subclase de `InferenceError`) con `reason` y `retry_after_s`; el MCP `infer_run` la devuelve como `{"unavailable": true, ...}` |
| I6 telemetría | hecho: cada llamada registra alias, digest, cuantización, `runtime`, versión de Ollama, `prompt_version` y `schema_version` (declarados en el TOML o hash de 8 caracteres), `scene_revision` (argumento de `run`), `queue_ms`, `load_ms`, VRAM antes/pico/después (el pico lo muestrea `VramSampler` cada 250 ms durante la generación). `scripts/infer/gpu_watch.sh out.csv` muestrea `nvidia-smi` cada 250 ms junto a cada benchmark. `infer report` suma colas, cargas y pico |
| I7 arnés | hecho: particiones `dev`/`holdout` (explícitas o hash del nombre, 70/30), `dataset_version`, esquema vs semántica separados (`SemanticError`), `src/infer/scoring.py` (filtros y puntuación 0,55/0,20/0,15/0,10), `src/infer/promote.py` y `infer eval --split|--promote` (aprueba en el lock al modelo más pequeño que pasa dev **y** holdout y revoca aprobaciones viejas), el router pone primero a los aprobados. `affects_scene = true` en `[policy]` de `scene_patch`. Plantilla en `src/infer/evals/TEMPLATE.md`. Casos pendientes de B, G y S (petición en Coordinación) |
| I8 benchmarks | **tanda ligera hecha** (carga/descarga/VRAM del 4B y 9B, línea base de preview; `docs/INFER_BENCH.md`). Pendiente, con permiso: convivencia con preview ×100, render completo tras descargar, 20B, *soak* de 1.000 transiciones |
| I9 visión | hecho: contrato de capacidad con imagen (abajo), `src/infer/vision.py`, capacidad de ejemplo `image_probe` (verdad calculable desde los píxeles), 3 tests contra un servidor simulado. `silhouette_read` real: B (K2) |
| I10 llama.cpp | solo si I8 lo pide |

### Contrato de una capacidad con imagen

En el TOML: `requires_vision = true` y `images_key = "images"` en `[capability]`; los candidatos con `vision = true`. La entrada lleva bajo esa clave una lista de 1–4 rutas PNG/JPEG (≤ 4 MB cada una); el esquema de entrada las valida como cadenas. El router quita la clave del JSON que lee el modelo (la ruta no llega al modelo), carga las imágenes y las manda como partes `image_url` del mismo mensaje. La salida sigue siendo JSON con esquema y validador semántico (si la verdad es computable, como en `image_probe`, el validador la comprueba contra los píxeles). Presupuesto de entrada: 800 tokens por imagen hasta que I8 los mida. Una silueta 9:16 puede ir tal cual; para hojas de contacto, una imagen por hoja.

### Qué hace Claude ante `InferenceUnavailable`

No es un error del sistema: la capa local no puede responder ahora (`reason`: `render_active`, `queue_full`, `gpu_busy`, `insufficient_vram`, `circuit_open`, `backend_down`, `timeout`, `oom`, `invalid_output`, `budget`). Claude **hace la operación él mismo** y sigue; no reintenta en bucle. Solo si `retry_after_s` existe y la tarea no corre prisa tiene sentido volver a intentarlo pasado ese tiempo. Nunca se escala a un modelo remoto por su cuenta.
