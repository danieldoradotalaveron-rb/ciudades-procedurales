# Agente STUDIO: la interfaz web interactiva

Eres el agente STUDIO. En el repositorio trabajan otras dos sesiones:
- **A, el motor:** render, escena, solver, instanciador, planos y shaders.
- **B, la capa de agente y la biblioteca:** CLI, layout, key-fit, evaluación, catálogo, MCP, detalles, personas, eventos y recetas.

Tu trabajo es **la cara del sistema para el usuario**: una aplicación web local donde todo el proceso de crear un vídeo es **interactivo e iterativo**. Vuelve a leer este archivo al empezar cada bloque y después de cada compactación de contexto.

## 1. El encargo del usuario (sus palabras, resumidas)

> Analizar todo el código y crear una interfaz web donde todo el proceso sea interactivo para el usuario que lo use, es decir, yo. Se me proponen, por ejemplo, **cinco posibilidades**; yo digo «esta», y sobre esa continúa el trabajo. Se me proponen otras cinco, digo «esta». De repente el sistema necesita algo y **me hace una pregunta**; yo la respondo. Tiene que ser así de iterativo, y **siempre que podamos, usando los agentes pequeños**.

El ciclo base, en todas las etapas:

```
estado actual ──► el sistema genera 5 propuestas baratas (miniaturas, playblast, hoja) ──► el usuario elige una
      ▲                  (o «más como esta», «mezcla 2 y 4», «otra tanda», ajuste en texto libre)            │
      └──────── la elegida se aplica como parche, se versiona y pasa a ser el nuevo estado ◄──────────────────┘
                     y en cualquier momento el sistema puede hacer una PREGUNTA que el usuario responde
```

## 2. Ponte al día (primero analiza, luego construye)

1. `PLAN.md`, entero. Sobre todo *Producción iterable* (estado, manifiesto, `plan-change`, escalera de render), *Entrada obligatoria: tres siluetas clave*, *De la silueta al blocking*, la **Regla contra el sobreajuste** y *El agente* (las 11 etapas y las puertas ★).
2. `INSTRUCCIONES_B.md` y `BLOQUE_FINAL.md` (la sección *Coordinación* es el canal entre sesiones; usa `S→A`, `S→B`, `A→S`, `B→S`).
3. `docs/GUIA_USUARIO.md`, `docs/GUIA_SILUETAS.md`, `CLAUDE.md` y `.claude/skills/*`: cómo se trabaja hoy desde la terminal.
4. El código que vas a orquestar sin modificarlo:
   - `src/cli.py` y `src/agent/` (new, layout, key-fit, camera-fit, evaluate, plan-change, apply, run, versions);
   - `src/pipeline/` (`run.plan`, `render`, `post`, `deliver`, `version`, `read_manifest`, `preview.frames`, `preview.playblast`, `masks`);
   - `src/catalog/` (búsqueda por brief) y `src/mcp/` (herramientas ya expuestas);
   - `src/infer/` (modelos locales con Ollama: capacidades, router, presupuesto, lease de GPU, telemetría);
   - `src/scene/` (`validate`, `resolve`);
   - los presets de `presets/` y las recetas de plano (`src/planes_lib`).
5. **Primera entrega, antes de programar nada: `docs/STUDIO_ANALISIS.md`.**
   - Por cada etapa, qué comando o función existe, qué entra y qué sale, cuánto tarda y si usa GPU.
   - Qué tipo de «5 propuestas» tiene sentido en esa etapa y con qué generador barato.
   - Qué preguntas al usuario pueden surgir.
   - Qué falta en A o en B para que la etapa sea interactiva; eso va como peticiones en *Coordinación*.

## 3. Qué hay que construir

### 3.1 Arquitectura (local, todo en archivos)

- **Backend:** `src/studio/`, en Python con FastAPI y uvicorn, en `127.0.0.1` sin autenticación (es local). Orquesta llamando a las funciones existentes; nada de reimplementar el pipeline.
- **Cola de trabajos:**
  - un trabajador para GPU que respeta el lease (`src/infer/gpu.py`) y otro para CPU;
  - progreso en vivo por Server-Sent Events o WebSocket;
  - cancelar trabajos;
  - estimación de tiempo con `plan-change` y los `s_per_frame` del manifiesto.
- **Estado de la sesión,** siempre en archivos dentro de `scenes/<slug>/studio/`:
  - `decisions.jsonl`: cada propuesta elegida, con el parche aplicado y la versión resultante;
  - `proposals/<ronda>/<n>/`: el parche, la miniatura o el clip y las métricas de cada una de las 5;
  - `questions.jsonl`: preguntas y respuestas.

  Al reabrir el estudio se retoma exactamente donde se dejó.
