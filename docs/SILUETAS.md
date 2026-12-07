# Siluetas: pack v1 y generador `src/silgen`

Responsable: agente SILUETAS (K). Reglas y tareas en `AGENTE_SILUETAS.md`.

## Pack v1 (datos del usuario)

`data/silhouettes/pack_v1/`, importado tal cual el 25 oct (procedencia en `PROVENANCE.md`): 36 secuencias × 3 keyframes
(540×960, 0/255), particiones por ciudad 26/6/4. No se edita. Cargador: `src/silbench/pack.py`
(`load_pack(split)`, `validate_pack()`); cada imagen pasa `src/scene/keys.py::check_key_image`.

## Generador (`python -m src.silgen --scenes N --out DIR [--no-sheets]`)

Port del `create_silhouettes.py` del usuario: skylines en alzado, sin perspectiva. Módulos:
`draw.py` (superficie y cámara 2D), `buildings.py` (edificios y héroes), `world.py` (cielo y eventos, skyline, suelo,
primer plano), `frame.py` (las tres fases Establish, Approach y Reveal), `families.py` (recetas por familia, héroes
posibles y si está **dentro o fuera del tema**), `pack.py` (escritor del pack). Los títulos de las escenas son datos
(`presets/silgen/pack_v1_scenes.json`).

- **Reproducibilidad.** `--scenes 36` regenera los 108 PNG, `manifest.jsonl`, `cities.json` y `dataset.csv` de pack v1
  **byte a byte** (lo fija `tests/silgen`). Las 6 hojas de contacto no coinciden bit a bit (el texto depende de la
  versión de Pillow y de la tipografía), solo las imágenes.
- **Más de 36.** Las escenas 37 en adelante se derivan de un RNG por índice (familia, héroe y evento); su partición
  se decide por índice, así que no cambia al pedir más escenas.
- **Fuera del tema** (ciencia ficción, alienígena, orgánica, flotante, retrofuturista y caverna): 9 de las 36 de v1.
  Solo sirven de prueba de estrés y el banco las informa aparte. El tema es ciudad semidestruida y melancólica.
- Cambios respecto del original: se elimina el parámetro `damage` (nunca se usaba) y el código sigue la misma
  secuencia de llamadas al RNG.

## Generador ampliado (K3d)

`python -m src.silgen --scenes N --out DIR [--labels] [--view elevation|perspective] [--themes on|all]`.
Sin `--labels` y con `--view elevation` la salida sigue siendo el pack v1, bit a bit.

- **`--labels`** escribe, por keyframe, `labels/<escena>__kfNN.npz` con `silhouette` (uint8, 0 = figura, como las keys),
  `instances` (uint16, 0 = fondo), `classes` (uint8, índices de `src/pipeline/classes.py`: sky, ground, water, building,
  landmark, people, vehicle, detail, smoke) y `layers` (uint8, pseudo-profundidad); y, por secuencia,
  `labels/<escena>.json`. Las etiquetas se pintan con la misma rasterización que la silueta, de modo que
  `instances > 0` **es** la silueta (lo fijan los tests). Los huecos blancos cortan todo lo que hay debajo.
- **Correspondencias.** Cada objeto tiene un id estable en los tres keyframes (se crean en el mismo orden con las mismas
  semillas). El JSON lista, por id: nombre, clase, capa, orden de creación, en qué keys se ve y, por key, área, caja y
  centroide; `correspondences` recoge los que se ven en dos o más keys.
- **Pseudo-profundidad.** Capas de dibujo de lejos a cerca: sky, skyline_back, skyline_mid, skyline_front, hero,
  scenery, ground, foreground (el orden del pintor del generador). `horizon_y_px` por key.
- **Cámara exacta.** En alzado `{zoom, cam_x, cam_y, world_to_px}`; en perspectiva `{f_px, cam_height, horizon_y_px,
  cam_x, cam_z, vanishing_point_px}`, más la posición de mundo (X, Z, ancho, alto) de cada objeto.
- **Perspectiva** (`persp.py`): cámara elevada sobre una avenida que converge al punto de fuga; las recetas de alzado se
  reutilizan como carteles sobre el plano del suelo, a escala `f / profundidad`. Establish → Reveal es un dolly hacia
  delante con descenso (520 → 330 de altura) y desplazamiento asimétrico. Los eventos de cielo quedan en pantalla.
  Límite: los carteles no tienen cara superior ni convergencia propia de las fachadas; es una aproximación al dominio
  de nuestras escenas, no una proyección completa.
- **Familias del tema nuevas:** `collapsed_city`, `barricaded_district`, `fallen_bridges`, `crowd_square`, `smoke_city`;
  piezas `collapsed`, `rubble`, `barricade`, `crowd`, `smoke_column`, `fallen_bridge`; eventos `smoke_columns`,
  `crowd_march` y `collapse` (una losa que cae). Las escenas 37 en adelante salen solo de familias del tema salvo con
  `--themes all`.

## Puente a la biblioteca (K4d)

`src/silbench/mapping.py` + `presets/silbench/mapping.json` (datos). `plan_for(secuencia)` devuelve el plan: región
(`cli new --region`), `city_style` (alturas, tejado y daño por familia), landmark (preset de `presets/landmarks/` o de
`presets/kits/`), recetas de plano, recetas de timeline, capas, atmósfera, look, gente y tiempos de las keys
(2,5 / 8,6 / 12,4 s, los de la plantilla). `new_scene_args` da los argumentos de `cli new`.

