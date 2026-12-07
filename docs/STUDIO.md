# Estudio: la interfaz web interactiva

Una aplicación local para crear un vídeo de punta a punta eligiendo. En cada etapa el sistema propone **cinco
posibilidades** baratas; dices «esta», y sobre esa continúa el trabajo. Si necesita algo, **te lo pregunta**.
No reimplementa el pipeline: orquesta `src/cli`, `src/agent`, `src/pipeline` e `src/infer`.

![Una sesión](studio/sesion.gif)

## Arrancar

```bash
python -m src.studio                 # http://127.0.0.1:8765, solo en este ordenador
python -m src.studio --port 9000
python -m src.studio --host 0.0.0.0  # SOLO si quieres verlo desde el móvil en tu red; no hay autenticación
```

Dependencias (`src/studio/REQUIREMENTS.txt`): `fastapi`, `uvicorn` (y `httpx`, `playwright` para los tests). La
interfaz son HTML, CSS y módulos ES sin paso de build, servidos desde `web/`.

La sesión vive en archivos, en `scenes/<slug>/studio/` (fuera de git): cierra el navegador o el servidor y al volver
todo sigue donde estaba.

## La pantalla

![La escena](studio/01-escena.png)

- **Escena actual** (arriba a la izquierda): el frame final, el playblast, las keys, las previsualizaciones, las hojas de
  evaluación y el sonido. La **línea de tiempo** marca los eventos (gris) y las keys (ámbar); pulsa para saltar a un frame.
  Debajo, el estado de cada etapa (qué hay en caché y con qué clave) y los botones de acciones: validar, datos OSM,
  playblast, frame de arcilla, post.
- **Propuestas** (debajo): la ronda de la etapa elegida.
- **Preguntas, Versiones y Cola** (columna derecha).

París (`paris-after-collapse`) es **de solo lectura**: puedes explorarla y **bifurcarla** con un botón (`paris-after-collapse-studio`,
con enlaces a sus cachés; su clave de render y de post son idénticas, así que reutiliza el AOV sin tocar nada).

## El ciclo

```
estado actual ─► 5 propuestas baratas ─► eliges ─► el parche se aplica, se valida y se versiona ─► nuevo estado
                       ▲  «más como esta» · «mezclar 2» · «otra tanda» · ajuste en texto libre
```

![Ronda de looks](studio/02-ronda-looks.png)

Cada tarjeta dice qué cambia, **qué se rehace y cuánto cuesta** (de `plan-change` y los `s_per_frame` del manifiesto) y
**qué la generó** (código, modelo local o Claude) con su tiempo.

- **Esta**: aplica el parche (`apply`: validado, anotado en `brief.md`, copia en `patches/`) y crea un nodo del árbol.
  Si rehace el render, pide confirmación con el coste.
- **Más como esta**: cinco vecinas de la elegida (variaciones acotadas, deterministas con la semilla).
- **Mezclar**: marca dos tarjetas. En looks se mezclan los valores; en las demás etapas se funden los parches y, si
  tocan lo mismo con valores distintos, se dice cuáles chocan y no se mezcla.
- **Otra tanda**: otras semillas, sin repetir nada ya mostrado.
- **Texto libre** («más oscuro, menos contraste»): la capacidad `scene_patch` del modelo local lo convierte en parche y
  `plan-change` lo valida antes de mostrarlo. Necesita Ollama; sin él, esa parte avisa y el resto funciona.

![Más como esta](studio/03-mas-como-esta.png)

Las cinco son **distintas de verdad**: se generan ~12–20 candidatas y se eligen cinco por distancia máxima entre sus
miniaturas (la primera, la más lejana al estado actual).

## Las etapas

| Etapa | Qué se propone | Con qué | Cómo se ve | Coste de la ronda |
| --- | --- | --- | --- | --- |
| 1 Brief | looks que piden el prompt | catálogo (TF-IDF) | tarjeta de texto | ms |
| 2 Lugar | hasta 8 candidatos de Nominatim | geocodificación con caché | tarjeta con coordenadas | red, 1 petición/s |
| 3 Sujeto | landmarks que encajan | catálogo + solape de forma con la key 1 | silueta del preset junto a la key | ms |
| 4 Cámara | 5 encuadres que ajustan las 3 siluetas | `camera_fit` de B, varias semillas | siluetas sobre las keys, con IoU (proxy; el frame de arcilla real es un botón) | decenas de s a minutos |
| 5 Planos | combinaciones de recetas `planes_lib` | `planes_lib` + escena de previsualización | frame de arcilla real de cada una | GPU, ~10 s por tarjeta |
| 6 Timeline | eventos de `presets/events` anclados a keys y huecos | `events_lib` | tira de tiempos con la envolvente | ms |
| 7 Look | presets, mezclas y variantes | postproceso sobre la caché de AOVs | frames reales a 270 px | **segundos, solo CPU** |
| 8 Texto | posición y tamaño en la zona segura | reglas + post sobre la caché | frames reales con el texto | segundos, CPU |
| 9 Sonido | audio con la mezcla actual y su sonoridad | `src.audio.synth` | reproductor + LUFS y pico | CPU |
| 10–11 Render y entrega | una pregunta con el tiempo estimado | `plan-change`, `evaluate` | hojas de siluetas, A/B y contact sheet | GPU / CPU |

