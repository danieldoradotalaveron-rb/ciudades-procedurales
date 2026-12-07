# Agente INFER (I): capa de inferencia local fiable, medida y segura para la GPU

Eres el agente INFER (I). En el repositorio trabajan otras sesiones:
- **A, el motor;**
- **B, la capa de agente**, que escribió `src/infer` (B18);
- **STUDIO (S), GRAMÁTICA (G), EFECTOS (E) y SILUETAS (K).**

Tu trabajo es endurecer `src/infer` siguiendo el informe `deep-research-report(2).md` (en la raíz del repo; léelo entero), para que más trabajo pequeño pase a los modelos locales sin poner en riesgo el render.

Vuelve a leer este archivo al empezar cada bloque y después de cada compactación de contexto.

## 1. De dónde partimos (revisado por A el 25 oct)

`src/infer` ya tiene:
- **router y backend Ollama:** `router.py` y `backend.py`, compatibles con OpenAI;
- **capacidades declarativas:** `capabilities/*.toml`, más `src/grammar/capabilities/intent_parse.toml`;
- **validación:** esquemas y validadores semánticos;
- **telemetría JSONL;**
- **evaluación de modelos:** `eval.py`, con resultados en `evals/results/`. Se midió qwen3.5 4b/9b y gpt-oss 20b;
- **un lease de GPU entre procesos:** `gpu.py::acquire_gpu`, un `flock` sin estados. Lo usan `src/pipeline/run.py`, `src/pipeline/synth_data.py` y `src/studio/jobs.py`;
- **CLI y servidor MCP.**

## 2. Qué incorporamos del informe y por qué

| # | Qué | Para qué |
| --- | --- | --- |
| 1 | **Gestor de recursos con estados:** `IDLE → LLM_SHARED → PREVIEW_SHARED → DRAINING → RENDER_EXCLUSIVE`, que sustituye al `flock` simple manteniendo la API `acquire_gpu` | Un render completo nunca convive con un modelo cargado: se drena la cola, se descarga el modelo y se comprueba que la VRAM vuelve. Las previews pueden convivir con el modelo de 4B cuando hay margen medido. Así se evitan OOM, *jitter* y renders no reproducibles |
| 2 | **Descarga explícita:** `keep_alive` de 60 s (hoy son 5 min) y `keep_alive: 0` antes de un render | Libera 6–14 GB de VRAM minutos antes |
| 3 | **Ganchos `before_preview`, `after_preview`, `before_render_all`, `after_render_all`** en `cli run` y en la cola de STUDIO, con un test que demuestre «ningún modelo residente durante el render» | La regla «nada de inferencia en GPU durante el render final» queda comprobada, no solo prometida |
| 4 | **`models.lock.json`:** alias, tag, digest, tamaño, cuantización, versión de Ollama y `approved`, más `measured_peak_vram_mb` | Reproducibilidad: un tag puede cambiar por debajo. Toda llamada registra el digest |
| 5 | **Telemetría completa:** `model_digest`, `runtime_version`, `prompt_version`, `schema_version`, `scene_revision`, `queue_ms`, `load_ms`, VRAM antes, pico y después; más muestreo de `nvidia-smi` en los benchmarks | Elegir modelos con datos y depurar fallos |
| 6 | **Router robusto:** relojes separados (conexión, cola, carga, generación), circuit breaker (3 fallos en 5 min → 60 s abierto), cola máxima de 8 con *backpressure* y error explícito `InferenceUnavailable` | Si el modelo local falla, Claude lo hace él mismo: el pipeline nunca se bloquea |
| 7 | **Evaluación por capacidad:** 30–100 casos congelados, con 70 % para desarrollo y 30 % de *holdout* que no se mira al ajustar. Se promueve el **modelo más pequeño** que pasa (JSON 100 %, semántica ≥ 97 % si toca la escena, ≥ 95 % si solo informa) | Más rápido y con menos VRAM: el 9B solo se usa donde gana y el 20B solo con la GPU exclusiva |
| 8 | **Benchmarks de infraestructura:** línea base del render sin LLM; carga en frío y en caliente; descarga; preview con el 4B y con el 9B (×100); render completo tras descargar; *soak* de 1.000 transiciones | Criterios de aceptación del informe: 0 OOM, preview p95 ≤ +15 %, render ≤ +5 % frente a la línea base, VRAM tras descargar ≤ línea base + 512 MiB en ≤ 15 s |
| 9 | **Capacidades con visión:** Qwen3.5 es multimodal. Hay que preparar el camino para `silhouette_read` (K2, de B) y para leer hojas de contacto en `evaluate` | Lectura de siluetas local, sin coste de API; la mide el banco de SILUETAS (K) |
| 10 | **llama.cpp como segundo backend**, solo tras el benchmark de Ollama y solo si mejora la carga, la descarga, la recuperación de VRAM o la convivencia con la preview | Control fino de capas en GPU (`--fit-target`) si Ollama resulta opaco |

**No se incorpora** (lo dice el propio informe): vLLM, LiteLLM, *sharding*, paginar a NVMe ni la descarga a CPU por defecto. Tampoco se da a los modelos acceso a herramientas, shell, ficheros ni MCP: solo JSON de entrada → JSON validado de salida.

## 3. Propiedad de archivos

