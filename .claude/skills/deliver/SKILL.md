---
name: deliver
description: Etapas 10 y 11 (render y entrega). Lanza el render completo con permiso, el postproceso, el encode para Instagram, la verificación con ffprobe, los créditos y una versión inmutable. Úsala cuando todo lo anterior esté aprobado.
---

# deliver: render y entrega (etapas 10 y 11)

Coste medido (`docs/PRESUPUESTO.md`): render de 450 frames 1–6 min (GPU, 0,6 s/frame en régimen), post 3–6 min
(CPU), evaluate 2–4 min, bucles + audio + encode 4–8 min: **10 a 25 min de reloj** si no hay vueltas. Disco: unos
24 GB de AOV por render completo (`cli clean --dry-run` para ver qué cachés sobran).

## Antes de pedir la GPU
1. `python -m src.cli status <slug>`: qué está caducado. Un cambio de look no necesita `render`.
2. `python -m src.cli run <slug> --until deliver` **sin** `--allow-full`: se niega si faltan más de 30 frames y lo
   dice; no da el tiempo (usa los números de arriba). Con `plan-change` pendiente, aplícalo antes.
3. Pide permiso al usuario con el coste (regla 8). Si las keys son `PROVISIONAL`, `run` ya usa `--key-gate warn` (sigue
   con el IoU como aviso: sirve para ver el vídeo, no para entregarlo como bueno); si no y `evaluate` ha bloqueado por
   IoU, no rendirices «a ver»: vuelve a `place-and-camera` (`cli key-fit`). Las estimaciones de `run` y `plan-change` están
   calibradas (render 0,20 s/frame; un completo ronda los 640 s).

## Etapa 10: render y post
`python -m src.cli run <slug> --until post --allow-full` (reanudable: caché de AOV por contenido; `--fit` ya está
cacheado si nada cambió). O a mano: `cli render <slug> --workers 4` y `cli post <slug>`.
Criterios: ningún frame falla; `python -m src.cli evaluate <slug>` sobre los 450 frames sin hallazgos altos
(costura 449→0, movimiento, parpadeo, siluetas, texto, interfaz). `evaluate --json` revienta hoy si no hay hojas: usa
la salida de texto.

## Etapa 11 ★: entrega
1. `python -m src.cli run <slug> --until deliver --allow-full`: bucles por idioma, audio, encode al perfil
   (`presets/deliver/ig_story_reel.json`: 1080×1920, 30 fps, H.264 + AAC, Rec.709; también `tiktok`,
   `youtube_16x9`, `gif_loop`), `verify` (ffprobe, 44 comprobaciones) y una versión `vNNN` con notas automáticas
   (`--no-version` para no crearla). `verify` puede fallar por el límite de colores del fotograma héroe (799; París
   da 2006): A lo está mirando; si el mp4 es correcto y `verify` solo falla por eso, dilo al usuario.
2. Créditos (OpenStreetMap ODbL, relieve, tipografías) en `scenes/<slug>/output/`.
3. `python -m src.cli versions <slug>` (fecha, notas, clave de post y hallazgos de cada `vNNN`) y, si hay anterior,
   `python -m src.cli versions <slug> --compare vA vB` (hoja A/B). `evaluate` ya compara con la versión anterior.
4. **Puerta ★:** enseña contact sheet (con las siluetas), preview y hallazgos abiertos; el usuario acepta o pide cambios.

## Si es una modificación
Parche → `plan-change` → `apply` → solo los escalones necesarios (`status` los dice) → nueva versión y hoja A/B.

## París
Si el trabajo ha tocado el motor: `python -m src.validation.golden check --fresh` (render completo de París) antes
de dar nada por bueno.
