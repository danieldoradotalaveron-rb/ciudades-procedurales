# TAREAS3: tareas para agentes en paralelo

Cada tarea es independiente, salvo donde se indica, y la hace un agente distinto. Las tareas son cerradas: dicen qué archivos crear, qué funciones exponer, qué tests escribir y cuándo está terminada. **No improvises diseño.** Si algo no está claro, elige la opción más simple que cumpla el contrato, sigue adelante y apunta la decisión en *Notas*.

La sesión principal no edita este archivo. Es vuestro: marcad el estado y escribid las notas.

---

## 0. Antes de empezar (todos los agentes)

1. Lee, en este orden:
   - `PLAN.md`, secciones *Resumen*, *Principios de producción*, **Regla contra el sobreajuste** y *Entrada obligatoria: tres siluetas clave*.
   - `TAREAS_SESION2.md`, la sección *Reglas para no chocar*. Se aplica igual aquí.
   - El README del paquete que vayas a tocar.
2. Elige **una** tarea cuyo estado esté vacío. Escribe en *Estado* `en curso` y tu rama **antes** de empezar, para que otro agente no la coja.
3. Crea tu worktree, que es tu único sitio de trabajo:
   ```
   cd ~/projects/paris-after-collapse
   git worktree add ../pac-t3-<id> -b t3/<id> <rama base de la tarea>
   cd ../pac-t3-<id>
   ```
   La rama base es `generator`, salvo que la tarea diga otra cosa.

## 1. Reglas (no negociables)

- **Contra el sobreajuste.** En el código no puede aparecer ningún nombre de ciudad, monumento ni calle: ni en funciones, ni en clases, ni en archivos, ni en valores por defecto. Los lugares concretos son **datos**, en `presets/…/*.json`. Todo generador debe funcionar con al menos tres presets distintos, y los tests lo comprueban.
  - Comprobación final obligatoria: `grep -rniE "barcelona|sagrada|eixample|cibeles|madrid|paris|eiffel|manhattan|tokyo" src/<tu paquete>`. Solo se admiten coincidencias en comentarios o docstrings que citen un ejemplo.
- **Archivos.** Solo puedes crear o modificar los archivos que la tarea lista en *Archivos*. Prohibido tocar `src/core/`, `src/scene/`, `src/layers/`, `src/pipeline/`, `src/render_frame.py`, `src/render_all.py`, `src/cli.py`, `src/modules.py`, `src/timeline.py`, `src/events.py`, los sistemas de capas (`src/fire`, `src/crowds`, `src/rave`, `src/press`…), `scenes/`, `requirements.txt`, `PLAN.md`, `WORKSPLIT.md` y `TAREAS_SESION2.md`.
- **Importaciones.** Los paquetes nuevos no importan `src.core`, `src.scene`, `src.rendering` ni `src.layers`. Si necesitas algo de ahí, cópialo en tu paquete con un comentario de su origen.
- **Sin GPU.** No lances renders, `golden check` ni `src.cli`.
- **Tests:**
  ```
  PYTHONPATH= ~/projects/paris-after-collapse/.venv/bin/python -m pytest -q tests/<área>
  ```
  El `PYTHONPATH=` vacío es obligatorio. Para dependencias que no estén en el `.venv` (scikit-image, rasterio, shapely, jsonschema), usa `uv run --no-project --with numpy --with <dep> --with pytest python -m pytest -q tests/<área>` y no instales nada en el `.venv`. Las dependencias nuevas van en el `REQUIREMENTS.txt` del paquete.
- **Sin red en los tests.** Si una tarea necesita internet (investigar fuentes), cita cada URL con la fecha de consulta en el README o en el campo `_sources`.
- **Terminar** es: tests en verde, el grep contra el sobreajuste limpio, un commit en tu rama (mensaje en inglés y en imperativo, con la línea `Co-Authored-By: Claude Sonnet <noreply@anthropic.com>`) y una fila completa en *Estado* (rama, hash, número de tests y una línea de notas). **No hagas merge en `generator`.**
- **Si te bloqueas** (falta una dependencia o un contrato no encaja), escribe el problema en *Notas*, marca la tarea `bloqueada` y para. No sigas por tu cuenta en otra dirección.

