# Segunda sesión de Claude: puesta al día y tareas

Este archivo es tuyo: marca las tareas, añade notas y escribe aquí los hallazgos. La sesión principal no lo edita, salvo esta vez: el usuario pidió añadir la *Regla contra el sobreajuste* y la tarea S8.

## Regla contra el sobreajuste (para los dos agentes)

Es una decisión del usuario y prevalece sobre cualquier tarea de este archivo. Está escrita también en PLAN.md (*Regla contra el sobreajuste*).

- **Barcelona es la prueba del generador, no su objetivo.** La meta es generar cualquier ciudad o idea sin que un agente programe piezas grandes por petición.
- **Lo propio de un lugar es dato.** Medidas, alturas, estilos, monumentos y nombres van en `presets/` (regiones, landmarks) o en `scene.json`. En el código no puede aparecer ninguna ciudad, monumento ni calle: ni en nombres de función, de archivo o de clase, ni en valores por defecto.
- **El código nuevo es genérico.** Tiene que servir, cambiando solo parámetros, para al menos otros dos lugares o ideas distintos del que lo motivó. Si no puedes nombrar esos dos casos, la pieza está sobreajustada.
- **Excepción razonable:** los adaptadores de un proveedor de datos (ICGC, IGN, USGS…) sirven para todo su territorio, así que S3 está bien.
- **Antes de dar una tarea por cerrada,** busca en tu diff nombres propios de lugares (`grep -i "barcelona\|sagrada\|eixample\|cibeles\|madrid\|paris"` en `src/`). Solo pueden aparecer en docstrings como ejemplo, nunca en la lógica.

## Ponte al día (en este orden)

1. [PLAN.md](PLAN.md). Es la arquitectura del generador. Lee entero *Resumen*, *Principios de producción*, *Entrada obligatoria: tres siluetas clave*, *Evaluación técnica y perceptual en el tiempo* y *Generalizar entre ciudades*. El piloto es **Barcelona** (lugar propuesto: la Sagrada Família sobre el Eixample, pendiente de confirmar).
2. [WORKSPLIT.md](WORKSPLIT.md). Cuenta cómo se repartió el trabajo con Codex. Los nueve paquetes C1–C9 ya están fusionados en `generator`, y en tu trabajo se aplican las mismas reglas.
3. `git log --oneline master..generator`. Ahí está el historial del refactor: fase 0 (puerta dorada), fase 1 (`scenes/<slug>/`, `src/core/scene.py`, `src/core/geo.py`) y fase 2 (timeline, registro de capas, registro de módulos, validación v2).
4. [tests/golden/README.md](tests/golden/README.md). Explica la regla que protege todo: París tiene que renderizar bit a bit idéntico. La comprueba `python -m src.validation.golden check`.
5. Los README de los paquetes que vas a tocar: `src/metrics/`, `src/geo/dem/`, `src/procgen/` y `presets/regions/`.

## Reglas para no chocar con la sesión principal

La sesión principal sigue con el refactor del motor en la rama `generator` (fases 2–5). Para no pisaros:

- **Tu worktree.** `git worktree add ../pac-s2 -b s2/<tarea> generator`, con una rama por tarea. No hagas commits en `generator` ni fusiones en ella; la sesión principal integra tus ramas.
- **Lo que no tocas.** Ningún archivo del motor: `src/render_frame.py`, `src/render_all.py`, `src/core/`, `src/scene/`, `src/layers/`, `src/modules.py`, `src/timeline.py`, `src/events.py`, ni los sistemas de capas (`src/fire`, `src/crowds`, `src/rave`…). Tampoco `scenes/paris-after-collapse/`, `requirements.txt`, `tests/test_pipeline.py`, `PLAN.md` ni `WORKSPLIT.md`.
- **Lo que sí puedes tocar.** Solo los paquetes de cada tarea (`src/metrics/`, `src/geo/dem/`, `src/geo/coast.py`, `src/procgen/`, `presets/regions/`) y sus tests en `tests/<área>/`. Esos paquetes no importan `src.core`, `src.scene` ni `src.rendering`: reciben y devuelven datos simples.
- **Sin GPU.** No lances renders ni `golden check`, porque la GPU es de la sesión principal. Tampoco cargues modelos en ella.
- **Python.** Usa el `.venv` del repo. Los tests se lanzan con `PYTHONPATH= python -m pytest tests/<área>`; el `PYTHONPATH= ` es obligatorio porque el ROS del sistema rompe pytest. Para dependencias pesadas que no estén en el `.venv` (rasterio, scikit-image, shapely…), usa `uv run --no-project --with <paquete> --with pytest python -m pytest …` y no las instales en el `.venv`. Si un paquete necesita una dependencia nueva, apúntala en su `REQUIREMENTS.txt`.
- **Descargas.** Fuera del repo, en `~/.cache/pac/<paquete>/`. Los tests no usan red: trabajan con datos sintéticos o con respuestas simuladas.
- **Contratos.** Si una tarea necesita cambiar un contrato de este archivo, propónlo aquí en *Notas*. No lo cambies por tu cuenta.
- **Al cerrar cada tarea:** un commit en su rama, los tests en verde y una línea en *Estado* con la rama y el hash.

