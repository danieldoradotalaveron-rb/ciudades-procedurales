# Prueba a ciegas 2: las mismas 10 ciudades, solo `cli run`

Repetición de `docs/PRUEBA_CIEGA.md` (ronda 1) tras `b/blind-fixes`. Rama `b/blind2`, escenas `scenes/blind-*` (fuera de git).
Mismas 10 ciudades, mismo orden (semilla 2510), mismos landmarks, mismas 3 keys provisionales (triángulo, círculo, barras; PIL,
fuera del repo). Hoja de contacto: `docs/prueba_ciega2_contact.png` (frame 258 de postproceso; Prague y Kyoto no llegaron a
renderizar y muestran el frame 258 del playblast de arcilla).

## Qué se ejecutó (y qué no)

Por ciudad, solo: `cli new <slug> --keys k1,k2,k3 --place ... --landmark ... --brief "Blind test: ... (provisional keys)"` (sin `--region`,
así que `regions/generic` se aplicó solo), `cli fetch`, `cli layout --write` y `cli run <slug> --until evaluate --allow-full`
(paso de ajuste por defecto `--fit key`; la puerta de keys quedó en `warn` automáticamente porque el brief dice "provisional").
Sin código, sin editar `scene.json`, sin llamar a render/post/evaluate a mano. Ciudades en serie, esperando a la GPU libre.

Notas de método:
- **Datos OSM/DEM copiados de la ronda 1** (`../pac-b-blind/scenes/blind-*/data/`) para no volver a descargar; por eso los `fetch` de esta
  ronda duran 3-20 s y **no son comparables** con los de la ronda 1 (Overpass: ninguna ciudad se descargó de nuevo, sin timeouts).
- Disco lleno (ENOSPC) a mitad de la ronda (aviso del coordinador): Dubai (`render`: `OSError: [Errno 28] No space left on device`) y Kathmandu
  (`playblast`, mismo error) salieron mal por eso y **se repitieron enteras** (escena borrada y rehecha desde `new`). Los números son de la 2ª pasada.
  Después de registrar cada ciudad se borró `renders/` (no `data/`, `evaluations/` ni `previews/`).
- Segundos = tiempo de pared del comando (las etapas internas salen del JSON de `run`). "Total" = new + fetch + layout + run.

## Tabla comparativa ronda 1 vs ronda 2

"Secuencia completa" = `run` llegó a renderizar, postprocesar y evaluar los 450 frames sin error de motor. "Rc 0" = además `evaluate`
no dejó hallazgos bloqueantes y `run` terminó con `ok: true`. Altos = hallazgos de severidad alta en el `evaluate` final (en Prague y
Kyoto, del playblast, porque no llegaron a evaluar). Los segundos de la ronda 1 son "hasta evaluate" sin contar la parada ni los diagnósticos.

| # | Ciudad | R1: secuencia válida | R1 altos | R1 s | R2: secuencia completa | R2: rc 0 | R2 altos (no-keys) | R2 s total (run) |
|---|---|---|---|---|---|---|---|---|
| 1 | Rio de Janeiro | no (puerta de keys; a mano sí) | 8 | 921 | sí | **sí** | 8 (0) + 1 media | 552 (532) |
| 2 | Cairo | no | 8 + 1 media | 957 | sí | **sí** | 8 (0) | 538 (463) |
| 3 | Buenos Aires | no | 10 | 895 | sí | no: puerta de `evaluate` | 10 (2: foco sin saliencia, foco ocluido) | 565 (478) |
| 4 | Venice | no: error de motor | n/d | n/d | sí | **sí** | 8 (0) + 5 medias | 1.428 (1.368) |
| 5 | Dubai | no (+ fallo del plan-change) | 17 + 1 media | 709 | sí | no: puerta de `evaluate` | 19 (11) + 3 medias | 582 (550) |
| 6 | Kathmandu | no | 12 | 794 | sí | **sí** | 8 (0) | 884 (728) |
| 7 | Prague | no | 8 | 881 | **no**: para en playblast | no | 7 (1: tramo muerto en arcilla) | 156 (116) |
| 8 | Wellington | no | 9 | 1.054 | sí | no: puerta de `evaluate` | 9 (1: foco solapado por la interfaz 18,7 %) | 563 (524) |
| 9 | Kyoto | no | 8 | 994 | **no**: para en playblast | no | 7 (1: tramo muerto en arcilla) | 258 (175) |
| 10 | Lagos | no | 8 | 1.080 | sí | no: puerta de `evaluate` | 9 (1: foco solapado por la interfaz 24,3 %) | 656 (637) |

