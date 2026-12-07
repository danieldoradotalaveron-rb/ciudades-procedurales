# Reparto del trabajo: Claude y Codex

> **Estado, 25 oct 2026.** La sesión de Codex se detuvo y no se retomará. Llegó a commitear los nueve paquetes; C8
> (procgen) y el último ajuste de C9 los terminó y commiteó Claude. Los nueve están fusionados en `generator` (merge
> 5afef51) y sus tests pasan. A partir de aquí todo el trabajo restante es de Claude, incluido conectar cada paquete a
> su ranura (tabla *Puntos de encuentro*).
>
> **Piloto cambiado a Barcelona.** C9 (`madrid.json`) y la fuente de Cibeles de C8 quedan como biblioteca; para el piloto
> faltan el perfil `barcelona`, el adaptador ICGC MET 2 m en C1, el mar desde la costa de OSM y el landmark de la Sagrada Família.

Acompaña a [PLAN.md](PLAN.md). Claude se queda con el refactor del motor, que es secuencial y toca los archivos que ya existen. Codex hace paquetes autocontenidos en carpetas nuevas, con contratos de entrada y salida fijados aquí, y Claude los integra cuando llega a la ranura que les corresponde.

## Reglas para no pisarse

1. **Ramas separadas.** Claude trabaja en `generator`. Codex trabaja en su propio worktree (`git worktree add ../pac-codex -b codex/<paquete> generator`), con una rama por paquete y un PR hacia `generator` por cada uno.
2. **Solo archivos nuevos.** Codex crea archivos dentro de las carpetas de su paquete y sus tests en `tests/<área>/`. No modifica nada que ya exista en `src/`, `config/`, `tests/test_pipeline.py`, `requirements.txt`, `README.md` ni `PLAN.md`.
3. **No toca nada de París.** Codex no escribe en `output/`, `renders/`, `previews/`, `assets/`, `scenes/paris-after-collapse/` ni en ningún archivo de referencia dorada de la fase 0.
4. **Sin GPU.** Codex no lanza renders ni carga modelos en GPU. Los tests usan datos sintéticos pequeños y simulan las llamadas HTTP. La GPU es para los renders de Claude y para la puerta «París idéntico».
5. **Dependencias declaradas, no instaladas en el proyecto.** Si un paquete necesita una dependencia nueva, la indica en la descripción del PR y en `<paquete>/REQUIREMENTS.txt`. Claude la pasa a `requirements.txt` al integrar.
6. **Independencia del motor.** Los paquetes de Codex no importan `src.core`, `src.rendering` ni `src.scene`. Reciben datos simples (arrays de numpy, GeoJSON, rutas) y devuelven datos simples o dataclasses propias. Así no dependen del refactor y no se rompen mientras dura.
7. **Cachés fuera del repo.** Las descargas van a `~/.cache/pac/<paquete>/` o a la ruta que reciba la función como parámetro, nunca a `data/`.
8. **Cada paquete se entrega con** un `README.md` corto (contrato, ejemplo, licencias de los datos) y tests que pasan con `pytest tests/<área>` sin red.

## Lo que hace Claude (rama `generator`, en orden)

| # | Trabajo | Fase del plan |
| --- | --- | --- |
| 0 | Crear la rama `generator`. Guardar frames de referencia y el hash del wav, medir si el render es determinista bit a bit y escribir el test dorado | 0 |
| 1 | `geo.py` único, `SceneContext`, carpeta `scenes/<slug>/`, `--scene` / `SCENE`, y mover París a `scenes/paris-after-collapse` sin que cambie ni un bit | 1 |
| 2 | Registro de capas (`Layer`), registro de módulos (`@register`), timeline declarativa, esquema v2 con pydantic y `scene validate` | 2 |
| 3 | Grafo de tareas con caché por contenido, `manifest.json`, versiones, caché de AOVs, playblast `viewport`, `src/cli.py`, `cli serve` | 3 |
| 4 | Generalizar `rave/placement.py` a `src/core/placement.py` y quitar de las capas de París las distancias y nombres de calle fijos | 4 |
| 5 | Integrar los paquetes de Codex en sus ranuras (relieve, alturas, calles, métricas, color, entrega, procgen) | 1–5 |
| 6 | `CLAUDE.md`, las skills por etapa, `new-layer`, catálogo, MCPs `pipeline` y `catalog`; integrar el MCP `infer` y el lease de GPU en `render_all` | 6 |
| 7 | Piloto Barcelona (lugar propuesto: Sagrada Família, por confirmar) | 7 |
| — | Revisar y fusionar los PR de Codex | siempre |

## Lo que hace Codex (en paralelo, desde ya)

Ordenados por lo que necesita antes el piloto. C1, C4, C5, C6, C7 y C9 no dependen de nada y pueden empezar a la vez.

### C1. Repertorio de relieve (DEM) — `src/geo/dem/`

- Adaptadores, por prioridad: CNIG MDT05/MDT02 (lee GeoTIFF locales, porque el centro de descargas no tiene API estable), Copernicus GLO-30 y GLO-90 (bucket S3 público, sin credenciales) y FABDEM (marcado como no comercial).
- `fetch_dtm(bbox_wgs84, sources: list[str], cache_dir) -> Heightfield`, con los campos `array: float32[H, W]`, `res_m`, `origin_lat`, `origin_lon`, `source`, `license`.
- `to_local_grid(hf, origin_lat, origin_lon, extent_m, res_m) -> Heightfield`: reproyección al plano tangente en el origen (x hacia el este, y hacia el norte, en metros).
- `flatten_under_footprints(hf, polygons_local, margin_m)`: rellena bajo las huellas de los edificios interpolando desde el suelo libre y suaviza. Es lo que convierte un DSM en algo usable.
- Tests con un GeoTIFF sintético de 64×64.

