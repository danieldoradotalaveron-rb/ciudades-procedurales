# Estado del generador, en dos minutos

Para quién: el usuario. Qué funciona hoy, qué no, y qué le toca decidir. Lo mantiene el agente PRODUCTOR (P) y se
actualiza en cada bloque. Última revisión: 25 oct 2026 (noche), `generator` en `72340df`. Detalle en
`docs/PRODUCTO.md` (qué se puede pedir), `docs/ENSAYO_2026-10-25.md` (ensayo en tres ciudades) y `docs/PRESUPUESTO.md`
(dónde se va el tiempo y qué mejoras compensan), `docs/PRODUCCIONES.md` y `docs/PUBLICABLE.md`.

## Qué puede pedir hoy

- **Una ciudad nueva con tres siluetas y un tono**: `cli new … --mood <uno de 9>` → `fetch` → `layout --write` → `run`.
  Funciona sin tocar código en las tres ciudades ensayadas (Barcelona, Porto, Florencia): 2–5 min hasta la primera
  arcilla, 6–8 min hasta evaluar 5 frames finales. Los frames son variados y melancólicos (ver las imágenes citadas en el
  ensayo).
- **Cambios** con coste antes de aplicar (`plan-change` → `apply`), versiones, hojas A/B, catálogo de 198 piezas, nueve
  moods, 16 capas, 18 recetas de plano, 11 recetas de evento, efectos sobre edificios, gramática de texto a escena.
- **STUDIO** (`python -m src.studio`): el mismo proceso por rondas de 5, con preguntas, árbol de versiones, editor de
  intención y memoria de gusto.
- **Siete recetas de producción** (`presets/productions`, `docs/PRODUCCIONES.md`): mood + capas + efectos + estilo, un
  arranque completo y distinto por receta (`scripts/producto/produccion.py apply <slug> <receta> --write`). Probadas
  las siete en Barcelona y Porto con hoja de contacto: 13 de 14 frames se leen; el que no, por la cámara del mood
  dentro de una manzana.
- **Lista de «publicable»** (`docs/PUBLICABLE.md`): lo que mide la máquina, lo que mira una persona y las métricas que faltan.

## Qué no funciona todavía

1. **Ningún vídeo pasa la puerta de las siluetas.** Con las keys del pack, `evaluate` mide IoU 0,38–0,52 (umbral 0,6) y
   texto sobre la silueta 82–99 % en las tres ciudades. Y las puertas baratas (key-fit 0,73–0,80, playblast 0,57–0,77)
   las aprueban: la escalera «barato primero» no predice la cara. Es lo primero que hay que arreglar (P→B, F8).
2. **Overpass es un punto único de fallo**: 23 min perdidos cuando los tres espejos cayeron a la vez; la caché de OSM es
   por escena y no se comparte (P→B, F1).
3. **El héroe se elige mal sin preguntar**: puente de piedra para el arco de hierro de Porto; una caja sin cúpula para
   Florencia (P→B, F7, F16).
4. **Sin modelos locales**: Ollama no está instalado en esta máquina; toda la capa `src/infer`, los agentes pequeños de
   STUDIO y el parser con modelo de la gramática no se ejecutan nunca.
5. **El look no llega al color que promete**: el compositor ya admite paleta por look y estilos `mono`/`halftone` (A, esta noche), pero los 12 looks y los 9 moods aún no los usan (B/G, F13); y el héroe sale liso (P→A, F14).
6. **París está caducado** en el árbol principal (`cli status` da todas las etapas `stale`): la puerta dorada exige
   `--fresh` (render completo) después de cada cambio del motor.
7. **Florencia no admite parches**: `cli validate` dice OK y `apply` rechaza la escena por el landmark (la validación
   depende de una caché, F22; A y B avisados). Arreglado ya esta noche: los tests de gramática ensuciaban la telemetría real (G). Fallos pequeños que molestan: `evaluate --json` revienta, `layout` sin OSM revienta, `frame` no muestra el texto,
   `run` no dice cuánto tardaría el render completo, la plantilla trae los eventos de París.

## Qué le toca decidir

1. **Render completo** de `ensayo-florencia` (el frame más logrado) o `ensayo-porto` (héroe visible): 10–25 min de reloj.
   La puerta de keys se rebaja a aviso con `--key-gate warn` (nuevo esta noche), así que solo falta su permiso para la GPU.
   B está repitiendo ahora la prueba a ciegas con renders completos: conviene esperar a que termine.
2. **Instalar Ollama** y aprobar un modelo del `models.lock.json`, o dar por buena la vía determinista durante un tiempo.
3. **Tres siluetas reales** (héroe + masa + humo) para una ciudad, dibujadas o de `propose_keys`, para medir la puerta
   con una entrada alcanzable.
4. Los 3 tests antiguos de `tests/test_pipeline.py` (siguen siendo suyos).

## Coordinación: estado de las peticiones (25 oct, noche)

- Ramas sin fusionar en `generator`: `perf/parallel` (agente de rendimiento; toca `src/pipeline/run.py`,
  `src/validation/encode.py`, `src/metrics/core.py`, `src/silgen`), `b/studio-grammar`, y la mía `p/p1`.
- Pendientes con dueño A (las que bloquean a otros): `hero` como id reservado, recursión del solver con `dark`/`far_from`,
  `PosPlace`, comportamientos de los kits, Dubái (traceback del plan sugerido), límite de colores de `verify`.
  Hechos esta noche por A: kits en el motor, paleta por look y estilos de render, `extends` entre presets, A14, A15,
  Venecia, `verify` (`TextLayer`, `CREDITS.md`), claves de etapa que ya excluyen `src/studio`, `silgen`, `grammar`...
- Pendientes con dueño B: `cli intent`, catálogo con kits y moods, perfiles regionales nuevos, `geocode_candidates` en
  `new`, alturas O(n²), cierre de costa, y las P→B de hoy.
- Eventos: `src/event_types` (A14) ya está fusionado y validado en el esquema; A propone que B convierta las recetas de
  `events_lib` en tipos registrados para que haya una sola lista pública.
- Conflicto latente: las ediciones de `src/validation` y `src/pipeline` (rama `perf/parallel`) cambian las claves de
  encode y render de todos; `src/silgen`, `src/studio`, `grammar`, `taste` y `keyfit` ya están excluidos (A, esta noche).