Los 8 altos de keys están en casi todas: las keys provisionales no se parecen al landmark, y `warn` los deja pasar (aparecen como
`[run] warning (key gate = warn, ...)`). IoU final de keys (k1/k2/k3, `evaluate`): Rio 0,19/0,24/0,26; Cairo 0,11/0,20/0,21; Buenos Aires
0,10/0,24/0,22; Venice 0,17/0,37/0,17; Dubai 0,16/0,16/0,35; Kathmandu 0,14/0,27/0,20; Wellington 0,08/0,20/0,24; Lagos 0,13/0,19/0,23
(Prague y Kyoto, en el playblast: 0,09/0,10/0,19 y 0,08/0,11/0,20). Ninguna alcanza 0,6.

## Segundos por etapa (de la salida de `run`)

| Ciudad | new | fetch | layout | fit | playblast | render | post | evaluate |
|---|---|---|---|---|---|---|---|---|
| Rio | 0,4 | 3,7 | 15,8 | 30 | 89 | 79 | 190 | 143 |
| Cairo | 0,3 | 2,8 | 72 | 29 | 57 | 53 | 185 | 138 |
| Buenos Aires | 67 | 2,6 | 17 | 29 | 57 | 60 | 189 | 142 |
| Venice | 0,4 | 3,0 | 56 | 32 | **597** | 165 | 366 | 207 |
| Dubai | 0,4 | 9,9 | 21 | 39 | 68 | 78 | 213 | 151 |
| Kathmandu | 67 | 18 | 71 | 62 | 77 | 253 | 191 | 144 |
| Prague | 0,4 | 8,2 | 31 | 41 | 75! | - | - | - |
| Wellington | 0,4 | 8,8 | 30 | 38 | 65 | 80 | 198 | 142 |
| Kyoto | 0,4 | 19,9 | 63 | 72 | 102! | - | - | - |
| Lagos | 0,3 | 3,7 | 15 | 35 | 67 | 143 | 235 | 155 |

`!` = `run` parado en esa etapa. Todas bajo el tope de 30 min (Venice, la más lenta, 24 min; su playblast tardó 10 min frente a ~1 min en las demás: no investigado, ver abajo).

## Ajuste por keys (`key-fit`, paso por defecto)

La salida de `run` da solo la media de IoU (proxy de arcilla del propio key-fit) y el estado; **no da IoU por key** (ver "Lo que falla en mi código").

| Ciudad | IoU medio proxy antes -> después | Resultado |
|---|---|---|
| Rio | 0,082 -> 0,471 | RECHAZADO: el parche baja la puntuación real (0,078 -> 0,038) |
| Cairo | 0,090 -> 0,428 | RECHAZADO (real 0,093 -> 0,090) |
| Buenos Aires | 0,080 -> 0,405 | RECHAZADO (real 0,084 -> 0,056) |
| Venice | 0,083 -> 0,347 | RECHAZADO (real 0,087 -> 0,086) |
| Dubai | 0,053 -> 0,488 | RECHAZADO (real 0,052 -> 0,000) |
| Kathmandu | 0,092 -> 0,469 | aplicado |
| Prague | 0,088 -> 0,490 | aplicado |
| Wellington | 0,084 -> 0,406 | RECHAZADO (real 0,087 -> 0,075) |
| Kyoto | 0,096 -> 0,418 | aplicado |
| Lagos | 0,068 -> 0,531 | aplicado |

Con keys que no se parecen al landmark, el IoU real no llega a 0,6 en ningún caso; el proxy sube a ~0,4-0,5 pero esa subida **no se confirma con
el render real** en 6 de 10 y el paso se descarta (comportamiento correcto del guardia, pero el ajuste no aporta nada aquí).

