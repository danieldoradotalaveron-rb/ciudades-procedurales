---
name: soundtrack
description: Etapa 9 (sonido). Comprueba las fuentes de sonido de las capas, eventos y efectos activos, la mezcla y las medidas (LUFS, true peak, costura, mono). Úsala al cambiar la música, los eventos con sonido o la mezcla.
---

# soundtrack: sonido (etapa 9)

El audio es síntesis procedural (`src/audio`: `synth.py`, `bed.py`, `machines.py`, `human.py`, `incidents.py`,
`space.py`, `master.py`), unos 75 s de CPU por bucle. Nada de audio generado por IA ni muestras sin licencia. Lee
los mismos datos que la imagen: `scene.json::timeline` (cada tipo del motor y cada tipo registrado suena en su
`t_s` más la distancia / 340 m/s), `effects` (cada efecto puede declarar `sound` y `gain_db`) y las capas activas
(`INTEGRATION.md` de cada una: kick de la rave, viento del horizonte, truenos del clima). Mover un evento mueve su
sonido; un cambio de mezcla rehace audio + encode, no los frames.

## Procedimiento
1. Para cada capa, evento y efecto activo, confirma que tiene fuente de sonido (los `INTEGRATION.md`, el
   `effect.py` del efecto, `src/events.py`). Lo que no suena y debería, es un hueco: pídelo a E o A. Las capas plugin
   (`src/layers/library/`) no traen sonido propio: `bird_flock` y `cable_sparks` se emparejan con las recetas de evento
   `birds_takeoff` y `cable_spark` (mismo `t_s`), y `paper_drift` es muda.
2. El audio se genera dentro de `python -m src.cli deliver <slug>` (o `run --until deliver`), así que necesita el
   render completo. Desde la CLI no hay vista previa; STUDIO sí la tiene (`/api/scenes/<slug>/audio`).
3. Medir sin rehacer todo: `python -m src.audio.analyze --wav scenes/<slug>/renders/audio/<fichero>.wav` (informe y
   espectrogramas en `previews`).
4. Criterios: −16 LUFS integrados ±1; true peak ≤ −1 dBTP; costura limpia (`seam_check`: t = 15 s y t = 0 empalman
   sin clic; lo continuo con ciclos enteros por bucle); `phone_sim`: pulso y eventos se oyen en un altavoz pequeño;
   mono compatible; sin silencios no intencionados.
5. La entrega sale con texto y sin texto (`<base>_notext.mp4`); hoy no hay variante sin música desde la CLI (si el
   usuario quiere poner la suya en Instagram, es un hueco: pídelo a B).

## Cuándo pasar a la etapa 10 (`deliver`)
Medidas dentro de rango y cada evento importante suena en su `t_s`. Anota la mezcla elegida en `brief.md`.
