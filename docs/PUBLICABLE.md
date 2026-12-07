# Lista de comprobación: ¿es publicable? (P6)

Para quién: el orquestador (Claude) en la puerta ★ de entrega, y el usuario que mira el resultado. Qué comprueba la
máquina (`cli evaluate`, `verify`, `src/audio/analyze`), qué tiene que mirar una persona, y qué defectos vistos en el
ensayo del 25 oct no los ve ninguna métrica todavía (pedidos a B al final). Agente PRODUCTOR (P).

Umbrales: los de `PLAN.md` y las skills; `cli evaluate --thresholds '{...}'` los cambia por escena.

## 1. Lo que mide la máquina (hallazgos de `cli evaluate` y `verify`)

| Pregunta | Métrica / comprobación | Umbral | Componente |
| --- | --- | --- | --- |
| ¿Se lee la silueta en cada key? | IoU key–frame final a tamaño móvil | ≥ 0,6 en el frame; ≥ 0,5 en ±0,3 s | `keys` (alta, bloquea) |
| ¿El texto rompe la silueta? | solape del bloque de texto con el negro de la key | ≤ 5 % | `keys`/`text` (alta) |
| ¿El foco se ve? | foco visible, saliencia del foco, ocluido, bajo la interfaz | `focus_visible_min`, `focus_saliency_min` | `focus` (alta) |
| ¿Hay movimiento, sin tramos muertos? | energía de movimiento, tramos muertos, gancho inicial | `motion_min`, `dead_stretches`, `hook` | `motion`, `hook` (media) |
| ¿Parpadea? | `flicker_max` | | `flicker` |
| ¿Cada evento se percibe? | cambio en la ventana de cada evento | `event_change_min` | `events` |
| ¿El bucle cierra? | salto 449→0 frente al paso mediano (imagen) y `seam_check` (audio) | ratio ≈ 1; sin clic | `seam` |
| ¿La interfaz de Instagram tapa algo? | solape del foco y del texto con `presets/deliver/*_mask.json` | `ui_overlap_max` | `ui` |
| ¿Es oscuro como pide el tema? | proporción de oscuros | ≥ 0,8 | look-dev |
| ¿Se distingue de los vídeos anteriores? | distancia de distinción con el índice (`--distinction`) | umbral de C10 | `distinction` |
| ¿El sonido está a nivel? | LUFS integrados, true peak, mono, huecos | −16 ± 1 LUFS; ≤ −1 dBTP | `src/audio/analyze` |
| ¿El fichero es el perfil? | ffprobe: 1080×1920, 30 fps, H.264 + AAC, Rec.709, 44 comprobaciones | `verify` pasa | `verify` |
| ¿Los créditos existen? | OSM (ODbL), relieve, tipografías | fichero presente | `deliver` |

## 2. Lo que tiene que mirar una persona (contact sheet, preview y 3 frames a 360 px de ancho)

Orden de importancia. Con una respuesta «no» no se publica.

1. **Héroe.** ¿Se reconoce qué es (basílica, puente, cúpula, torre) en el primer segundo y a tamaño móvil? ¿Tiene
   detalle propio (huecos, bandas, textura) o es una forma lisa? ¿Está donde la silueta lo pide?
2. **Lugar.** ¿La ciudad parece esa ciudad (trama, alturas, relieve, agua donde la hay) o «París en llamas» otra vez?
   ¿Hay agua debajo de un puente, ladera donde hay colina?
3. **Tema y tono.** Ciudad semidestruida, masas, melancolía. ¿Hay personas visibles? ¿El daño se ve en los edificios?
   ¿El color es el que prometía el mood (azul de noche, sepia, gris) o el ámbar de siempre?
4. **Composición.** Horizonte en el tercio superior; nada importante en las zonas de interfaz; texto dentro de las
   zonas seguras y fuera del héroe; nada cortado de forma fea en ninguno de los tres frames clave.
5. **Movimiento y ritmo.** El playblast y el preview: algo pasa en cada tercio; los eventos se ven donde la cámara
   mira; la cámara no entra en edificios ni bajo el relieve; el bucle no «salta».
6. **Texto.** Frase real (no `PENDING`), legible en todos los idiomas (sin cuadrados vacíos), tamaño de móvil.
7. **Sonido.** Se oye el pulso y los eventos en un altavoz pequeño; costura sin clic; nada que suene a muestra.
8. **Variedad.** Puesto junto a los dos vídeos anteriores, ¿se distingue por héroe, look, capas y eventos, no solo
   por la semilla?

## 3. Defectos que vi y que las métricas no ven (peticiones a B)

| Defecto visto (ensayo 25 oct) | Por qué la métrica calla | Métrica pedida |
| --- | --- | --- |
| Florencia sin héroe (landmark con id `hero`, invisible) | el foco se calcula sobre el material del landmark; si no hay píxeles, el hallazgo de foco no salta en `evaluate` sobre 5 frames (solo salió en la prueba a ciegas con 450) | **Héroe presente**: píxeles del material de foco > 0 en las tres keys, alta; y que `validate` rechace el id reservado |
| Puente sobre tejados (sin río) | nada relaciona un landmark `bridge` con agua | **Coherencia landmark–lugar**: `bridge` exige agua bajo la luz; `dome`/`spire` exigen suelo; aviso en `layout` |
| Mood azul que sale ámbar | la proporción de oscuros y la paleta por clases no comparan con el look pedido | **Color del look**: distancia entre el tinte medio del frame y el `_palette` o `tint` del look/mood; media |
| Héroe liso sin ventanas junto a fachadas con detalle | ninguna métrica mide detalle interno del foco | **Detalle del foco**: varianza de luminancia dentro de la máscara del foco frente a la de los edificios vecinos; media |
| Texto `PENDING` | `evaluate` mide posición, no contenido | **Texto placeholder**: hallazgo alto si una línea contiene `PENDING` o está vacía en algún idioma de `translations.json` |
| Siete eventos de plantilla sin pedir (París) | `events` mide que se perciben, no que se pidieron | **Eventos sin origen**: aviso si un evento no viene del mood, del brief ni de un `apply` anotado |
| `key-fit` 0,73 y `evaluate` 0,38 sobre las mismas keys | tres máscaras distintas | **Una sola máscara** (P→B F8) y el IoU de arcilla reportado junto al final en la hoja de siluetas |
| Playblast con `polarity_used: void` que aprueba todo | la polaridad se elige por conveniencia | **Polaridad fijada** por la key (`keys[].polarity`), nunca elegida |
| Personas invisibles a tamaño móvil (< 3 px) | `focus` mira el héroe, no las masas | **Masa legible**: píxeles de la clase `people` en el mapa de clases a 270×480 en al menos una key |

## 4. Procedimiento en la puerta ★ de entrega

1. `python -m src.cli evaluate <slug>` sobre los 450 frames: cero hallazgos altos, o cada uno explicado al usuario.
2. `python -m src.audio.analyze --wav …`: medidas en rango.
3. Contact sheet con las tres siluetas al lado, preview a tamaño móvil, y la lista de la sección 2 contestada.
4. `python -m src.cli versions <slug> --compare vAnterior vNueva` si hay versión anterior: la hoja A/B.
5. Anotar en `brief.md` el veredicto y lo que queda abierto. Solo entonces el usuario decide publicar.
