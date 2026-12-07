# Prueba de aceptación: primera ciudad (Rio de Janeiro), comando a comando

Parte de la prueba a ciegas (`docs/PRUEBA_CIEGA.md`). Rama `b/blind`, escena `scenes/blind-rio/` (fuera de git).
Ningún código, ningún dato escrito a mano, ningún preset creado. Keys provisionales (triángulo, círculo, barras; PIL,
fuera del repo). Región: ninguna (no existe preset de región para Rio: hueco de biblioteca). Landmark:
`lattice_tower/wide_base_antenna` (el catálogo no tiene estatua ni nada parecido a la pedida: top-1 de `cli catalog --for`
fue una catedral gótica, descartada por absurda; la antena fue la mejor plausible). Tiempos medidos con reloj de pared
en esta máquina (RTX, GPU compartida; antes de cada etapa de GPU se esperó a `nvidia-smi` libre).

`cli` = `python -m src.cli`. Todos con `PYTHONPATH=` vacío y el `.venv` del proyecto principal.

| # | Comando | Resultado | Tiempo |
|---|---|---|---|
| 1 | `cli new blind-rio --keys k1.png,k2.png,k3.png --place "Rio de Janeiro, Brazil" --landmark lattice_tower/wide_base_antenna --brief "Blind test: ..."` | OK. Cadena DEM `default` (Copernicus). Mar encontrado a 1480 m: `place.sea_point` puesto. Escena valida (`[scene] blind-rio: OK`). No hace layout porque aún no hay OSM. | 36,4 s |
| 2 | `cli layout blind-rio --write` (ANTES del fetch, como pedía el encargo) | **FALLA**: `FileNotFoundError: .../data/features_local.json` con traceback (`src/agent/layout.py:1318`). Orden correcto: `fetch` primero. Hallazgo de B (mensaje limpio pendiente). | 0,2 s |
| 3 | `cli fetch blind-rio` | OK. OSM: 5.515 edificios, 672 vías, 177 de uso del suelo, 0 landmarks (Overpass 205 s, con reintentos por rate limit); DEM Copernicus GLO-30 (19,5 s). | 225,3 s |
| 4 | `cli layout blind-rio --write` | OK, 6 bloques omitidos (`crowds.arena/fronts/streams/runner_corridors/far_masses` y `weather.leaflets.landed`: "no open space (park or plaza) in frame"). Colocó puente (Viaduto dos Marinheiros, 245 m), blindados (Av. Paulo de Frontin, 808 m), convoy, 4 marchas, rave (relajó 3 pasos), fuegos 5/5 y prensa 6/6 visibles en las 3 keys. Etapas a rehacer: render, post, loops, audio, encode. | 24,4 s |
| 5 | `cli camera-fit blind-rio --write` | OK (aplicado). 602/600 evaluaciones. IoU de keys: k1 0,212 a 0,575; k2 0,291 a 0,324; k3 0,177 a 0,209 (**UNREACHABLE**: la silueta del landmark cubre 0,46x el negro de la key). Media 0,227 a 0,370. Landmark en cuadro, sobre el terreno. "El landmark cubre el texto (53 % de su máscara)". Proxy de arcilla con 4.000 edificios OSM, **no validado con render** (no se pasó `--render`). | 149,3 s |
| 6 | `cli run blind-rio --until evaluate --allow-full` | **PARA en playblast**: 6 hallazgos bloqueantes (alta) de IoU de keys en el playblast de arcilla (k1: IoU 0,08 en su frame y mínimo 0,07 en ±0,3 s; k2: 0,09 / 0,08). Plan sugerido: `{"camera": {"from": {"distance_m": 576}}}`. Estimación impresa: "2250 frames, ~2452 s" (el render real tardó 62 s por 450 frames). validate 0,24 s, fetch cacheado 0,11 s, playblast (450 frames: render 43 s, encode 1,8 s) 67,8 s. | 68,4 s |
| 7 | `cli run blind-rio --until evaluate --frames 75,258,372` | Igual: la puerta de playblast no se salta con `--frames`. | 0,4 s |
| 8 | `cli frame blind-rio --stage blocking --frames 75,258,372` | OK. Frame 75: antena de celosía grande y centrada sobre una manzana, relieve oscuro detrás, dirigible en el cielo; ciudad escasa. | 2,7 s |
| 9 | `cli render blind-rio --frames 75,258,372` + `cli post ... --frames ...` + `cli evaluate blind-rio` (diagnóstico rápido, ya con slug) | OK. `evaluate` parcial: 8 hallazgos altos, todos de keys. | 2,9 + 2,9 + 4,6 s |
| 10 | `cli render blind-rio` (450 frames, saltando la puerta de playblast para ver el resto de la cadena) | OK, 447 renderizados + 3 en caché. | 61,5 s |
| 11 | `cli post blind-rio` (450 frames) | OK. | 200,5 s |
| 12 | `cli evaluate blind-rio --json` | 8 hallazgos, **8 altos, 0 medios, 0 bajos**; ninguno de motor ni de composición: solo keys (ver abajo). Sin tramos muertos, sin salto de costura. | 223,3 s |