## Tareas

Están ordenadas por lo que necesita antes el piloto. S1, S3, S4 y S5 son independientes entre sí.

### S1. Métrica de siluetas clave (`src/metrics/silhouette.py`)

Implementa la tabla *Cómo se comprueba* de la sección *Entrada obligatoria* de PLAN.md:

- `key_mask(frame_rgb, phone_width=360) -> bool[H, W]`. Reduce el frame a tamaño de móvil y aplica Otsu sobre la luminancia, con un desenfoque de 2 px.
- `key_iou(frame_rgb, key_mask, polarity="figure") -> {"iou", "polarity_used"}`. Con `figure`, el negro de la key se compara con la parte oscura del frame. Con `void`, con la parte clara. Si la polaridad no viene dada, se elige la que mejor encaja y se informa de cuál fue.
- `evaluate_keys(frames_dir, keys, fps, text_mask=None) -> {"keys": [...], "findings": [...]}`. Calcula el IoU en el frame de cada key, el mínimo en ±0,3 s y el solape del texto con el negro. Usa los umbrales iniciales de PLAN.md (0,6 / 0,5 / 5 %). Los hallazgos van en el mismo formato que los de `src/metrics` (`time_range_s`, `component: "keys"`, `severity`, `evidence`).
- La key se lee con el contrato de `src/scene/keys.py::load_key` (negro < 128 = silueta). Copia esa lógica, no importes `src.scene`.
- Añade un subcomando al CLI del paquete: `python -m src.metrics keys <frames_dir> --keys k1.png@2.5,k2.png@8.6,k3.png@12.4`.
- Tests sintéticos: un frame que encaja (IoU ≈ 1), otro desplazado (IoU bajo), el caso `void` y el solape con el texto.

### S2. Hoja de siluetas (`src/metrics/silhouette_sheet.py`)

Depende de S1. Genera un PNG por versión: tres filas (una por key) y tres columnas (silueta entregada, máscara medida, frame), con el IoU rotulado. Debe leerse en un móvil. Haz el test con datos sintéticos.

### S3. Relieve de Cataluña: adaptador ICGC MET 2 m (`src/geo/dem/`)

- Antes de escribir código, averigua el servicio vigente del Institut Cartogràfic i Geològic de Catalunya para el modelo de elevaciones del terreno de 2 m (DTM; descarga o WCS). Confirma también la licencia: el plan asume CC BY 4.0. Anota la fuente y la fecha en el README del paquete.
- Añade la fuente `icgc_met2` a la cadena de prioridad de `fetch_dtm`, por delante de `cnig_mdt05`, con el mismo `Heightfield` de salida y con la licencia en el resultado.
- Los tests no usan red y simulan el transporte, como los de Copernicus.

### S4. Mar a partir de la costa de OSM (`src/geo/coast.py`)

Barcelona tiene mar y no río. El relieve de hoy talla el agua a partir de los polígonos `natural=water` de los features de la escena (ver `RiverDistance` en `src/core/geo.py`, solo para leer).

- `sea_polygons(coastline_ways, bbox_local) -> list[ring]`. Une las líneas `natural=coastline` que tocan el bbox y las cierra contra el borde del bbox, con el agua a la derecha del sentido de la línea, que es la convención de OSM. Devuelve anillos en coordenadas locales.
- `as_water_features(rings) -> list[feature]`. Los devuelve en el formato de `features_local.json` (`{"type": "way", "tags": {"natural": "water", "source": "coastline"}, "coords": [...]}`), para que el motor los use sin cambios.
- Tests con costas sintéticas: una línea recta, una bahía, una costa que entra y sale del bbox, y un sentido invertido que debe detectarse.

### S5. Perfil regional `presets/regions/barcelona.json`

- Sigue el esquema `region.schema.json` y la forma de `madrid.json`, con un `_sources` por campo. Si una cifra es una convención de producción y no un dato oficial, márcala como tal.
- Lo esencial del Eixample: manzanas de 113,3 m entre ejes, calles de 20 m, chaflanes de unos 20 m a 45°, alturas típicas por planta y uso, arbolado (plátano de sombra) y alumbrado.
- Si el esquema no admite el estilo de bloque `ensanche` con su geometría (chaflán, patio de manzana), propón la ampliación en *Notas* y añádela al esquema en tu rama. El esquema es de este paquete.
- El test valida con `jsonschema` (con `uv run --with jsonschema`), igual que el de Madrid.

