---
name: timeline-and-text
description: Etapas 6 y 8 (timeline y texto). Eventos del motor, tipos registrados y recetas anclados a las keys, efectos sobre edificios, kicks de cámara, y el texto con sus traducciones dentro de zonas seguras. Úsala al mover eventos o efectos en el tiempo o al cambiar frase, idiomas o tipografía.
---

# timeline-and-text: eventos, efectos y texto (etapas 6 y 8)

## Timeline y efectos (etapa 6)
Tres familias, todas en `scene.json`:
- **`timeline`**: `{"id", "type", "t_s", "dur_s", …}` con los tipos del motor (`flash`, `flare`, `blackout_wave`,
  `landmark_lights_fail`, `explosion`, `teargas_volley`, `police_charges`, `molotov_throws`) y los tipos registrados
  de `src/event_types` (`building_collapse`: `at`, `max`, `radius_m`, `dur_s`, `chunk_m`, `toward`, `shake`, `flash`),
  que traen su luz, cámara, sonido y geometría a través de efectos. Las recetas de `presets/events` (11:
  `aftershock`, `facade_collapse`, `drone_sweep`, `distant_siren`, `partial_blackout`, `birds_takeoff`, `cable_spark`…) se
  expanden a estos tipos (`birds_takeoff` y `cable_spark` suenan mejor con las capas plugin `bird_flock` y `cable_sparks`
  en el mismo `t_s`):
  `python -m src.events_lib expand <receta> --seed N --t S`; el mood ya metió las suyas.
- **`effects`**: `{"id", "use": tremor|collapse, "target": {landmark|region|buildings|screen}, "window": {t_s, dur_s}
  o {at_event, plus_s, dur_s}, "envelope": linear|ramp_hold|decay|pulse|stutter|hold, "params", "seed", "persist"}`.
  Contrato completo en `src/rendering/effects_runtime.py`. Un efecto anclado a un evento se mueve con él.
- **`camera.drama.kicks`**: golpes de cámara; los efectos pueden añadir el suyo (`camera_kick` lo escala).

Reglas:
- Anclar a una key: `"t_s": {"event": "k2"}`; mover la key mueve el evento y sus efectos.
- Ningún evento cruza la costura 449→0 salvo a propósito; lo no periódico lo cubre `output.loop_blend_frames`.
  Un derrumbe persiste hasta el final del bucle (`persist`): colócalo pronto o acepta el salto cubierto.
- Un evento que la cámara no ve no existe: `cli frame` en su `t_s`. `layout` recoloca la explosión si queda detrás de
  un edificio (lo dice en su salida).
- La luz llega antes que el sonido (distancia / 340 m/s); los efectos y eventos ya lo calculan.
- La plantilla trae `flash_0`, `flare` y `blast_1` (8,6 s) de París: quita lo que el brief no pida.

Procedimiento: parche → `python -m src.cli plan-change <slug> patch.json` (una ventana temporal solo rehace sus
frames; un kick rehace todo) → `apply` → `python -m src.cli playblast <slug>` → `python -m src.cli evaluate <slug>
--playblast` (tramos muertos, costura, gancho inicial, cada evento percibido).

Puerta: ningún evento sale mal de la costura y cada uno se percibe en el playblast.

## Texto (etapa 8)
Bloque `text` (`font_*`, `block_top`, `safe_top`, `safe_bottom`, `line1..4` con `in_s` y `fade_s`, `out_s`,
`bake: false`) y `scenes/<slug>/translations.json` (`order`, `names`, líneas por idioma). La plantilla deja cuatro
líneas `PENDING`: escríbelas con el usuario. Con `bake: false` el texto se añade en la entrega, un bucle por idioma;
**`cli frame` no lo pinta**: la comprobación es `cli evaluate` (solape del bloque de texto con el negro de cada key,
≤ 5 %, y con el héroe) y, si quieres verlo, un `bake: true` temporal en un `frame --stage final`.

1. Escribe las líneas y sus traducciones; alfabetos no latinos necesitan su fuente (`src/typography/MULTILINGUAL_INTEGRATION.md`).
2. `python -m src.cli render <slug> --frames F1,F2,F3` + `post` + `evaluate`: el hallazgo «el texto tapa la silueta»
   trae un `block_top` sugerido. Ajusta `block_top` dentro de `safe_top..safe_bottom` y fuera del héroe.
3. Un cambio de texto rehace solo bucles + encode, no el render.

## Cuándo pasar a la siguiente etapa
Tras la timeline: etapa 7 (`look-dev`). Tras el texto: etapa 9 (`soundtrack`). Todo anotado en `brief.md`.