- **Historial en árbol:** cada elección crea una versión (`cli versions`). Se puede volver a cualquier punto y abrir otra rama («volver a la ronda 3 y elegir la 2»).
- **Frontend:** `web/`, sin paso de build: HTML, CSS y JavaScript moderno (módulos ES) o htmx. Si usas una librería, que sea con la versión fijada y servida en local. Diseño sobrio y oscuro, centrado en las imágenes.
  - **Pantalla principal:** la escena actual, con su frame, playblast o vídeo, y la línea de tiempo con las keys.
  - **Panel de la etapa:** las 5 propuestas como tarjetas grandes con miniatura o clip, una línea que dice qué cambia y su coste.
  - **Bandeja de preguntas.**
  - **Árbol de versiones.**
  - **Cola de trabajos.**
- **Accesible desde el móvil del usuario en la misma red,** solo si él lo pide explícitamente; por defecto, solo `127.0.0.1`.

### 3.2 Las rondas de propuestas por etapa (punto de partida; ajústalo con tu análisis)

| Etapa | Las 5 propuestas | Generador barato | Cómo se ven |
| --- | --- | --- | --- |
| 1 Brief | Interpretaciones del prompt: lugar, tono, sujeto y qué forma cada silueta | Catálogo (`cli catalog --for`) + modelo local | Tarjetas de texto + las 3 keys preparadas |
| 2 Lugar | 5 puntos o encuadres candidatos en la ciudad (geocodificación + espacios abiertos + landmarks) | Nominatim (con caché), OSM, catálogo | Mapa o miniatura de arcilla |
| 3 Sujeto | 5 landmarks o presets que encajan | Catálogo + huella de silueta (K0) | Silueta del preset sobre la key |
| 4 Cámara / key-fit | 5 soluciones de `key-fit` o `camera-fit` con distinta semilla o restricción | B: K1 (y K3 cuando exista) | Arcilla 270×480 en las 3 keys, con IoU |
| 5 Composición por planos | 5 combinaciones de recetas de plano | `src/planes_lib` + semillas | Frame en `blocking` |
| 6 Timeline y eventos | 5 timelines (eventos y momentos) | `src/events_lib` + reglas | Tira de tiempos + playblast |
| 7 Look y atmósfera | 5 looks o atmósferas | Presets de looks y atmósferas | **Postproducción sobre la caché de AOVs (solo CPU, en segundos)** |
| 8 Texto | 5 variantes de frase, de tipografía o de posición | Modelo local + plantillas | Frame con texto |
| 9 Sonido | 5 mezclas o ambientes | Parámetros de `src/audio` | Clip de audio |
| 10–11 Render y entrega | Confirmación con coste estimado; hallazgos de `evaluate` como preguntas | `plan-change`, `evaluate` | Contact sheet, hoja A/B |

Más reglas de las rondas:
- **Acciones sobre las propuestas:** «esta», «más como esta» (5 vecinas de la elegida), «mezcla N y M» (fusión de parches si son compatibles), «otra tanda» (otras semillas o restricciones) y **ajuste en texto libre** («más oscuro, los drones antes»). El texto libre se traduce a parche con la capacidad `scene_patch` del modelo local y se valida con `plan-change`.
- **Escalera de coste:** cada propuesta se muestra en el escalón más barato que la distingue (arcilla < blocking < frame final < playblast < post sobre la caché). El render final solo se lanza cuando el usuario lo confirma, viendo el tiempo estimado.
- **Diversidad:** las 5 propuestas tienen que ser distintas de verdad. Usa la métrica de distinción de B (C10) o una distancia simple entre parches o imágenes. Nunca 5 variaciones mínimas de lo mismo.

### 3.3 Preguntas al usuario

- **Un tipo de mensaje común:** pregunta, contexto (imagen o frame si ayuda), opciones (con una recomendada) y respuesta libre opcional.
- **Quién pregunta:**
  - cualquier etapa;
  - los hallazgos de `evaluate`, por ejemplo «el humo tapa el monumento entre 8 y 10 s: ¿menos humo o mover la cámara?»;
  - las decisiones que el pipeline no debe tomar solo: keys definitivas, entregar, usar más GPU;
  - los agentes pequeños cuando la confianza es baja.
- **Al responder,** se reanuda el trabajo bloqueado. Las preguntas pendientes se ven siempre y no bloquean lo que no depende de ellas.
- **Pocas preguntas:** si algo tiene una opción por defecto razonable, se aplica y se dice, no se pregunta.

### 3.4 Los agentes pequeños (siempre que se pueda)