### S6. Generadores para Barcelona (`src/procgen/`)

Depende de S5 para la manzana.

- `ensanche_block(params) -> Mesh`. Manzana achaflanada con patio interior y alturas por parcela, siguiendo el contrato `Mesh` del paquete. Va en `grammar.py` o en un archivo nuevo.
- `basilica.py`, el landmark de la Sagrada Família: las 18 torres (Jesucristo ≈ 172,5 m, María, los evangelistas, los apóstoles) como SDF + marching cubes. Lo que importa es la silueta a 1 km. El detalle de fachada no se nota a 540×960. Documenta las fuentes de las alturas.
- Los tests comprueban el contrato de malla, el determinismo, la altura máxima y la base en z = 0, igual que los de Cibeles.

### S8. Generalizar S6 (prioritaria: va antes que S7)

S6 funciona, pero está sobreajustada: `basilica.py` solo hace la Sagrada Família y `ensanche_block` solo el Eixample. Rehazla en ramas nuevas (`s2/s8-block` y `s2/s8-spires`), partiendo de `s2/s6`:

- **Manzana de cuadrícula genérica.** `grid_block(params) -> Mesh`, con chaflán (0 = esquina recta), patio interior (opcional, con fracción construida y retranqueo), número de parcelas, fondo edificable y alturas o plantas por parcela con su variación. El Eixample es un juego de parámetros que sale del perfil `barcelona.json` (`from_profile` sigue valiendo). Con otros parámetros, el mismo generador debe hacer al menos una manzana de cuadrícula sin chaflán ni patio (tipo Manhattan) y una manzana cerrada con patio sin chaflán (tipo ensanche de otras ciudades). Los tests cubren los tres casos.
- **Agrupación de torres o agujas genérica.** `spire_cluster(spec) -> Mesh`. El spec es una lista de torres (posición, altura, radio en la base y en la cúspide, perfil de la sección, remate) más un cuerpo base opcional (planta extruida o naves). La Sagrada Família pasa a ser datos en `presets/landmarks/sagrada_familia.json`, con sus fuentes y las discrepancias de altura que ya anotaste. Con otros datos, el mismo generador debe hacer al menos una catedral gótica de dos torres y una agrupación de rascacielos. Cada uno es un preset de test, sin código propio.
- **Fuera los nombres propios.** Borra `basilica.py` y `ensanche_block`, o déjalos como envoltorios finos y obsoletos que llaman al genérico con el preset; mejor borrarlos. Ningún nombre de lugar en el código.
- **Contrato del perfil regional.** Se aprueba tu propuesta: renombra `furniture.preferred_cibeles_unit` a `furniture.preferred_unit` en el esquema, en `madrid.json` y en `barcelona.json`.
- Los tests comprueban el contrato de malla y el determinismo, y que cada preset da su silueta: altura máxima y número de torres.

### S7 (opcional, sin commit). Extracto OSM de Barcelona para probar S4 y S6

Con un script propio fuera del repo, descarga de Overpass la costa y los edificios del entorno de la Sagrada Família y la Barceloneta a `~/.cache/pac/barcelona/`. Úsalo para validar S4 con datos reales y anota aquí qué encontraste. La escena `scenes/barcelona-…` la crea la sesión principal en la fase 7.

### Fuera de tu alcance (decisión del usuario)

- Los tres tests de `tests/test_pipeline.py` que ya fallaban antes del refactor (`ground_function_consistency`, `rave_layer`, `multilingual_text_layer`) y el fallo de `verify` en «distinct colours in hero still». Arreglarlos implica decidir si cambian los tests o el look de París.

## Estado

| Tarea | Rama | Commit | Notas |
| --- | --- | --- | --- |
| S1 | s2/s1 | eba555b | hecho, 14 tests de metrics en verde. `polarity` ausente = mejor ajuste |
| S2 | s2/s2 | 8997f4b | hecho; encima de s2/s1 (fusionar primero s1) |
| S3 | s2/s3 | 49b77d1 | hecho, 12 tests (necesitan rasterio vía uv; en el .venv se saltan). Sin red: la descarga real no se ha probado. CC BY 4.0 confirmada. Ver Notas |
| S4 | s2/s4 | fa135e6 | hecho, 13 tests. Para Barcelona pasar `sea_point` (el sentido invertido uniforme no se detecta sin pista). Islas ccw se descartan |
| S5 | s2/s5 | 01fc773 | hecho. Esquema ampliado con `architecture.block_geometry` (opcional; Madrid sigue validando). Ver Notas |
| S6 | s2/s6 | 136c7eb | hecho, sobre s2/s5; 34 tests en procgen+regions con uv (scikit-image). Ver Notas. **Sobreajustada: se sustituye por S8, no se fusiona tal cual** |
| S8 | s2/s8-block, s2/s8-spires | 0bd188a, 020faea | hecho (36 y 34 tests con uv). Ramas desde s2/s6; fusionar solo estas dos, no s2/s6. Ver Notas |
| S7 | — | — | |

