# Prueba de variedad (C11)

Pregunta: ¿el sistema produce piezas **distintas y medibles**? Dos pruebas con la métrica de distinción de C10
(`src/metrics/distinction.py`, umbral 0,12, calibrada así: re-gradeos suaves <= 0,11, pares distintos >= 0,17):

- **Parte A.** La **misma ciudad** (Barcelona, datos OSM copiados de otra escena) con **cinco moods distintos**.
- **Parte B.** **Cinco ciudades distintas** (Rio de Janeiro, Cairo, Buenos Aires, Prague, Kyoto, de la prueba a ciegas, `docs/PRUEBA_CIEGA.md`) con **el mismo mood**.

Hojas de contacto: `docs/variedad_misma_ciudad.png` (A: 3 frames por escena) y `docs/variedad_otras_ciudades.png` (B: frames 75 y 258, más
la fila de la ronda 1 sin mood). Descriptores y matrices guardados en `docs/variedad_descriptores.json`.

## Método

1. Diez escenas nuevas con solo comandos de la CLI y datos copiados (sin tocar `scene.json` a mano ni código por ciudad): `cli new <slug> --keys ... --latlon ... --landmark ... --no-layout`,
   copia de `data/` (A: de la escena de Barcelona; B: de las escenas de la prueba a ciegas, solo `data/` y las keys), después `cli mood <slug> <mood> --write`, `cli layout <slug> --write` y `cli planes <slug> --write`.
   Keys provisionales idénticas (las de la prueba a ciegas) y mismos tiempos (2,5 / 8,6 / 12,4 s) en las diez. `cli planes` respondió siempre que el motor ya expande los planes y no escribió nada.
2. **Elección de los cinco moods de A** con la propia métrica: para cada uno de los 9 moods de `presets/moods/` se aplicó el parche sobre una escena base y se calculó el descriptor solo de
   configuración; de las 126 combinaciones de 5 se tomó la de mayor distancia mínima entre pares (0,44, media 0,48): `ash_requiem`, `fever_haze`, `grey_vigil`, `rain_wake`, `snow_ash_still`.
   Quedaron fuera `amber_exodus`, `blue_blackout`, `oil_pall_sky` y `salt_silence`. Para B se usó `grey_vigil` (la ciudad casi intacta y la niebla fría: el mood más genérico, el que menos impone una escena).
3. Frames 75, 258 y 372 con `cli frame <slug> --frames 75,258,372 --stage final` (1 s por frame; sin secuencias). Se copiaron a un directorio temporal y se borraron las escenas de prueba.
4. `descriptor(frames, scene.json)` por escena (3 frames + config) y `distance` por pares. Como la distancia mezcla frames (colour 0,35, saliency 0,15, composition 0,20) y config (0,30),
   se dan también las variantes **solo frames**, que miden lo que se ve.
5. **Referencia sin moods.** Los frames de la ronda 1 se borraron; solo queda `docs/prueba_ciega_contact.png`. Se recortó de ella el frame 258 de cada una de las cinco ciudades (270 x 480, reescalado por la hoja)
   y se combinó con el `scene.json` de la ronda 1. Es **un solo frame** por ciudad, ya reescalado, y la cámara de la ronda 1 era distinta (camera-fit sin moods), así que la comparación es aproximada. Los frames de la ronda 2
   (`../pac-b-blind2`) no se usaron: ahí solo hay playblasts de arcilla, salvo Lagos.

## Resultados

| Conjunto | Distancia media | Par más cercano | Pares < 0,12 |
|---|---|---|---|
| A. misma ciudad, 5 moods (frames + config) | 0.404 | a-3-a-5 0.243 | 0 |
| A solo frames | 0.360 | a-1-a-5 0.101 | 1 |
| B. 5 ciudades, 1 mood (frames + config) | 0.195 | b-2-b-4 0.137 | 0 |
| B solo frames | 0.251 | b-2-b-3 0.159 | 0 |
| B solo frame 258 | 0.243 | b-2-b-3 0.164 | 0 |
| Ronda 1 sin mood (1 frame + config) | 0.229 | buenosaires-kyoto 0.133 | 0 |
| Ronda 1 sin mood, solo frame | 0.282 | b-3-b-5 0.137 | 0 |

Componentes medias por parte (colour, saliency, composition, config): A 0.40 / 0.28 / 0.44 / 0.45;
B 0.28 / 0.20 / 0.12 / 0.14;
ronda 1 0.25 / 0.35 / 0.19 / 0.17.