## 2. Contrato común de mallas (procgen)

Todas las tareas de `src/procgen/` devuelven `src.procgen.mesh.Mesh`: `positions float32[N,3]`, `normals float32[N,3]`, `faces int32[M,3]` y `material str`. Las unidades son metros, Z hacia arriba, el origen en el centro de la base y `min(z) == 0`. Usa `make_mesh` y `merge_meshes` de `src/procgen/mesh.py` y las primitivas SDF de `src/procgen/sdf.py`. La extracción con marching cubes (scikit-image) sigue el ejemplo de `src/procgen/cibeles.py`.

Cada generador sigue el mismo patrón:
- Un `@dataclass(frozen=True)` de parámetros con `from_dict(d)`, que valida y lanza `ValueError` con un mensaje claro.
- `generate_<tipo>(params, grid_size=...) -> Mesh`.
- Presets en `presets/landmarks/<tipo>/<nombre>.json`, con `"_sources"` (lista de URLs y fecha) y `"_notes"` (qué es dato y qué es convención de producción).
- Los tests cubren cinco cosas:
  - el contrato de malla (dtypes, normales unitarias, sin NaN);
  - el determinismo (dos llamadas dan la misma malla);
  - la base en `z = 0`;
  - que **cada preset** carga y da la altura máxima y la anchura esperadas con una tolerancia del 5 % o de un paso de rejilla;
  - que un parámetro inválido lanza `ValueError`.

---

## 3. Tareas

### T1. Perfil regional de París como datos

- **Rama base:** `generator`. **Archivos:** `presets/regions/paris.json` y `tests/regions/test_paris.py`.
- Lee `presets/regions/region.schema.json`, `presets/regions/madrid.json` y `presets/regions/README.md`.
- Rellena el perfil con lo que el motor ya usa para París. Lee sin modificar:
  - `src/core/ground.py`: `ROAD_WIDTH` y las superficies.
  - `src/architecture/city.py`: alturas y materiales de fachada.
  - `src/architecture/dressing.py`: arbolado y mobiliario.
  - `scenes/paris-after-collapse/scene.json`.

  Lo que salga del código lleva en `_sources` la entrada `"engine:src/core/ground.py"` (o el archivo que sea). Lo que no esté en el código lo investigas con fuentes reales.
- El test valida contra el esquema con jsonschema, como hace `tests/regions/test_madrid.py`, y comprueba que `width_m_by_highway_class` coincide con `ROAD_WIDTH` en las claves comunes. Para eso, copia el diccionario en el test con un comentario de su origen.
- **Hecho cuando:** valida y el test pasa.

### T2. Perfiles regionales para el test de humo de ciudades

- **Rama base:** `generator`. **Archivos:** `presets/regions/new_york.json`, `presets/regions/tokyo.json`, `presets/regions/lisbon.json` y `tests/regions/test_more_regions.py`.
- Son tres ciudades muy distintas: cuadrícula ortogonal, tejido denso y relieve fuerte. Cada perfil lleva todos los campos obligatorios del esquema, cada valor con su fuente, y las convenciones de producción marcadas como tales.
- Si el esquema obliga a un campo que no tiene sentido para una ciudad (por ejemplo `furniture.preferred_cibeles_unit`), **no cambies el esquema**: pon el valor más neutro posible y apúntalo en *Notas*.
- El test valida los tres perfiles.
- **Hecho cuando:** los tres validan.

### T3. Estilos de edificio de la gramática como datos (generaliza `grammar.py`)

- **Rama base:** `generator`, pero **solo cuando `git log generator --oneline | grep -i "s8"` muestre que S8 (`s2/s8-block`) está fusionada**. Antes, la tarea está bloqueada: elige otra.
- **Archivos:** `src/procgen/grammar.py`, `presets/regions/region.schema.json` (solo si hace falta añadir campos), los `presets/regions/*.json` que necesiten esos campos y `tests/procgen/test_grammar_styles.py`.
- Hoy `_STYLES` en `grammar.py` tiene `madrid` y `paris` escritos en el código, y `_ALIASES` también. Hay que sustituirlo por:
  - `RegionStyle.from_profile(profile: dict)`, que lee los campos de arquitectura del perfil regional;
  - `load_region_style(path)`, que carga un perfil y devuelve el estilo.