**Total hasta evaluar** (1, 3, 4, 5, 10, 11, 12): 921 s (15,4 min). Con la parada de la puerta y los diagnósticos: ~16,5 min.
Dentro del tope de 25 min por ciudad. Lo más lento es Overpass (fetch), el postproceso y la evaluación; el render de 450 frames
tarda 1 minuto.

## Hallazgos altos de `evaluate` (8)

1. k1: la silueta no se lee en su frame (IoU 0,31 < 0,6). Sugerencia: `camera.from.distance_m 720 a 576`.
2. k1: la forma no se sostiene en ±0,3 s (IoU mínimo 0,29 < 0,5).
3. k1: el texto tapa la silueta (36,8 % > 5 %). Sugerencia: `text.block_top 1194 a 474`.
4. k2: la silueta no se lee en su frame (IoU 0,20 < 0,6).
5. k2: la forma no se sostiene en ±0,3 s (IoU mínimo 0,17 < 0,5).
6. k3: la silueta no se lee (IoU 0,24 < 0,6). Sugerencia: no hay movimiento de cámara que lo arregle, el landmark solo no llega (best 0,22).
7. k3: la forma no se sostiene en ±0,3 s (IoU mínimo 0,24 < 0,5).
8. k3: el texto tapa la silueta (51,6 % > 5 %).

## Veredicto

**No sale un vídeo válido** (no hay `deliver`): la puerta de keys bloquea, que es lo correcto con tres siluetas que no
tienen nada que ver con una antena sobre Rio. Con keys reales y un landmark adecuado, la cadena técnica funciona: sin
errores de motor, 0 hallazgos que no sean de keys, render y post limpios. Para saber si el sistema "da vídeo" en cuanto el
usuario traiga siluetas realistas hace falta repetir con keys reales (ver `docs/PRUEBA_CIEGA.md`, conclusiones).

## Lo que se vio

El frame de bloqueo (`scenes/blind-rio/previews/frames/blocking_f0075.png`): se lee como ciudad en llamas al atardecer,
con una antena enorme en el centro (porque el landmark es lo que se pidió), colinas oscuras detrás y muy pocos edificios
detallados (143 de 5.515: el OSM de la zona es escaso). Los fuegos aparecen en suelo. La estatua que habría que poner
(el hito real de Rio) no existe en la biblioteca.

## Huecos que salen de esta primera ciudad

- **B (mío), `cli layout`**: falla con traceback si se llama antes que `fetch`; debería decir "ejecuta `cli fetch`".
- **Biblioteca**: sin preset de región para Rio; sin landmark de estatua o monumento sobre colina; sin parques/plazas OSM
  en cuadro, así que `crowds.*` queda sin colocar (6 bloques omitidos).
- **Estimación de `run`**: el plan dice ~2452 s para 2250 frames y el render real fue 62 s; la estimación sobrestima mucho.