### Matriz A (misma ciudad, cinco moods; 1 ash_requiem, 2 fever_haze, 3 grey_vigil, 4 rain_wake, 5 snow_ash_still)

| | a-1 | a-2 | a-3 | a-4 | a-5 |
|---|---|---|---|---|---|
| **a-1** | - | 0.359 | 0.285 | 0.514 | 0.257 |
| **a-2** | 0.359 | - | 0.386 | 0.518 | 0.406 |
| **a-3** | 0.285 | 0.386 | - | 0.524 | 0.243 |
| **a-4** | 0.514 | 0.518 | 0.524 | - | 0.543 |
| **a-5** | 0.257 | 0.406 | 0.243 | 0.543 | - |

Solo frames: 1-5 baja a 0,101 (**por debajo del umbral**), 3-5 a 0,136 y 1-3 a 0,146; 4 (`rain_wake`) queda a 0,55-0,60 de todos.

### Matriz B (cinco ciudades, un mood; 1 Rio, 2 Cairo, 3 Buenos Aires, 4 Prague, 5 Kyoto)

| | b-1 | b-2 | b-3 | b-4 | b-5 |
|---|---|---|---|---|---|
| **b-1** | - | 0.228 | 0.191 | 0.147 | 0.316 |
| **b-2** | 0.228 | - | 0.139 | 0.137 | 0.167 |
| **b-3** | 0.191 | 0.139 | - | 0.139 | 0.254 |
| **b-4** | 0.147 | 0.137 | 0.139 | - | 0.228 |
| **b-5** | 0.316 | 0.167 | 0.254 | 0.228 | - |

Solo frames: media 0,251, mínimo 0,159 (Cairo-Buenos Aires); ninguna pareja bajo 0,12.

### Referencia: ronda 1, las mismas cinco ciudades sin moods (un frame cada una)

| | rio | cairo | buenosaires | prague | kyoto |
|---|---|---|---|---|---|
| **rio** | - | 0.225 | 0.192 | 0.275 | 0.176 |
| **cairo** | 0.225 | - | 0.318 | 0.302 | 0.266 |
| **buenosaires** | 0.192 | 0.318 | - | 0.231 | 0.133 |
| **prague** | 0.275 | 0.302 | 0.231 | - | 0.170 |
| **kyoto** | 0.176 | 0.266 | 0.133 | 0.170 | - |

Cada escena de B contra su propia ciudad de la ronda 1 (solo frames, frame 258): 0,28 / 0,35 / 0,30 / 0,33 / 0,33. Un mood mueve más una escena de lo que separa a dos ciudades distintas.

## Veredicto

**Medido.** A es claramente más variada que B (media 0,40 contra 0,20; 0,36 contra 0,25 solo frames). Ningún par de A ni de B cae bajo el umbral con config incluida; solo frames, `ash_requiem` y
`snow_ash_still` sí (0,101). El hallazgo clave es inverso a la intención: **con un solo mood las cinco ciudades se parecen más entre sí (0,195) que sin mood (0,229)**. El mood unifica el color y la atmósfera; lo que separa ahora las
ciudades es solo el landmark y el trazado de calles.

**A la vista (miré los frames).**

- Parte A: no son cinco piezas distintas sino **dos o tres**. `fever_haze` (cielo naranja cercano, cámara baja sobre el templo, azul violáceo en el suelo) y `rain_wake` (lluvia y una fachada negra que tapa casi todo)
  se distinguen al instante. `ash_requiem`, `grey_vigil` y `snow_ash_still` son **la misma toma con otro matiz de gris**: mismo encuadre del templo al centro, mismo cielo gris con manchas naranjas de humo a ambos lados, mismas fachadas oscuras.
  Todas son melancólicas, pero la melancolía es la de siempre; solo `rain_wake` cambia de verdad el tono (mojado, sin cielo).
- Parte B: las cinco **no colapsan en marrón-naranja** (el mood gris rompe el marrón de la ronda 1, que era el hallazgo de la ronda 1), pero sí colapsan en **una misma composición**: cámara en picado sobre un barrio, cielo gris con las mismas manchas naranjas
  y los mismos focos de luz cálida. Kyoto se distingue (torre fina, ciudad densa, aire más azul); Rio se distingue por la torre y el aura de niebla cálida; Cairo, Buenos Aires y Prague se separan
  sobre todo por el volumen de los edificios. Las manchas naranjas de humo caen en los mismos sitios del cuadro en las diez escenas: viene del `layout`, no del mood, y es el residuo de la observación «el cielo marrón y los fuegos se ven igual en todas las ciudades».
