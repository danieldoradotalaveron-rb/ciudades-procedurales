---
name: look-dev
description: Etapa 7 (look). Mood, look, atmósfera, fuegos, grade, paleta y estilo de pixel art sobre la caché de AOVs, y validación de las siluetas y las métricas temporales. Úsala para cambiar el aspecto sin tocar cámara ni geometría.
---

# look-dev: mood, atmósfera, grade y paleta (etapa 7)

## Idea
El look vive en `scene.json::grading`, `pixel_art`, `atmosphere`, `fires`, `smoke`. Cambiarlo es barato: `post` sobre
la caché de AOV, sin GPU. Cambiar cámara, capas o geometría vuelve a `render`. `plan-change` lo dice antes de aplicar.

## Qué hay
- **Moods** (`cli mood --list`, 9): el arranque. `python -m src.cli mood <slug> <nombre> --write` cambia look,
  atmósfera, daño, cámara, planos y eventos de una vez (también la cámara: hazlo antes de la etapa 3 o acepta el render).
- **Looks** (`presets/looks`, 12) por `extends: ["looks/<id>"]`; **atmósferas** (`presets/atmospheres`, 10) por
  `planes.atmosphere.recipe` o el bloque `atmosphere`.
- **Estilo de render** `pixel_art.style` = `{"kind": …, …}`: `pixel` (el de siempre), `smooth` (sin paleta ni dither),
  `mono` (`levels`, `ink`, `paper`, `keep_fire`; el que mejor lee de noche), `halftone` (`cell`, `light_dots`). Los
  dos últimos leen el brillo entre `black` (0,015) y `white` (0,30) con `gamma`: en una escena brumosa o clara sube
  `white` o todo sale papel (receta `niebla_salada`); un `halftone` sobre noche cerrada sale un campo de puntos. No
  normalices por frame (parpadea): mide una vez `src.compositor.styles.suggest_levels([frames de las keys en la
  rejilla de arte])` y escribe el `black` y el `white` que devuelve en el `style` del look o de la receta.
- **Paleta por look** `pixel_art.palette`: `{"ramps": {grupo: [paradas sRGB]}, "tint": [r, g, b]}`: una noche azul o
  un sepia de verdad. Los 12 looks aún no la usan: con la paleta fija, `blue-night` sale ámbar. Si el mood promete un
  color, ponlo en la escena con `palette` (o pide a B el look nuevo).
- Un preset puede heredar de otro de su familia (`extends` dentro del preset): un look nuevo es un fichero de
  diferencias en `presets/looks`, no una copia.

## Procedimiento
1. Parte del mood o del look; cambia valores en la escena con un parche (`plan-change` → `apply`); los presets son
   datos compartidos, no los edites por una escena.
2. `python -m src.cli render <slug> --frames F1,F2,F3,0,225` si hace falta AOV, y `python -m src.cli post <slug>
   --frames F1,F2,F3,0,225`. Mira los PNG reducidos a 360 px de ancho: el foco tiene que leerse en un móvil.
3. `python -m src.cli evaluate <slug>`: hallazgos localizados (tiempo, severidad, parche sugerido), hoja de siluetas.
   `--verify-suggestions` comprueba con GPU que la sugerencia de cámara sube el IoU antes de aplicarla.
4. Tope: 5 vueltas y 20 minutos; si no converge, enseña lo mejor y qué falla.

## Criterios (puerta de la etapa)
- IoU de las 3 keys ≥ 0,6 en su frame y ≥ 0,5 en ±0,3 s, medido sobre la luminancia final: un grade que aplana los
  valores la rompe, y un héroe claro sobre cielo claro también.
- Foco visible y sin hallazgos altos (movimiento, parpadeo, saliencia, contraste a tamaño móvil, interfaz de
  Instagram, costura del bucle). Proporción de oscuros ≥ 0,8 (look nocturno por defecto).
- Cada clase (fuego, cielo, neutros) en su rampa; un FX mal clasificado sale del color de lo que hay debajo.
- Lo propio de un lugar (colores del alumbrado) va al preset de región, no a código.

## Cuándo pasar a la etapa 8
IoU en verde y cero hallazgos altos abiertos; los medios anotados en `brief.md`.
