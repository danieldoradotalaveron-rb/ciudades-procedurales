---
name: place-and-camera
description: Etapas 3 y 4 (cámara y blocking). Encuadra el landmark y la ciudad en arcilla, ajusta la cámara a las tres siluetas con key-fit, aprueba el playblast y valida el IoU sobre frames finales. Úsala al elegir o cambiar la cámara, el encuadre o el ritmo.
---

# place-and-camera: cámara y blocking (etapas 3 y 4)

Frames de las keys: `round(t_s * 30)`. Cambiar la cámara re-renderiza todo, así que se decide aquí, barato.

## Lo que hay que saber antes
- **Tres medidas de IoU distintas** para las mismas keys (ensayo del 25 oct): `key-fit` sobre el mapa de clases de
  arcilla (0,73–0,80), la puerta del playblast sobre arcilla con polaridad libre (0,57–0,77, `polarity_used: void`) y
  `evaluate` sobre la luminancia de los frames finales (0,38–0,52). **Manda la tercera.** Las dos primeras sirven para
  buscar; no para aprobar.
- `key-fit` es el paso de ajuste por defecto (`cli run --fit key`). Su parche lleva `camera` (`from`, `height_m`,
  `look_at.z_m`, `vfov_deg`, `yaw_offset_deg`, `rig`) y `details.groups` con `at_s`: los bultos de la silueta que la escena
  no dibuja (una masa, una columna de humo, un avión) los coloca como detalles en el instante de la key. No toca capas ni
  la timeline. Persigue la silueta abriendo o cerrando el plano (12° o 44°); si el resultado no parece la key, el problema
  es la key o el héroe, no otra vuelta de ajuste.
- Si `cli run` dice `fit: skipped … GPU busy` (o `key-fit` sale con código 2), no hubo ajuste: repítelo cuando la GPU esté
  libre (< 3 GB en uso). Sin GPU, `--fit camera` usa `cli camera-fit` (solo cámara, CPU); `--fit none` lo salta.
- Cifra de referencia (piloto con keys provisionales, 25 oct): IoU de render medio 0,503 → 0,647 con `key-fit`, 0,503 →
  0,572 con `camera-fit`.

## Cámara (etapa 3), en viewport
`camera.look_at` = `{"landmark": id, "z_m": h}`, `camera.from` = `{"bearing_deg", "distance_m"}`, `height_m`,
`vfov_deg`, y `camera.rig` (`orbit_pivot`, `circle`, `move`, `descend`, `crane`, `orbit`, `dolly`, `spline`;
`presets/cameras` trae 10 movimientos y el mood ya puso uno). Una deriva debe ser armónica de 1/15 Hz y valer 0 en t = 0.

1. `python -m src.cli frame <slug> --stage viewport --frames F1,F2,F3,0,225 --no-text` (8–23 s). Mira los PNG:
   landmark entero en cuadro todo el bucle, horizonte en el tercio superior, nada cortado de forma fea, la cámara ni
   dentro de un edificio ni bajo el relieve.
2. `python -m src.cli key-fit <slug> --n 3 --json` (30–50 s): tres soluciones distintas con su IoU por key. Aplica la
   mejor (`--write`; se niega con código 3 si empeora) o pásala a `apply` como parche. `--dry` solo descompone y asigna
   (sin GPU) y ya dice a qué elemento atribuye cada mancha. Con la GPU ocupada, `cli camera-fit --write` (CPU, solo cámara).
   **Lee el bloque `no alcanzable`** de cada key que no llega a 0,6: dice qué manchas no cubre la escena, cuánto dibuja
   fuera de la key y la alternativa más cercana (otro héroe, un elemento añadido, otra silueta). Cómo interpretarlo y qué
   hace alcanzable una silueta: `docs/GUIA_SILUETAS.md`. Si ninguna alternativa vale, no iteres: pregunta al usuario.
3. `python -m src.cli playblast <slug>` (65–97 s, 450 frames de arcilla con la timeline marcada) y
   `python -m src.cli evaluate <slug> --playblast`: ritmo, tramos muertos, costura, zonas de interfaz de Instagram.
4. Si la órbita o el dolly salen de la cuña OSM, amplía `geo.half_angle_deg` y vuelve a `fetch`.
5. `python -m src.cli validate <slug>` avisa con `camera: ...` (`src.core.placement.camera_check`): distancia mínima a
   tejados y relieve, instantes a menos de 4 m, fracción del bucle con el héroe tapado o fuera de cuadro. Un aviso aquí
   es una cámara que no se propone al usuario.

## Blocking (etapa 4 ★)
1. `python -m src.cli frame <slug> --stage blocking --frames F1,F2,F3,0,225 --no-text` (4–6 s): ciudad y landmark
   iluminados en plano, sin volúmenes.
2. **La medida que vale:** `python -m src.cli render <slug> --frames F1,F2,F3` + `post` + `evaluate` (20–40 s):
   hoja de siluetas con la key, la máscara medida y el IoU por key, más el solape del bloque de texto.
3. Criterio: IoU ≥ 0,6 en el frame de cada key y ≥ 0,5 en ±0,3 s. Por debajo es un hallazgo alto y bloquea.
   Orden de corrección: cámara (otra solución de `key-fit --n 3`), luego posición o preset del héroe, luego las capas
   que forman la forma (humo, masas; `layout-layers`). Máximo 3 vueltas por key; si no mejora, explica al usuario qué
   pide la silueta que la escena no puede dar y propón `PROVISIONAL` en `brief.md` (`cli run --key-gate warn`: la
   cadena sigue con el IoU como aviso; es para ver el resto del vídeo, no para entregarlo).
4. **Puerta ★:** enseña 2 o 3 encuadres (los PNG finales de F2 de cada solución) y deja elegir. Anota la elección en
   `brief.md`.

## Cuándo pasar a la etapa 5 (`layout-layers`)
Playblast aprobado, IoU ≥ 0,6 en las tres keys **sobre frames finales**, encuadre elegido por el usuario, y el texto
(`text.block_top`, `safe_top`, `safe_bottom`) no cae sobre el héroe.