![Cámara](studio/06-camara.png)
![Timeline](studio/07-timeline.png)
![Planos](studio/08-planos.png)

### Un vídeo desde cero

**Nuevo vídeo** abre el asistente: nombre, prompt y las tres siluetas (subidas desde el navegador). Tres rondas
(brief, lugar, sujeto) y **Crear la escena**, que lanza `cli new` con lo elegido. Los borradores viven en
`scenes/_drafts/<slug>/` y también tienen árbol: puedes volver atrás.

## Preguntas

Un solo tipo de mensaje: pregunta, contexto (el frame del hallazgo), opciones (con una recomendada ★, con su coste) y
respuesta libre. Vienen de:

- los **hallazgos de `evaluate`** (botón *Evaluar*): como mucho 3 abiertas a la vez, las más graves primero; las de
  severidad baja solo se anotan; lo ya respondido no se vuelve a preguntar. Una grave **bloquea la entrega** hasta que se
  responde;
- las decisiones que el pipeline no toma solo: **Render…** y **Entregar…** son preguntas con el tiempo estimado; al
  responder «sí» se reanuda el trabajo bloqueado;
- los agentes pequeños cuando su confianza es baja (`questions.ask_low_confidence`).

Responder puede aplicar un parche (queda como decisión del árbol), lanzar el trabajo que esperaba o abrir una ronda a partir
del texto que escribas.

## Árbol de versiones

Cada elección es un nodo (`decisions.jsonl`) con su parche, la ronda y la propuesta, y una **copia de `scene.json`**
(`states/<id>.json`, unos KB). Pulsar un nodo restaura esa copia (validada) y lo siguiente que elijas abre **otra rama**.
`cli version` (que fija cachés de varios GB) se reserva para el cierre de etapa y la entrega.

## Agentes pequeños

Primero lo determinista (catálogo, solver, semillas, `planes_lib`, `camera_fit`). Después, modelos locales por
`src/infer` (`scene_patch`, `qwen3.5:9b`), siempre tras un contrato con esquema y validador. Claude solo si un modelo pequeño
no basta y con presupuesto declarado; sin API configurada, el estudio funciona igual. Cada propuesta indica quién la generó y
qué costó.

## Cola de trabajos

Un carril de **GPU** (con el lease de `src/infer/gpu.py`) y otro de **CPU**, progreso en vivo (SSE), cancelar en cualquier
momento (mata también el pool de render). Solo se aceptan tipos de trabajo de una lista fija; el render y la entrega
exigen confirmar con la estimación. **Nada sale fuera**: no publica, no hace push y no borra versiones.

## Archivos de una sesión

```
scenes/<slug>/studio/
  decisions.jsonl   nodos del árbol (id, padre, etapa, ronda, parche, quién, coste)
  head.json         el nodo actual
  states/<id>.json  scene.json de cada nodo
  questions.jsonl   preguntas y respuestas
  proposals/<ronda>/round.json  y  <n>/proposal.json   las cinco, con su semilla
  thumbcache/       miniaturas (clave: escena + AOV + parche + frame)
  jobs.jsonl        trabajos terminados
```

## Tests

```bash
python -m pytest tests/studio -q                      # sin GPU: pipeline simulado, API, rondas, preguntas, navegador
PAC_STUDIO=1 python tests/studio/capture_docs.py URL  # regenera las capturas y el GIF sobre escenas reales
```

La prueba de navegador (Chromium con Playwright, `PAC_CHROMIUM` o `/snap/bin/chromium`) carga la página y completa una
ronda del asistente.

## Límites conocidos

- Los looks de `presets/looks` cambian valor, contraste y reparto de color, pero el compositor ajusta a una paleta fija;
  por eso las cinco de una ronda se parecen más de lo ideal (limitación de motor anotada en *Coordinación*).
- La cámara se previsualiza con el proxy de siluetas de `camera_fit`, no con arcilla real; con la máquina cargada, una
  ronda tarda varios minutos.
- Planos: solo se ofrecen los detalles y capas que el motor consume hoy; personas y eventos de las recetas esperan a A11/A14.
- Sonido: hay vista previa y medida, pero no variantes de mezcla; hace falta una API de mezcla en memoria (petición S→A).
- El texto libre y los títulos con modelo necesitan Ollama (no probado aquí contra un modelo real; se prueba con un
  modelo simulado).