### C2. Alturas reales de edificios — `src/geo/heights/`

- Catastro INSPIRE (`numberOfFloorsAboveGround`) y Overture buildings, más imputación con gradient boosting para los huecos (variables: área, perímetro, uso OSM, alturas vecinas, distancia al centro).
- `estimate_heights(footprints_geojson) -> list[{osm_id, height_m, floors, source, confidence}]`.
- Tests con un GeoJSON de 20 huellas inventadas y respuestas HTTP simuladas.

### C3. Grafo de calles — `src/geo/streets.py`

- OSMnx desde un bbox, o desde un `.osm.pbf` o un GeoJSON local.
- `select_streets(graph, highway_classes, min_length_m, name=None) -> list[Polyline]` y `route(graph, a_latlon, b_latlon) -> Polyline`. Las polilíneas van en lat/lon; la conversión a coordenadas locales la hace Claude.

### C4. Métricas perceptuales en el tiempo — `src/metrics/`

- Entrada: una carpeta de PNG (frames) y, opcionalmente, máscaras `.npy` por frame (foco, texto).
- Métricas por frame: energía de movimiento (flujo óptico de OpenCV), parpadeo, saliencia (residuo espectral), histograma Oklab, proporción de oscuros, % visible del foco, solape con las zonas de interfaz, contraste a tamaño de móvil, y la costura del bucle (frame N−1 contra el 0).
- `evaluate(frames_dir, masks, timeline, thresholds) -> {"curves": ..., "findings": [...]}`, con hallazgos en el formato exacto de la sección *Hallazgos localizados* de PLAN.md (sin `suggested_patch`, que lo rellena Claude).
- CLI: `python -m src.metrics <frames_dir> --out report.json`.

### C5. Entrega y QC — `src/deliver/` y `presets/deliver/`

- `probe(path) -> dict` (ffprobe en JSON) y `check_profile(probe, profile) -> list[Issue]`.
- Perfiles en JSON: `ig_story_reel` (1080×1920, 30 fps, H.264 + AAC, bt709), `youtube_16x9`, `tiktok`, `gif_loop`.
- Máscaras de interfaz de Instagram para Reels y Stories, como rectángulos normalizados en JSON y como PNG de 1080×1920.

### C6. Color y paletas — `src/post/colour/`

- Funciones puras de numpy sobre imágenes lineales `float32[H, W, 3]`: tonemap ACES (fitted), ASC CDL, lectura de `.cube` y aplicación tetraédrica de LUT 3D, lectura de paletas `.hex` y `.gpl`, gradient map (`ramp`) y paleta a partir de una imagen (k-means en Oklab).
- No toca `src/compositor/`. Claude las conecta como módulos de postpro y de estilo.

### C7. Infraestructura de inferencia delegada — `src/infer/`

- Pasos 1 y 3 de la sección *Integración por pasos* de PLAN.md: adaptador OpenAI-compatible (Ollama primero), `capabilities/*.toml`, router por política (máx. 2 reintentos, presupuesto, sin escalar por su cuenta), validación por esquema, telemetría JSONL, la capacidad `echo_structured`, el esqueleto del arnés `infer eval` y el servidor MCP `infer` (`infer_capabilities`, `infer_run`, `infer_report`).
- Lease de GPU: solo la API (`acquire_gpu(kind, vram_mb)`, con un lock de archivo). Claude la integra en `render_all`.
- Tests con el servidor HTTP simulado. No se carga ningún modelo real hasta que Claude lo indique.

### C8. Generadores procedurales — `src/procgen/` (empezar cuando C1 y C6 estén entregados)

- SDF + marching cubes (scikit-image) para la Fuente de Cibeles; gramática de volumetría y tejados por región.
- Salida: `Mesh(positions float32[N, 3], normals, faces int32[M, 3], material: str)`, en metros, con Z hacia arriba y el origen en la base. `src/architecture/eiffel.py` sirve de referencia de solo lectura para la escala y el nivel de detalle.

### C9. Perfil regional de Madrid — `presets/regions/`

- `madrid.json` y su esquema: estilo de bloque y tejados, alturas típicas por uso cuando OSM no trae `height`, anchos de calle por clase, especies y marcos de arbolado, mobiliario, idioma y tipografía de la señalética, y temperatura de color del alumbrado.
- Cada valor lleva su fuente en un campo `_sources`. Solo datos; nada de código del motor.

## Puntos de encuentro

| Cuando Claude llega a… | Integra |
| --- | --- |
| Fase 1 (`place`) | C1, C2, C3, C9 |
| Fase 3 (AOVs, QC) | C4, C5 |
| Fase 2–3 (módulos de postpro y estilo) | C6 |
| Fase 5 | C8 |
| Fase 6 | C7 |

Si al integrar hace falta cambiar un contrato, Claude edita este archivo y avisa en el PR correspondiente. Codex no cambia un contrato por su cuenta: si lo necesita, lo propone en su PR.