## Notas

- **S3, aviso.** No hay WCS para el MET 2 m (el WCS del ICGC solo cubre 5 y 15 m). El adaptador recorta con lecturas por rango del GeoTIFF de 2 m (~30 GB, LiDAR 2008-2011, EPSG:25831); no se ha comprobado que esté optimizado en la nube. Si es lento, descargar la zona con el visor del ICGC y usar `icgc_met2:/ruta`. El WMS `icgc_mdt2m` y el producto `met2_ETRS89` se retiran el 2026-10-31. Hay datos de 1 m (2021-2023) en el mismo directorio: un `icgc_met1` sería mejor para Barcelona.
- **S5, esquema.** Propuesta ya aplicada en `s2/s5`: `architecture.block_geometry` (estilo, paso de malla, lado de manzana, calle, chaflán, patio, plantas). Sugiero renombrar el campo obligatorio `furniture.preferred_cibeles_unit`, que es de Madrid, a `preferred_landmark_unit` (Barcelona usa `"eixample"`). No se ha hecho: toca el contrato.
- **S5, datos.** Confirmados: manzana de 113,3 m, calles de ~20 m, chaflán a 45°. El lado del chaflán de 20 m es convención de producción (una fuente da 15 m). Paso de malla 133,3 m. Sin fuente y marcados como convención: patio (0,7 construido, retranqueo 16 m), fachada de parcela, alturas, arbolado y alumbrado.
- **S6, basílica.** Las alturas de los apóstoles discrepan ~10 m entre fuentes: 98,5 y 107 m para las ocho torres de Natividad y Pasión, 120 m para las cuatro de Gloria sin construir. Jesucristo 172,5 m (con la cruz de 17 m), María 138, evangelistas 135. La cruz se engrosa a 1,4 m para sobrevivir a marching cubes; con la rejilla de test la malla llega a ~162 m, y con la de por defecto puede perder hasta un paso de rejilla en las puntas. La planta de las torres y las naves son esquemáticas.
- **S6, manzana.** Parcelas entre dos octógonos, sin volumen dentro del patio. Añadido `EnsancheParameters.from_profile`.
- **Orden de fusión:** s1 → s2 (encima de s1); s5 → s6 (encima de s5); s3 y s4 sueltas.
- **S8, fusión.** `s2/s8-block` y `s2/s8-spires` parten de `s2/s6` (que incluye `s2/s5`), así que la fusión trae también S5. Ambas editan `src/procgen/__init__.py` y `src/procgen/README.md`: conflicto pequeño. `s2/s6` en sí no se fusiona.
- **S8, grid_block.** `GridBlockParameters.from_profile(profile)` lee el perfil regional; `ensanche.py` borrado sin envoltorio. Presets de test en `tests/procgen/data/grid_block_presets.json` (tipo Eixample, tipo Manhattan, manzana cerrada con patio sin chaflán). Rename `furniture.preferred_unit` hecho; ningún archivo del motor lo leía.
- **S8, spire_cluster.** `spec` es un dict (torres con posición, altura, radios, sección, remate; cuerpo base con `box` o `extrude`). Datos de la Sagrada Família en `presets/landmarks/sagrada_familia.json` con fuentes y discrepancias. Presets de test: catedral de dos torres (69 m) y cuatro rascacielos (300 m). `basilica.py` borrado.
- **Pendiente de nombres propios.** `src/procgen/cibeles.py` (`CibelesParameters`, material `cibeles_stone`) y el encabezado «## Barcelona» del README de `procgen` siguen nombrando lugares; el primero es anterior a S6. `PLAN.md` menciona una capa `basilica_towers`, que ahora sería `spire_cluster` con el preset: lo cambia la sesión principal.
- **S7, hallazgos (datos reales de Overpass, 2026-10-25).** Extractos en `~/.cache/pac/barcelona/`: 62 vías de costa, 7180 edificios en torno a la Sagrada Família y 2425 en la Barceloneta. `sea_polygons` une las 62 vías en una cadena y 5 anillos cerrados, y con `sea_point` da el mar correcto. Bug encontrado y corregido en `b/coast-hint`: una pista fuera del bbox volteaba una costa correcta. Limitaciones que siguen: sin pista, una costa invertida se acepta en silencio; los 5 anillos cerrados son islas o espigones del puerto (el mayor, 0,68 km²) y se descartan, así que el motor los pinta como mar. Edificios: el `height` solo está en el 0,1 % (Sagrada) y el 3 % (Barceloneta); `building:levels` en el 70 % y el 86 %, con mediana de 5 y 6 plantas. La altura útil sale de `building:levels` a ~3 m por planta; sin etiquetas, ~5 plantas (15 m).