- Se mantiene un único estilo `"generic"` en el código como valor por defecto, sin nombre de lugar. `generate_building(..., region=...)` acepta un `RegionStyle` o la ruta a un perfil.
- Los tests existentes de procgen tienen que seguir pasando. Si alguno usa `region="madrid"`, cámbialo para que cargue `presets/regions/madrid.json`.
- **Hecho cuando:** el grep contra el sobreajuste está limpio en `grammar.py` y los tests pasan.

### T4. Fuentes y grupos escultóricos genéricos (generaliza `cibeles.py`)

- **Rama base:** `generator`. **Archivos:** `src/procgen/fountain.py`, `presets/landmarks/fountain/cibeles.json`, al menos dos presets más en `presets/landmarks/fountain/` (por ejemplo una fuente de tres tazas superpuestas y una fuente baja de vaso con obelisco), `tests/procgen/test_fountain.py` y `src/procgen/README.md`.
- `generate_fountain(params, grid_size) -> Mesh`. Los parámetros son:
  - el vaso: diámetro, altura y borde;
  - una lista de cuerpos, cada uno con su primitiva SDF de `sdf.py` (`ellipsoid`, `rounded_box`, `cylinder_z`, `capsule`, `torus_z`), su posición, su tamaño y su rotación en yaw;
  - las tazas superpuestas opcionales (radio y altura de cada una).
- La geometría que hoy hace `cibeles.py` pasa a ser `presets/landmarks/fountain/cibeles.json`, con las mismas medidas.
- Deja `cibeles.py` como un envoltorio fino de compatibilidad, `generate_cibeles(...) = generate_fountain(load_preset("cibeles"))`, con un docstring que diga que está obsoleto. Sus tests actuales tienen que seguir pasando.
- **Hecho cuando:** los tres presets generan y los tests nuevos y viejos pasan.

### T5. Torre de celosía genérica

- **Rama base:** `generator`. **Archivos:** `src/procgen/lattice_tower.py`, tres presets en `presets/landmarks/lattice_tower/` (una torre de cuatro patas curvas con dos plataformas, un mástil de radio de sección triangular y una torre de celosía de base ancha con cúspide de antena) y `tests/procgen/test_lattice_tower.py`.
- **Parámetros:**
  - número de patas (3 o 4);
  - anchura en la base y en la cúspide;
  - altura total;
  - curvatura de las patas (0 = recta);
  - una lista de plataformas (altura y lado);
  - el patrón de la celosía (`"x"` o `"k"`) y el número de paneles por tramo;
  - el grosor de las barras;
  - la antena (altura y radio).
- La celosía se construye con barras (`capsule`) y no con SDF macizo. Para que marching cubes no la pierda, el grosor mínimo es 1,5 pasos de rejilla; si es menor, lanza `ValueError` con la rejilla mínima necesaria.
- **Ojo:** el motor ya tiene su propia torre en `src/architecture/eiffel.py`. **No la toques.** Esta es la versión genérica de la biblioteca.
- **Hecho cuando:** los tres presets generan y el test comprueba la altura y la anchura de la base.

### T6. Cúpula genérica

- **Rama base:** `generator`. **Archivos:** `src/procgen/dome.py`, tres presets en `presets/landmarks/dome/` (una cúpula renacentista sobre tambor con linterna, una cúpula baja sobre cuerpo cúbico y una cúpula bulbosa) y `tests/procgen/test_dome.py`.
- **Parámetros:**
  - el cuerpo base (planta cuadrada o circular, lado o radio, altura);
  - el tambor (radio, altura);
  - el perfil de la cúpula: `"hemisphere"`, `"pointed"` (ojival, con su factor) u `"onion"` (bulbosa, con su abombamiento);
  - la linterna (radio, altura);
  - el remate (altura).
- **Hecho cuando:** los tres presets generan con alturas correctas y cada perfil da una silueta distinta. El test compara el radio máximo a media altura de la cúpula.

### T7. Puente genérico