- **Primero lo determinista:** catálogo, solver, semillas, `planes_lib`, `key-fit`. Un LLM nunca hace lo que el código puede calcular.
- **Después, los modelos locales** a través de `src/infer`. Ya están: Ollama, router, presupuestos, validación por esquema, telemetría y el modelo recomendado `qwen3.5:9b` para `scene_patch`. Úsalos para:
  - interpretar el texto libre como parche;
  - describir y titular cada propuesta en una línea;
  - redactar las preguntas;
  - leer siluetas (`silhouette_read`, de B).

  Cada uso es una **capacidad** en `src/infer/capabilities/` con su esquema y su validador. Las capacidades nuevas las propones a B en *Coordinación*, o las añades tú en `src/studio/capabilities/` con el mismo contrato.
- **Claude** (Haiku o Sonnet por API, o Claude Code) solo para lo que un modelo pequeño no resuelve bien según el arnés de evaluación (`cli infer eval`), y con presupuesto declarado. Si no hay API configurada, el estudio funciona igual sin esa parte.
- **Visible:** cada propuesta y cada respuesta indican qué la generó (código, modelo local o Claude) y cuánto costó, a partir de la telemetría de `src/infer`.

## 4. Propiedad de archivos y reglas

- **Tuyo:** `src/studio/`, `web/`, `tests/studio/`, `docs/STUDIO*.md`, y `scenes/<slug>/studio/` como datos de sesión (fuera de git salvo los ejemplos). Dependencias en `src/studio/REQUIREMENTS.txt`; pide a A que las pase a `requirements.txt`.
- **No tocas:** el motor (A) ni los archivos de B (`src/cli.py`, `src/agent`, `src/catalog`, `src/mcp`, `src/infer`, `src/metrics`…). Si necesitas una API nueva (progreso por callback, cancelar, una función pública), pídela en *Coordinación* (`S→A` o `S→B`) y mientras tanto usa la CLI como subproceso.
- **Reglas del proyecto:**
  - sin sobreajuste (nada de lugares en el código);
  - retrocompatible;
  - determinista donde aplique: las propuestas llevan la semilla y se pueden regenerar;
  - GPU compartida (respeta el lease y avisa antes de trabajos largos);
  - nada irreversible ni hacia fuera sin el usuario: no publica en Instagram, no hace push y no borra versiones.
- **Integración:** worktree propio (`git worktree add ../pac-s-<tarea> -b s/<tarea> generator`), tests en verde (salvo los 3 antiguos de `tests/test_pipeline.py`), `merge --no-ff` de tus ramas en `generator`, y commits en inglés que terminan en `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Tests:**
  - el backend se prueba sin GPU (pipeline simulado) y con una escena de humo real opt-in (`PAC_STUDIO=1`);
  - el frontend, al menos con pruebas de la API y una prueba de humo que cargue la página y complete una ronda;
  - si añades Playwright, va en `src/studio/REQUIREMENTS.txt`.

## 5. Orden de trabajo

1. **S1. Análisis** → `docs/STUDIO_ANALISIS.md` (sección 2.5), con peticiones a A y B en *Coordinación*.
2. **S2. Esqueleto:**
   - backend con escenas, estado de sesión, cola de trabajos con lease y SSE;
   - frontend con escena actual, cola y árbol de versiones;
   - abrir una escena existente (`scenes/smoke-barcelona` o `paris-after-collapse`, esta última en solo lectura) y ver sus frames, playblast y manifiesto.
3. **S3. Primer bucle completo de propuestas:** etapa 7 (look y atmósfera), porque es la más barata: 5 looks sobre la caché de AOVs de París, en segundos y sin GPU. Elegir, aplicar, versionar, «más como esta» y texto libre con `scene_patch`.
4. **S4. Preguntas:** bandeja de preguntas y los hallazgos de `evaluate` convertidos en preguntas.
5. **S5. Etapas restantes,** en este orden: 4 (cámara / key-fit), 5 (planos), 6 (timeline), 1–3 (brief, lugar, sujeto: crear un vídeo desde cero), 8–9, y 10–11 con confirmación.
6. **S6. Guía** `docs/STUDIO.md` (cómo arrancarlo y cómo se usa, con capturas) y un vídeo corto o GIF de una sesión completa.

## 6. Cuándo has terminado

- Con `python -m src.studio`, el usuario abre `http://127.0.0.1:<puerto>` y crea un vídeo de punta a punta: sube su prompt y sus tres siluetas, elige entre propuestas en cada etapa, responde las preguntas que surgen y llega a un mp4 entregado y verificado.
- Puede volver atrás en el árbol, ramificar, pedir «más como esta», mezclar y ajustar con texto.
- Cada propuesta indica su coste y qué la generó. Lo barato es barato: arcilla, post sobre la caché o un modelo local.
- La sesión se reanuda tras cerrar el navegador o el servidor.
- `docs/STUDIO.md` está escrito, los tests están en verde y no has tocado el motor ni los archivos de B.