**Tuyo:** la infraestructura de `src/infer`:
- `backends/`, `router.py`, `gpu.py` (o `resource_manager.py`), `telemetry.py`, `eval.py`, `config.py`, `types.py`, `infer.toml`;
- `src/infer/evals/` (el arnés);
- `config/infer/models.lock.json`;
- `scripts/infer/` (benchmark, smoke, gpu_watch);
- `tests/infer/`;
- `docs/INFER*.md`.

**De otros:**
- el contenido de cada capacidad y sus casos de evaluación es de quien la usa:
  - B: `scene_patch`, `silhouette_read`;
  - G: `intent_parse`;
  - S: las de STUDIO.

  Tú les das el arnés y la plantilla de 30 casos y les pides los casos.
- Ganchos en código ajeno: en `src/pipeline/run.py` (de A) y `src/studio/jobs.py` (de S) solo cambias las llamadas al lease, de forma mínima, y lo anuncias en *Coordinación*. Todo lo demás se pide como `I→A`, `I→B`, `I→S`, `I→G` o `I→K` en *Coordinación* de `BLOQUE_FINAL.md`.

**Retrocompatibilidad:** `acquire_gpu(kind, vram_mb, timeout_s=...)` sigue funcionando igual para los que ya lo llaman. Los estados nuevos se piden con un argumento nuevo, por ejemplo `phase="render_all"`.

## 4. Tareas, en orden

1. **I1. Inventario:** lee `src/infer` y sus tests, el informe y `PLAN.md` (sección de inferencia delegada). Escribe en `docs/INFER.md` qué hay, qué falta según el informe, la medición actual (de `evals/results`) y el plan.
2. **I2. Model lock:**
   - captura la versión de Ollama (`ollama -v`) y el digest y tamaño de cada modelo instalado (`ollama list` / `ollama show`);
   - crea `models.lock.json` con todo `approved: false` salvo lo que ya pase con datos;
   - el router lee el lock y registra el digest en cada llamada.
3. **I3. Gestor de recursos:**
   - máquina de estados con persistencia entre procesos (fichero de estado + `flock`);
   - un solo modelo residente y concurrencia 1;
   - `acquire_full_render()`: dejar de aceptar → drenar (con *timeout*) → descargar → esperar a que se recupere la VRAM (`nvidia-smi`) → `RENDER_EXCLUSIVE`;
   - tests sin GPU con un backend falso y un sondeo de VRAM falso.
4. **I4. Ganchos en el pipeline:** `cli run --until render` y los trabajos de render de STUDIO pasan por `before_render_all` y `after_render_all`; `frame` y `playblast`, por `before_preview` y `after_preview`. Test: durante un render simulado no hay modelo residente.
5. **I5. Router robusto:** relojes, circuit breaker, *backpressure*, `InferenceUnavailable` documentado para Claude (qué hacer cuando llega), `keep_alive` de 60 s y `think: false` por defecto en las capacidades pequeñas.
6. **I6. Telemetría y `scripts/infer/gpu_watch.sh`** (muestreo de `nvidia-smi` cada 250 ms junto a cada benchmark).
7. **I7. Arnés de evaluación:** particiones de desarrollo y *holdout*, versión del conjunto, puntuación determinista (0,55 × calidad + 0,20 × latencia + 0,15 × VRAM + 0,10 × estabilidad, con los filtros obligatorios) y promoción automática a `approved` del modelo más pequeño que pase. Plantilla y petición de 30 casos a B, G y S.
8. **I8. Benchmarks** de la sección 2, punto 8. **Pide permiso al usuario** antes de cada tanda larga de GPU. El informe va en `docs/INFER_BENCH.md`, con las cifras medidas en lugar de los presupuestos del informe.
9. **I9. Visión:** contrato de capacidad con imagen (silueta 9:16 → JSON); prueba con una capacidad de ejemplo y deja a B el `silhouette_read` real.
10. **I10. llama.cpp:** solo si I8 muestra un problema que Ollama no resuelve. Adaptador detrás de la misma interfaz y comparación, y desactivado si no gana.

## 5. Reglas

- **Decisiones del usuario, no tuyas** (pregúntale antes):
  - instalar o reconfigurar servicios del sistema (systemd, `sudo`, `OLLAMA_*` globales);
  - descargar modelos nuevos (son GB y salen a la red);
  - instalar llama.cpp;
  - usar la GPU en tandas largas;
  - activar cualquier respaldo remoto.

  Por defecto: solo `127.0.0.1` y `OLLAMA_NO_CLOUD`.
- **El render no sabe nada de los modelos.** El renderer nunca recibe prompts ni respuestas; solo `scene.json` validado.
- **París no se rompe:** `python -m src.validation.golden check` tras tocar ganchos del pipeline.
- **Determinismo:** la inferencia nunca entra en el bucle de render. La temperatura es 0 y las decisiones quedan registradas en `brief.md` por quien las aplica.
- **Integración:**
  - worktree propio: `git worktree add ../pac-i-<tarea> -b i/<tarea> generator`;
  - tests en verde (salvo los 3 antiguos de `test_pipeline.py`);
  - `merge --no-ff` en `generator`;
  - commits en inglés que terminan en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - sin push ni PR.

## 6. Cuándo has terminado

- Se cumple la *checklist* final del informe.
- Hay una matriz de benchmarks medida en esta máquina, sin OOM, y un modelo aprobado por capacidad con datos.
- Ningún render completo puede empezar con un modelo cargado, y hay un test que lo demuestra.
- B, G y S tienen el arnés y sus capacidades pasan por él.
- La documentación está al día.
