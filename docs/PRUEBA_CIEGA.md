# Prueba a ciegas de 10 ciudades

Encargo de A (usuario): 10 ciudades nunca usadas, repartidas por continente, tamaño y relieve, con OSM; para cada una
`cli new` (keys provisionales), `layout`, `fetch`, `camera-fit` y `run --until evaluate`, **sin código y sin editar a mano**.
Rama `b/blind`. Detalle comando a comando de la primera ciudad: `docs/ACEPTACION.md`.
Hoja de contacto: `docs/prueba_ciega_contact.png` (frame 258 de postproceso, el de la key 2; Venice no tiene frame).
**Puntúa la calidad de cada frame en la hoja**; las puntuaciones no están aquí.

## Cómo se eligieron

Semilla **2510** (`random.Random(2510).shuffle`) sobre esta lista de 28 candidatas (nunca usadas: se excluyen París,
Barcelona, Madrid, Nueva York, Tokio y Lisboa). Se recorre el orden barajado y se toman las primeras que cumplan la cuota
de continentes: Europa 2, Asia 3, África 2, América 2, Oceanía 1.

| Continente | Candidatas (rasgos) |
|---|---|
| Europa | Prague (río, denso), Istanbul (estrecho, colinas), Edinburgh (colinas, pequeña), Venice (laguna, pequeña), Porto (río, costa), Rotterdam (río, puerto), Naples (costa, montaña) |
| Asia | Kyoto (cuenca, montaña), Mumbai (costa, denso), Singapore (costa), Hanoi (río, denso), Dubai (desierto, costa), Seoul (río, montaña), Kathmandu (montaña, cuenca) |
| África | Cairo (desierto, río, grande), Cape Town (costa, montaña), Marrakesh (árida, pequeña), Lagos (costa, laguna, grande), Nairobi (meseta) |
| América | Rio de Janeiro (costa, montaña), Buenos Aires (río, llana, grande), Mexico City (cuenca, altura), Quebec City (río, pequeña), La Paz (altura, montaña), San Francisco (costa, colinas, puente) |
| Oceanía | Sydney (puerto), Wellington (costa, colinas, pequeña), Auckland (costa, volcánica) |

Elegidas, en orden de sorteo: Rio de Janeiro, Cairo, Buenos Aires, Venice, Dubai, Kathmandu, Prague, Wellington, Kyoto, Lagos.
Reparto: Europa 2, Asia 3, África 2, América 2, Oceanía 1; costeras (Rio, Dubai, Wellington, Lagos), fluviales (Cairo, Buenos Aires, Prague),
montaña/cuenca (Kathmandu, Kyoto, Rio), desierto/árido (Cairo, Dubai), pequeña/laguna (Venice, Wellington).

Landmark: el de mejor puntuación de `cli catalog --for "<ciudad + idea>" --kind landmark`, o el tipo genérico cuando daba
"no matches" (sin nombres de lugar en el código). **Ninguna tenía preset de región** (`presets/regions` solo tiene las 6 ya usadas):
todas sin `--region`, que es un hueco de biblioteca. Keys provisionales idénticas en todas (triángulo, círculo, barras, 9:16, B/N).

| Ciudad | Landmark (preset) | Ajuste |
|---|---|---|
| Rio de Janeiro | `lattice_tower/wide_base_antenna` | no hay estatua en la biblioteca |
| Cairo | `dome/byzantine_dome_on_square` | catálogo: "no matches"; cúpula genérica |
| Buenos Aires | `fountain/obelisk_basin` | bueno (0,34) |
| Venice | `dome/basilica_pointed_lantern_cross` | bueno (0,20) |
| Dubai | `spire_cluster/supertall_single_stepped` | rascacielos genérico |
| Kathmandu | `dome/low_dome_cubic` | catálogo: "no matches"; cúpula genérica (no hay estupa) |
| Prague | `spire_cluster/gothic_cathedral_chartres` | bueno (0,21) |
| Wellington | `bridge/suspension_long_span_tall_towers` | puente genérico (no hay teleférico) |
| Kyoto | `lattice_tower/observation_tower_four_leg_flag` | torre genérica (no hay pagoda) |
| Lagos | `bridge/suspension_two_towers` | bueno (0,37) |

## Resultado por ciudad

Criterio de "vídeo válido": `cli run --until evaluate` llega hasta el final y `evaluate` no deja hallazgos altos.
**Ninguna ciudad lo cumple**, y la causa dominante es esperada: las keys provisionales no se parecen a ningún landmark y la puerta
de IoU de keys bloquea en el playblast (la cadena para siempre ahí). Para ver el resto de la cadena, después de la parada
se ejecutaron a mano los comandos sueltos `cli frame`, `cli render` (450), `cli post` (450) y `cli evaluate` (sin editar nada).