## Gente, distinción y hallazgos por componente

- **Multitudes** (`crowds.*`): en la ronda 1 se omitieron `arena/fronts/streams/runner_corridors/far_masses` en las 10. Ahora (`regions/generic` + layout) se
  colocan en las 10; solo se omiten `crowds.bridge` ("no named OSM bridge stays in the mid/lower frame") en BA, Venice, Dubai, Kathmandu, Wellington, y
  `crowds.far_masses` ("no far mass stays in frame") en Venice y Prague. Venice y Dubai omiten además `press`, `weather.leaflets.close` y
  `weather.rain_splash_centre` (sin posición de estatua), fuegos grandes (solo 1 de 3 en Venice, "no roadway or plaza in frame near the target") y rave en Venice.
- **Distinción (C10)**: hallazgo bajo "too close to scene 'blind-buenosaires' (distancia 0,100-0,108 < 0,120)" en Dubai, Kathmandu, Wellington y Lagos
  (ninguno en Rio, Cairo, Venice).
- **Altos y medios por componente** (final): `keys` 8 en 8 ciudades; `focus`/`composition`: BA (foco sin saliencia 0,000 y ocluido 0,000), Dubai
  (4 `focus` + 7 `composition` altos: saliencia 0,00-0,42, oclusión 0,00, foco bajo la interfaz 1,00) y 3 medios; Wellington y Lagos (foco solapado por la interfaz);
  `camera` medios en Venice (4 tramos sin energía de movimiento); `timeline` alto en Prague y Kyoto (tramo muerto en arcilla de 7,0 y 8,6 s).

## Qué mejoró respecto a la ronda 1

- Venice ya no revienta (la vía OSM degenerada se filtra) y Dubai ya no da traceback en el plan-change (`suggested plan-change: null` en el informe).
- La puerta de keys ya no bloquea: 8 de 10 llegan a render, post y evaluate sin intervención (ronda 1: 0 por `run`).
- Tiempo por ciudad típica: 540-660 s frente a 900-1.080 s, pero la comparación no es limpia (el fetch viene de caché y el `run` hace además playblast y fit).
- Multitudes colocadas en todas las ciudades (ronda 1: ninguna).

## Qué no mejoró / sigue mal

- Las keys provisionales siguen sin parecerse (IoU 0,08-0,37); `key-fit` no puede arreglarlo y rechaza su parche en 6 de 10.
- Foco/landmark invisible: Buenos Aires (obelisco: saliencia 0,000, oclusión 0,000, igual que en la ronda 1) y Dubai (rascacielos: saliencia 0,000 y fuerte pérdida; igual que antes).
- Foco solapado por el texto/interfaz en Wellington y Lagos (puerta de `evaluate`, rc 1).
- Prague y Kyoto: nuevo bloqueo, "Tramo muerto en arcilla: la cámara casi no se mueve" tras aplicar `key-fit`, que no se vio en la ronda 1 porque la puerta de keys paraba antes.
- El aspecto es común a las 10: cielo marrón, fuegos y lluvia iguales ("París en llamas").

## Problemas de motor, de OSM, de biblioteca y de mi código

**Motor (A)**, ninguno nuevo con error de excepción. Persisten, con el mensaje exacto de `evaluate`:
1. `[25 oct] B→A (foco invisible, sigue de la ronda 1): blind-buenosaires y blind-dubai tras run: "composition: el foco pierde la saliencia (0.000; límite 1.000)" y "focus: oclusión del foco (0.000; límite 0.250)" (Dubai: 4 de focus, 7 de composition, 11 bloqueantes en total). El render del landmark (fountain/obelisk_basin; spire_cluster/supertall_single_stepped) no se ve en cuadro o queda tapado por geometría de la ciudad.`
2. `[25 oct] B→A (rendimiento, Venice): playblast de arcilla de 450 fr tardó 597 s (otras ciudades 57-100 s) y el render 165 s (otras 53-80 s); causa no investigada (el mapa es laguna con mucha agua).`
3. Kathmandu: el frame 258 es casi negro (relieve en losas oscuras, ciudad apenas visible); sin hallazgo automático de brillo.