- **Beat → rig.** `camera_beats(view)` deriva de las fases del propio generador cuánto se acerca la cámara respecto de
  ESTABLISH, y `spline_rig(...)` lo convierte en un `camera.rig` `spline` cerrado (se valida con el esquema del motor):
  tres poses en los tiempos de las keys y el retroceso de REVEAL a ESTABLISH cierra el bucle (regla 3). En perspectiva
  además desciende. `key-fit` afina después la cámara de cada key.
- **`fit`:** `good`, `approx` o `gap`; `none` = fuera del tema, sin correspondencia por diseño (no es hueco).
- **Validación.** `validate_mapping()` comprueba que cada familia, héroe y evento del generador está cubierto y que cada
  región, preset, receta, capa, atmósfera y look existe en el repositorio.

Huecos de la biblioteca (`library_gaps()`), con quién los cierra:

| Pide | Hueco |
| --- | --- |
| G (kits) | `pagoda` (torre escalonada de cubiertas: un kit `tiered_tower` genérico), `ship` (casco con superestructura), `wheel` (anillo con radios), `windmill` (torre con aspas), `fallen_bridge` (el generador de puentes no tiene estado de daño) |
| E (efectos) | `moon_rise` (disco celeste paramétrico), `flood_rise` (nivel de agua que sube), `searchlights` (haces desde el suelo; hoy solo hay en drones y dirigible) |
| B (regiones) | perfiles para `brutalist`, `industrial`, `ancient`, `rural`, `volcanic`, `ice`; `cliff` necesita relieve del lugar |
| A | tipo de landmark `kit` (pendiente según `docs/GRAMATICA_KITS.md`): lo usan 9 héroes (`arcology`, `refinery`, `lighthouse`, `terrace`, `citadel`, `crane`, `stack`, `watchtower`, `collapsed`) |

## Banco de pruebas (K5d)

`python -m src.silbench run --split test [--fitter auto|camera-fit|key-fit] [--budget N] [--name etiqueta]`
(`validate-pack` revisa las 108 imágenes). Solo CPU: usa el proxy del ajustador, no renderiza. Para cada secuencia
construye `scenes/bench-<id>/` (git-ignorado) sobre una ciudad con OSM local de `presets/silbench/bases.json` (los datos se
enlazan, no se copian ni se escriben), con las keys del pack, el landmark, la región y el `city_style` del mapeo y un rig
`spline` cerrado por beats; quita las capas de la escena base, que traen peticiones de colocación ligadas a su
composición. Ajusta la cámara, aplica el parche con `apply_patch` (queda en `brief.md`) y mide IoU por key y la
coherencia del héroe contra el mapa de instancias del generador. El informe está en `docs/SILUETAS_BENCH.md`, con
hoja de contacto y la curva de progreso (`docs/silbench/history.jsonl`).

- **Primera medida** (test, `camera-fit`, 300 evaluaciones): 0/12 keys llegan a 0,6, IoU medio 0,14, ninguna secuencia
  coherente, unos 75 s por secuencia. Es la línea base para cuando B entregue K1, K2 o K3: el ajustador solo mueve la
  cámara y las siluetas son masas 2D con decenas de edificios y eventos, que un único landmark no cubre.
- **Límites que conviene tener presentes:** los héroes de tipo `kit` se miden con una caja de la altura del kit (sin
  malla hasta que A entregue el tipo `kit`); la brecha de dominio (alzado frente a vista aérea) pesa en el resultado; y
  la arcilla renderizada no entra en la hoja (necesita GPU), así que el IoU es el del proxy y no está validado con render.
- **Test ciego:** el banco no ajusta nada al test; los parámetros del ajustador no se tocan mirando estas cuatro.

## Propuestas para STUDIO (K7d)

`from src.silgen.propose import propose_keys`

    propose_keys(intent=None, family=None, tone=None, progression="approach", n=5, seed=0, view="elevation",
                 allow_stress=False) -> [KeySet]

Devuelve hasta `n` juegos de tres siluetas, con familias distintas, como **sugerencia**: no escribe en ninguna escena y
las keys siguen siendo decisión del usuario. `KeySet.save(dir)` escribe `k1.png`, `k2.png`, `k3.png` y `propose.json`, y
solo debe llamarse cuando el usuario ha elegido ese juego (los PNG pasan `check_key_image`, 540×960).

- `intent` (texto libre, es/en) y `tone` (`melancholic`, `tense`, `epic`, `calm`) orientan la familia y el evento con las
  palabras de `presets/silgen/vocabulary.json` (coincidencia por subcadena, sin modelo); `family` lo fija.
- `progression`: `approach` (Establish → Approach → Reveal), `pull_back` (al revés) o `hold` (cámara fija, solo avanza el evento).
- `view`: `elevation` (como el pack del usuario) o `perspective`. Solo familias del tema salvo `allow_stress=True`.
- Cada `KeySet` trae `family`, `hero`, `event`, `tone`, `key_times_s` (los de la plantilla), `why` y `gaps`: lo que la
  biblioteca no sabe construir de esa propuesta (p. ej. una pagoda), para no ofrecer lo que luego no se puede montar.
- Determinista en `seed`. Nunca usa las 36 escenas del pack v1.