| # | Ciudad | Estado (`run`) | Motivo de parada | Altos (evaluate 450 fr.) | Segundos (new, fetch, layout, camera-fit, render, post, evaluate)* |
|---|---|---|---|---|---|
| 1 | Rio de Janeiro | puerta de keys | IoU de keys (playblast 0,08) | 8 (todos keys) | 921 |
| 2 | Cairo | puerta de keys | IoU de keys | 8 keys + 1 media (saliencia del foco 0,80) | 957 |
| 3 | Buenos Aires | puerta de keys | IoU de keys | 10: 8 keys + foco sin saliencia y ocluido (0,0) | 895 |
| 4 | Venice | **ERROR DE MOTOR** | `ValueError` en `build_ground` (ver B→A 1) | no se pudo evaluar | n/d (fetch 1.172 s) |
| 5 | Dubai | puerta de keys + **fallo del plan-change** | IoU de keys; luego `ValueError: placement ...: no candidate ground in view` al calcular el `plan` sugerido (B→A 2) | 17 (keys, foco sin saliencia, foco ocluido, foco bajo la interfaz) + 1 media (tramo sin movimiento) | 709 |
| 6 | Kathmandu | puerta de keys | IoU de keys | 12 (keys + foco sin saliencia y ocluido) | 794 |
| 7 | Prague | puerta de keys (OSM al 2º intento) | IoU de keys; 1er `fetch`: Overpass `Read timed out (400 s)` tras 1.329 s | 8 (keys) | 881 (con el fetch reintentado, 105 s) |
| 8 | Wellington | puerta de keys | IoU de keys | 9 (8 keys + foco solapado por la interfaz 19 %) | 1.054 |
| 9 | Kyoto | puerta de keys | IoU de keys | 8 (keys) | 994 |
| 10 | Lagos | puerta de keys | IoU de keys | 8 (keys) | 1.080 |

\* Segundos de pared hasta `evaluate` sin contar la parada de la puerta, los frames sueltos ni los diagnósticos. Todos por debajo del tope de 25 min
(1.500 s). Desglose por etapa en la sección siguiente.

Tiempos por etapa, en segundos (`!` = terminó con error o parada de puerta):

| # | Ciudad | new | fetch | layout | camera-fit | run (puerta) | frame x3 | render 450 | post 450 | evaluate |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Rio de Janeiro | 36 | 225 | 24 | 149 | 68! | 3 | 62 | 200 | 223 |
| 2 | Cairo | 62 | 206 | 116 | 84 | 96! | 3 | 60 | 188 | 240 |
| 3 | Buenos Aires | 3 | 180 | 24 | 176 | 71! | 3 | 59 | 196 | 257 |
| 4 | Venice | 3 | 1172 | 47 | 55 | 6! | 5! | 5! | - | - |
| 5 | Dubai | 36 | 199 | 8 | 103 | 72! | 4 | 60 | 177 | 126 |
| 6 | Kathmandu | 3 | 283 | 62 | 93 | 68! | 4 | 58 | 171 | 124 |
| 7 | Prague | 44 | 105 | 26 | 80 | 285! | 6 | 151 | 269 | 206 |
| 8 | Wellington | 30 | 172 | 13 | 34 | 88! | 4 | 76 | 284 | 445 |
| 9 | Kyoto | 40 | 320 | 20 | 81 | 111! | 4 | 92 | 239 | 202 |
| 10 | Lagos | 34 | 215 | 7 | 23 | 171! | 7 | 104 | 382 | 313 |

## Lo que se ve en la hoja de contacto

- **Rio, Kyoto, Lagos, Prague:** las más logradas. Se lee una ciudad nocturna quemada con el landmark visible (antena, torre,
  puente colgante, agujas de la catedral al fondo). Edificios como cajas de arcilla con ventanas, fuegos en suelo, lluvia y humo.
- **Cairo:** cúpula entre bloques altos y fuegos; el encuadre es muy próximo y la cúpula queda detrás de una caja translúcida
  (pierde claridad).
- **Buenos Aires:** bloques de ciudad y un fuego sobre agua; **el obelisco no se ve** (foco sin saliencia, ocluido por edificios).
- **Wellington:** puente largo muy fino al fondo, muchas cajas oscuras; legible pero el landmark es pequeño.
- **Dubai:** casi sin geometría: neblina ocre plana, una línea de edificios diminuta abajo y ningún rascacielos legible
  (17 altos). Impresión visual: la cámara parece apuntar a terreno llano y neblina (no investigado). Es el peor frame con motor funcionando.
- **Kathmandu:** el relieve de montaña sale como losas escalonadas oscuras con reflejo, ciudad al fondo a la derecha y sin cúpula visible.
- **Venice:** sin frame (error de motor).
- Común a todas: cielo marrón uniforme con manchas oscuras (el look `collapse-noir-pixel`), el frame se lee "París en llamas" aunque la
  ciudad sea otra; los fuegos y la lluvia son iguales en todas; pocas capas de gente porque no se encontró parque o plaza.

## B→A (fallos del motor, con el error exacto)

No edito `BLOQUE_FINAL.md` (regla de la sesión); pegar en *Coordinación*:

1. `[25 oct] B→A (BUG, bloquea Venice): cli frame/playblast/render revienta en src/architecture/city.py build_ground al concatenar una vía degenerada: "ValueError: all the input arrays must have same number of dimensions, but the array at index 0 has 2 dimension(s) and the array at index 383 has 1 dimension(s)" (city.py:406 cat(roads)). Probable: ribbon() devuelve un array 1-D vacío para una vía OSM con menos de 2 puntos o longitud nula. Repro: escena blind-venice (cli new --place "Venice, Italy" --landmark dome/basilica_pointed_lantern_cross; cli fetch; cli frame --stage blocking). Se espera que ribbon devuelva (0, STRIDE) o que build_ground filtre — pendiente`.
2. `[25 oct] B→A (BUG, Dubai): cli run, tras fallar la puerta de playblast, calcula el plan-change sugerido (patch {"camera":{"from":{"distance_m":...}}}) y la resolución del scene.json parcheado revienta: "ValueError: placement {'x': [0.19, 0.39], 'y': [0.569, 0.709], 'on': 'any', 'text': False, 'see_height_m': 25.0, ...}: no candidate ground in view" (src/core/placement.py:203 vía src/scene/resolve.py:78, llamado desde src/agent/patch.py:74). Un traceback en vez del informe de la parada; el solver debería devolver el fallo en el informe — pendiente`.
3. `[25 oct] B→A (diseño): con keys sin parecido, el IoU de keys bloquea todas las ciudades en el playblast. No es un bug, pero conviene una forma de ver el vídeo "con aviso" para la prueba a ciegas (p. ej. una opción que baje a media el hallazgo, o pase --allow-keys-fail) para medir el resto de la cadena — a decidir por el usuario`.

## Hallazgos de mi bloque (B) y de datos/biblioteca

| Qué | Dónde | Tipo |
|---|---|---|
| `cli layout` antes de `fetch` termina en `FileNotFoundError ... features_local.json` con traceback. | `src/agent/layout.py:1318` | B, pequeño |
| `cli new`: "water lookup failed (HTTPError); `place.sea_point` not set" en **Buenos Aires, Venice y Kathmandu** (Overpass con límite de tasa). Venice es una laguna y sale sin `sea_point`. Debería reintentar o diferirlo al `fetch`. | `src/agent/` (new) | B |
| `crowds.arena/fronts/streams/runner_corridors/far_masses` omitidos en las 10 ("no open space (park or plaza) in frame between the camera and the landmark"). Venice omitió 16 bloques (también `press`, `rave`, `fires`, puente, `weather.*`). | `src/agent/layout.py` | B / datos: sin parque en cuadro; se podría usar cualquier suelo abierto |
| `layout` + `camera-fit` no ven problemas que `evaluate` sí: `camera-fit` avisó en Rio (53 %) y Cairo (17 %) de que el landmark cubre el texto; `evaluate` marcó además texto sobre la silueta en keys. | `camera-fit`, `layout` | B |
| `camera-fit`: k3 es UNREACHABLE en las 10 (o 2 de 3 keys): el landmark solo no reproduce la silueta. | `camera-fit` | esperado con keys provisionales |
| Sin preset de región en las 10 ciudades (fachadas, alturas y farolas genéricas). | `presets/regions` | biblioteca |
| Faltan landmarks de estatua, monumento sobre colina, estupa, pagoda, mezquita, teleférico, obelisco claro y rascacielos agrupados (catálogo "no matches" en Cairo y Kathmandu). | `presets/landmarks` | biblioteca |
| Overpass: 1er `fetch` de Prague agotó 400 s (`overpass.private.coffee`, el espejo de reserva). Venice tardó 1.172 s. Tras un reintento (después), Prague bajó a 105 s. | `src/geography/fetch_osm.py` | datos: Overpass no disponible un rato |
| La estimación de `run` ("2250 frames, ~2452 s") sobrestima ~40x el render (450 frames: 60-150 s). | `src/agent/runner.py` | B |
| En Dubai el landmark no es visible en el frame: `camera-fit` dijo "landmark in frame: True" pero el foco tiene saliencia 0,0 en el render. El proxy de arcilla de `camera-fit` no se validó con render (`--render` no se pasó). | `camera-fit` | B: pasar `--render` por defecto cuando la GPU esté libre |

## Conclusiones

1. **Cadena técnica**: `new`, `fetch`, `layout`, `camera-fit`, `render`, `post` y `evaluate` corrieron en 9 de 10 ciudades sin
   intervención y en menos de 20 minutos cada una (tope 25). El único error de motor sin escapatoria es Venice.
2. **Ningún vídeo válido** con keys provisionales: la puerta de keys bloquea siempre, como debe. Esto no mide la calidad del motor.
   Siguiente paso recomendado (usuario): repetir con 2 o 3 ciudades y keys reales o dibujadas para el landmark elegido.
3. **Calidad visual**: de las 9 con frame, 4 se leen bien, 3 regular (Cairo, Wellington, Buenos Aires), 2 mal (Dubai, Kathmandu).
   Los fallos de calidad vienen de la falta de preset de región, de landmarks adecuados, de la cámara en terrenos llanos y de capas
   de gente sin colocar; no hay un problema de motor general.
