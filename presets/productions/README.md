# Recetas de producción (P5)

Un «arranque» completo y probado para un vídeo del tema: mood (look, atmósfera, daño, cámara, planos y eventos),
capas activas, efectos sobre edificios, estilo de render y notas de sonido y de siluetas. Datos, nunca código: una
receta es un fichero JSON que `scripts/producto/produccion.py` convierte en un parche de `scene.json` y aplica con
`src.agent.patch.apply_patch` (queda anotado en `brief.md`, como cualquier `apply`).

    python scripts/producto/produccion.py list
    python scripts/producto/produccion.py apply <slug> <receta> [--write] [--seed N]
    python scripts/producto/produccion.py test plan.json --out docs/producciones/<fecha>   # hoja de contacto por receta

Formato:

| Clave | Qué es |
| --- | --- |
| `_description`, `_notes`, `_suits`, `_keys` | prosa: tono, para qué héroes y siluetas sirve, qué pide a las keys |
| `mood` | nombre de `presets/moods` (obligatorio; trae look, atmósfera, daño, cámara, planos y eventos) |
| `layers` | la lista completa de `scene.json::layers` (sustituye a la de la escena) |
| `effects` | entradas de `scene.json::effects`; `"$hero"` se sustituye por el id del landmark héroe y `"$k1"`, `"$k2"`, `"$k3"` por el `t_s` de cada key |
| `pixel_art` | `style` = `{"kind": pixel\|smooth\|mono\|halftone, ...}` (los parámetros `levels`, `ink`, `paper`, `black`, `white`, `gamma`, `cell`, `light_dots`, `keep_fire` van dentro del diccionario) y `palette` (`ramps`, `tint`), por encima del look del mood |
| `planes_density` | 0..1 para todos los planos del mood (opcional) |
| `sound` | prosa: qué debe oírse (las fuentes las traen las capas, eventos y efectos) |

Probada en al menos dos ciudades distintas (regla contra el sobreajuste): `docs/PRODUCCIONES.md` tiene la hoja de
contacto de cada receta y lo que se vio.