**OSM / datos**: sin fallos. Overpass no se consultó (datos de la ronda 1). Venice: 11 bloques omitidos; Dubai: 5 (sin rotonda/camino cerca del objetivo).

**Biblioteca**: sin landmarks de estatua, estupa, pagoda, teleférico, obelisco; landmarks genéricos hacen que las keys no se parezcan. Sin preset de región (se usa `regions/generic`): fachadas y alturas genéricas.

**Mi código (B)**:
- `key-fit` (`src/keyfit`): su proxy de arcilla sube a 0,35-0,53 pero el IoU real baja o no sube en 6 de 10 (el parche se rechaza). Repro: `cli new blind-rio --keys k1.png,k2.png,k3.png --place "Rio de Janeiro, Brazil" --landmark lattice_tower/wide_base_antenna --brief "Blind test: ... (provisional keys)"`, `cli fetch`, `cli layout --write`, `cli run blind-rio --until evaluate --allow-full` -> `fit: key-fit: mean IoU 0.082 -> 0.471 ... REFUSED ... (real score 0.078 -> 0.038)`. El proxy y el render real divergen.
- La salida del paso `fit` de `run` no da IoU por key, solo la media; hay que pedirlo con `cli key-fit` suelto.
- Los parches aplicados de `key-fit` en Prague y Kyoto dejan un tramo de cámara quieto de 7,0 y 8,6 s que bloquea el playblast (en Kathmandu y Lagos no). Repro: `cli run blind-prague --until evaluate --allow-full`.
- `cli new` tarda 67 s en BA y Kathmandu (búsqueda de agua con reintentos).

## Veredicto honesto

**Vídeos válidos por `cli run` solo, sin errores de motor y sin puerta bloqueante (rc 0): 4 de 10** (Rio, Cairo, Venice, Kathmandu). Con criterio laxo
(la secuencia completa de 450 frames se renderiza, procesa y evalúa sin error de motor): **8 de 10**; las 4 que paran en la puerta de `evaluate` (Buenos Aires,
Dubai, Wellington, Lagos) y las 2 que paran en playblast (Prague, Kyoto) lo hacen por hallazgos de composición/foco o de cámara, no por excepciones. En la ronda 1 eran 0 de 10 por `run`
(9 con intervención manual).

Calidad, mirando la hoja de contacto:
- **Buenas:** Rio (antena clara, fuegos en suelo), Lagos (puente colgante y llamas), Venice (cúpula-caja sobre el agua, legible).
- **Regulares:** Wellington (puente fino al fondo, interfaz solapada), Cairo y Buenos Aires (ciudad de cajas con fuegos, landmark invisible o tapado).
- **Malas:** Dubai (neblina ocre casi sin geometría, 19 altos), Kathmandu (casi negro, relieve en losas).
- **Sin frame final:** Prague, Kyoto (el playblast de arcilla muestra landmark pequeño al fondo, cámara quieta).

¿Se ven distintas entre sí? Solo a medias: comparten cielo marrón, lluvia y fuegos, y varían en la geometría y el landmark.
`src.metrics.distinction` sobre los 10 frames 258 (frames + config de `scene.json`): **distancia media por pares 0,343** (rango 0,127-0,593);
solo con frames, 0,456. **Par más cercano: Cairo - Buenos Aires (0,127)**, seguido de Buenos Aires - Lagos (0,141) y Cairo - Lagos (0,148). Todas por encima del umbral 0,12, pero
los cuatro pares más cercanos tocan ciudades "de cajas oscuras con fuego". (Los dos frames de arcilla de Prague y Kyoto inflan las distancias.)

Resumen: la cadena funciona sola en 8 de 10 y es robusta ante keys falsas; lo que falta es que el landmark se vea (BA, Dubai), que el foco no choque con la
interfaz (Wellington, Lagos), una cámara con movimiento tras `key-fit` (Prague, Kyoto) y variedad real de aspecto entre ciudades.