- **Rama base:** `generator`. **Archivos:** `src/procgen/bridge.py`, tres presets en `presets/landmarks/bridge/` (piedra de cinco arcos, colgante de dos pilonas y celosía metálica) y `tests/procgen/test_bridge.py`.
- **Parámetros:** la longitud total, la anchura del tablero, la altura del tablero sobre el agua (`z = 0` es el agua) y el tipo.
  - `"arch"`: número de arcos, flecha y espesor de las pilas.
  - `"suspension"`: altura de las pilonas, flecha del cable, separación de las péndolas.
  - `"truss"`: canto de la celosía y número de paneles.
- El eje del puente va a lo largo de X y está centrado en el origen. **Aquí no se cumple `min(z) == 0`:** las pilas pueden bajar hasta `z = -2`. Documenta esta excepción del contrato en el docstring.
- **Hecho cuando:** los tres tipos generan y el test comprueba la longitud, la altura del tablero y que el número de arcos y pilonas coincide con el preset.

### T8. Métricas temporales: eventos, gancho y tramos muertos

- **Rama base:** `generator`. **Archivos:** `src/metrics/temporal.py`, `tests/metrics/test_temporal.py`, `src/metrics/__main__.py` (añadir un subcomando, sin cambiar los existentes) y `src/metrics/README.md`.
- Lee primero `src/metrics/core.py`: reutiliza `motion_energy`, `_luminance` y `_finding` y no dupliques nada. Implementa:
  - `event_perception(frames, fps, events, window_s=0.5) -> list[dict]`. Para cada evento `{"id", "t_s"}` mide el cambio de luminancia media y la energía de movimiento en `[t_s, t_s + window_s]` frente a `[t_s - window_s, t_s]`. Devuelve `{"id", "t_s", "luma_delta", "motion_ratio", "perceived": bool}`, con `perceived` igual a `luma_delta >= 0.03` o `motion_ratio >= 1.5`. Deja los umbrales como argumentos.
  - `hook(frames, fps, first_s=1.0) -> dict`. Calcula la energía de movimiento media del primer segundo y el contraste medio. Devuelve un hallazgo si los dos están por debajo de umbrales que también son argumentos.
  - `dead_stretches(frames, fps, min_s=1.5, threshold=None) -> list[[t0, t1]]`. Tramos de al menos `min_s` segundos con la energía de movimiento por debajo del umbral. El umbral por defecto es el percentil 20 de la secuencia multiplicado por 0,5.
  - Los hallazgos van en el formato de `core._finding` (`component: "timeline"`).
  - CLI: `python -m src.metrics temporal <frames_dir> --fps 30 --events events.json`.
- Tests con secuencias sintéticas de 60–90 frames de 64×114: un destello que se percibe, un evento sin cambio, un arranque estático y un tramo muerto en medio.
- **Hecho cuando:** los cuatro casos se detectan.

### T9. Hoja A/B entre versiones

- **Rama base:** `generator`. **Archivos:** `src/metrics/ab_sheet.py`, `tests/metrics/test_ab_sheet.py` y una línea en `src/metrics/README.md`.
- `ab_sheet(dir_a, dir_b, frames, out_png, labels=("A", "B"), keys=None) -> Path`. Por cada frame de la lista, una fila con A, B y un mapa de diferencias (|A−B| en luminancia, en falso color, con el valor medio rotulado). Si se pasan `keys` (`[{"id", "t_s"}]`), las filas de esos frames se marcan. La anchura de salida es de 1080 px, legible en un móvil.
- Si un frame falta en uno de los dos directorios, la celda muestra «missing» y no falla.
- **Hecho cuando:** el test con dos directorios sintéticos genera el PNG y el valor medio rotulado de dos frames idénticos es 0.

### T10. Preparación de las siluetas clave