- La métrica y el ojo coinciden en el orden (A mucho más variada que B; el trío gris de A es el más cercano), y el único desacuerdo es de grado: el ojo ve 1-3-5 de A más parecidos de lo que dice la distancia con config (0,24-0,29), porque el config cuenta las claves distintas de preset aunque no se vean.

## Cada mood

| Mood | Juicio | Notas |
|---|---|---|
| `fever_haze` | **Funciona** | Distinto en color (violeta y cielo naranja), cámara y daño; el más lejano al grupo gris |
| `rain_wake` | **Funciona, con reserva** | Muy distinto, pero `near_ground_crawl` deja la cámara contra una fachada y el landmark casi no se ve (hay que añadir una comprobación de oclusión, ver abajo) |
| `ash_requiem` | **Se parece** a `grey_vigil` y `snow_ash_still` | `ashen-noon` es un gris cálido; la ceniza cayendo casi no se ve en el frame |
| `grey_vigil` | **Se parece** a los dos anteriores | La niebla fría apenas se diferencia del cielo gris de los otros |
| `snow_ash_still` | **Se parece** a los dos anteriores | El único rasgo propio es un tinte violáceo del cielo; la nieve no se lee a 270 px |
| `amber_exodus`, `blue_blackout`, `oil_pall_sky`, `salt_silence` | **Sin renderizar** | Se descartaron por la distancia de config; habría que probarlos. `amber_exodus` es el que más se parece al marrón de la ronda 1 |

## Recomendaciones

Sobre los presets (no se tocaron en esta tarea):

1. **Separar el trío gris** con ejes que el ojo lea, no con nombres: dar a `ashen-noon`, `grey-dawn` y `overcast` valores de luma y croma de cielo distintos (un gris cálido casi sin croma contra uno frío y azulado, y uno claro de nieve contra uno oscuro),
   y distinta hora de luz del suelo (`snow_ash_still` con el cielo más claro que el suelo; `ash_requiem` con el cielo más oscuro).
2. **Un rasgo visible a 270 px por atmósfera.** `falling_ash` y `dirty_snow` no se leen: más densidad o tamaño de partícula en primer plano, o partículas con paralaje; si no, no cuentan como diferentes.
3. **Cámara distinta por mood**, no solo `held_breath` frente a `dolly_out`: ahora tres moods encuadran el landmark centrado a la misma altura. Prever ángulos (contrapicado, lateral, picado alto) y distancia, y `rain_wake` con un mínimo de despeje lateral.
4. **Fuegos y humo propios del mood** (`layout` pone cinco incendios grandes por defecto): un mood sin fuego (`grey_vigil`, `snow_ash_still`) debería traer `fires` bajo o nulo; hoy los parches de humo naranja aparecen en todos.
5. **Medir variedad dentro del repertorio**: añadir al registro de moods una distancia mínima entre pares de sus descriptores de frames (no solo config), y avisar si dos moods caen bajo 0,15 con la misma escena.

Sobre el motor (para A, propuestas):

- Un **paso de variedad por ciudad**: que `cli layout` o el mood derive la dirección de cámara, el tamaño del primer plano y la posición del humo de la forma real de la ciudad (costa, colinas, trazado), para que un mood no igualara las composiciones (hoy las cinco ciudades de B comparten encuadre).
- Un **control de oclusión de cámara** en los presets de cámara bajos (`near_ground_crawl`): rechazar o apartar la cámara si una fachada tapa el landmark en los frames de las keys.
- Que los **planos** (`cli planes` dice que el motor ya los expande) pongan detalles distintos de verdad: en los frames finales apenas se ven los grupos de detalle del plano medio y del primer plano, y es lo que separaría las ciudades con el mismo mood.

## Incidencias

- `cli new ... --latlon -22.9,-43.2` falla (`expected one argument`): argparse toma el valor negativo como opción; hay que escribir `--latlon=-22.9,-43.2`. Es del analizador de argumentos de la CLI; sin impacto en esta prueba.
- En las escenas de A, `layout` omitió `crowds.bridge` («no named OSM bridge stays in the mid/lower frame»): es correcto, no es un fallo.
- Ningún error de motor en las diez escenas ni en los 30 frames.