- **Rama base:** `generator`. **Archivos:** `src/keys_prep/__init__.py`, `src/keys_prep/__main__.py`, `src/keys_prep/README.md`, `tests/keys_prep/test_prepare.py` y `docs/GUIA_SILUETAS.md` (en español, para el usuario).
- Contexto: el usuario entregará tres imágenes en blanco y negro puro (PLAN.md, *Entrada obligatoria*). Esta herramienta convierte lo que dibuje (un escaneo, una foto o un PNG con antialias) en una key válida, y explica qué ha hecho.
- `prepare_key(src, dst, width=1080, height=1920, invert=False, fit="pad") -> dict`, en este orden:
  1. Pasa a gris y umbraliza con Otsu.
  2. Si más del 60 % sale negro, invierte la imagen y avisa de que el negro debe ser la silueta, salvo que se pase `invert` explícito.
  3. Ajusta el aspecto: `fit="pad"` rellena con blanco, `fit="crop"` recorta centrado.
  4. Redimensiona con `INTER_NEAREST`.
  5. Escribe un PNG de un solo canal con valores 0/255.
  6. Devuelve `{"black_ratio", "inverted", "fit", "warnings": [...]}`.
- La validación final copia la lógica de `src/scene/keys.py::check_key_image` (léela; **no la importes**) y la incluye en el resultado.
- CLI: `python -m src.keys_prep k1.jpg k2.png k3.png --out <dir>`. Escribe `k1.png`, `k2.png` y `k3.png` e imprime el informe.
- La guía explica en una página qué es una key (negro = la forma que debe leerse), cómo dibujarla, el aspecto 9:16, las tres keys repartidas con al menos 2 s entre ellas y lejos de los extremos del bucle, y cómo usar la herramienta. Incluye ejemplos en ASCII.
- **Hecho cuando:** los tests cubren una imagen con grises (sale binaria), una invertida (se detecta), una con otro aspecto (pad y crop) y una RGB.

### T11. Créditos generados

- **Rama base:** `generator`. **Archivos:** `src/deliver/credits.py`, `tests/deliver/test_credits.py` y una sección en `src/deliver/README.md`.
- Lee como referencia de formato y tono, sin modificarlo: `scenes/paris-after-collapse/output/paris_after_collapse_credits.md`.
- `build_credits(info: dict) -> str` (Markdown). `info` trae:
  - el título;
  - el lugar;
  - las fuentes de datos (`[{"name", "license", "url", "attribution"}]`), con OSM (ODbL) y la fuente de relieve que se usó;
  - las fuentes tipográficas (`[{"file", "license"}]`);
  - los perfiles regionales usados (sus `_sources`);
  - el descargo de ficción;
  - el texto del pie.
- `fonts_from_dir(path) -> list` detecta las fuentes de `assets/fonts/` y busca su licencia en archivos `OFL*.txt` o `LICENSE*` junto a ellas; si no la encuentra, pone `"unknown"`.
- La atribución de OSM es obligatoria: si falta en `info`, se añade sola.
- **Hecho cuando:** el test genera los créditos de un `info` sintético con OSM, Copernicus (CC BY 4.0 con su frase de atribución), dos fuentes y un perfil, y comprueba que aparecen la atribución de OSM y el descargo.

### T12. Adaptador ICGC de 1 m

- **Rama base:** `s2/s3` (no `generator`). **Archivos:** `src/geo/dem/` (solo el adaptador nuevo y su registro en la cadena) y `tests/dem/`.
- Lee las notas de S3 en `TAREAS_SESION2.md`. Allí se cuenta que hay datos de 1 m (2021-2023) en el mismo servicio.
- Añade la fuente `icgc_met1` con la misma forma que `icgc_met2` y ponla delante de ella en la prioridad. Confirma la URL y la licencia con fuentes, con fecha.
- Tests sin red, con el transporte simulado.
- **Hecho cuando:** los tests de dem pasan (con rasterio vía uv).

### T13. Preset de look `collapse-noir-pixel`

- **Rama base:** `generator`. **Archivos:** `presets/looks/collapse-noir-pixel.json`, `presets/looks/README.md` y `tests/presets/test_looks.py`.
- Copia **literalmente** los bloques `grading` y `pixel_art` de `scenes/paris-after-collapse/scene.json` y añade `"_description"` con una línea sobre el look: noche, unos dos tercios de oscuros, rampa de fuego cálida, neutros fríos y rejilla de pixel art 540×960.
- El README explica qué es un preset de look y que la sesión principal implementará `extends` para heredarlo. **No implementes `extends`.**
- El test comprueba que los dos bloques son iguales a los de `scene.json`, para que no se desincronicen.
- **Hecho cuando:** el test pasa.

---

## 4. Dependencias y orden sugerido

- Libres desde ya: T1, T2, T4, T5, T6, T7, T8, T9, T10, T11, T13.
- T3 espera a que S8 (`s2/s8-block`) esté en `generator`.
- T12 parte de `s2/s3`.
- Si hay más agentes que tareas libres, el orden de prioridad es T10, T8, T4, T13, T1, T5, T6, T7, T9, T11, T2, T12.

## 5. Estado

| Tarea | Agente / rama | Commit | Tests | Notas |
| --- | --- | --- | --- | --- |
| T1 | t3/t1 | f7ba0df | 6 | `paris.json` con los 14 anchos de `ROAD_WIDTH` del motor. Cubierta mansarda 60° y especies de árbol: estimación. Material `burnt` del motor mantenido. Campo `preferred_cibeles_unit` (renombrar tras S8) |
| T2 | t3/t2 | f76c9b0 | 12 | `new_york`, `tokyo`, `lisbon`. `preferred_cibeles_unit = "none"` (renombrar tras S8). Tokio 4000 K y varias alturas son convención; tipografías y árboles, elección del agente |
| T3 | b/b8 (hecha en el bloque B) | 15e3bb0 | 139 (procgen+regions) | `RegionStyle.from_profile`, `load_region_style`; `architecture.grammar` opcional en el esquema; `madrid` y `paris` con sus valores antiguos. Los nombres integrados `mediterranean`, `madrid_centro`, `paris_haussmann` y `generic_mediterranean` ya no existen |
| T4 | t3/t4 | 82fe3da | 36 | `generate_fountain` + 3 presets; `cibeles.py` queda como envoltorio obsoleto. Añadidos `sphere`, `torus_x`, `mirror_x` y `_expected`. La malla de Cibeles puede diferir ~1 paso de rejilla del código antiguo |
| T5 | t3/t5 | a7eb6ca | 22 | `lattice_tower` con 3 presets, `_sources: []` (convención). `height_m` incluye la antena; `grid_size` es un entero |
| T6 | t3/t6 | 4f3dc1d | 20 | `dome` con 3 presets, `_sources: []`. Ojival no es un arco circular exacto |
| T7 | t3/t7 | f89ffe6 | 8 | `bridge` con 3 tipos; `min(z) = -pier_depth_m` (máx. 2) documentado. Malla directa sin SDF |
| T8 | t3/t8 | c21ccf1 | 11 (4 nuevos) | `temporal`: umbrales por defecto sin calibrar. Conflicto probable en `__main__.py` con `s2/s1` |
| T9 | t3/t9 | 4b70774 | 10 (3 nuevos) | `ab_sheet` con parámetro extra `fps=30.0`; `frames` = índices o nombres |
| T10 | t3/t10 | 0a03e8c | 5 | `keys_prep` + `docs/GUIA_SILUETAS.md`. Sin test de PNG con alfa (el código lo trata). Devuelve además `errors`; el CLI sale con 1 si hay errores |
| T11 | t3/t11 | 839adde | 18 (5 nuevos) | `build_credits` y `fonts_from_dir`; nombres de claves de `info` elegidos por el agente |
| T12 | t3/t12 | d57ca20 | 15 (3 nuevos) | `icgc_met1` (CC BY 4.0). Archivo ~92 GB con teselas 512 y overviews: lecturas por rango eficientes. Recorte real sin probar |
| T13 | t3/t13 | 7b78a6d | 1 | `collapse-noir-pixel` copiado literal de `scene.json` |

## 6. Notas

- **Fusión.** Conflictos esperados: `src/metrics/__main__.py` y `src/metrics/README.md` (T8, T9 y `s2/s1`); `src/procgen/README.md` y `__init__.py` (T4 y las ramas `s2/s8-*`). T5, T6 y T7 no se exportan desde `src/procgen/__init__.py`.
- **Renombrar tras S8.** `preferred_cibeles_unit` → `preferred_unit` en `paris.json`, `new_york.json`, `tokyo.json` y `lisbon.json`.
- **T4 sustituye a `s2/s9-fountain`** (intento previo, parado sin commit; su worktree `../pac-s2-s9` queda con cambios sin confirmar).
