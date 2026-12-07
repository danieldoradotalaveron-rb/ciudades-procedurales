# Datos de K3 desde el generador de siluetas (K6d)

Para B, que entrena. K no entrena: da datos y mide. Código: `src/silgen/dataset.py`.

    python -m src.silgen.dataset --n 30000 --out ~/.cache/pac/keyfit/silgen_v1 --workers 8 [--mix 1,1] [--seed 0] [--start N]

Solo CPU, ~20 pares/s por proceso (~18 KB por par). El resultado de un par depende solo de `(índice, seed)`: es el mismo
con 1 o con N procesos (lo fija `tests/silgen/test_dataset.py`) y se puede reanudar con `--start`.

## Formato (compatible con A17, `src/pipeline/synth_data.py`)

    <out>/<dominio>/<id:07d>.npz   silhouette uint8 (480, 270), 0 = figura (como las keys)
                                   classes    uint8 (480, 270), clases de src/pipeline/classes.py (0 = sky = sin figura)
                                   instances  uint16 (480, 270), ids estables dentro de la secuencia (0 = fondo)
                                   layers     uint8 (480, 270), banda de pseudo-profundidad 1..8 (0 = fondo)
    <out>/<dominio>/<id:07d>.json  domain, id, seed, scene_id, sequence, family, hero, event, keyframe, beat, split,
                                   camera (exacta), horizon_y_px, hero_id, figure_classes, objects[{id, name, class,
                                   layer, area, bbox}]
    <out>/manifest.jsonl           id, domain, split, scene_id, family, hero, event, keyframe, on_theme

- `silhouette` y `classes` son las dos entradas de A17; en A17 la silueta sale de elegir al azar unas clases como
  figura, aquí es el dibujo completo y `silhouette == 0` ⇔ `classes > 0` ⇔ `instances > 0`.
- **Dominios:** `silgen_elevation` (alzado frontal 2D, como el pack del usuario) y `silgen_perspective` (cámara elevada con
  punto de fuga). El tercer dominio, `engine_perspective`, son los pares de A17. Un par pertenece a un dominio; las tres
  keys de una secuencia comparten dominio y ids de objeto.
- **`camera`** es la cámara exacta del dominio, no la de A17 (`look_at_xy`, `bearing_deg`...): en alzado
  `{model: "elevation_2d", zoom, cam_x, cam_y, ...}`; en perspectiva `{model: "pinhole_billboard", f_px, cam_height,
  horizon_y_px, cam_x, cam_z, vanishing_point_px}`. No son intercambiables con la cámara 3D del motor: sirven para una
  cabeza de cámara por dominio o para medir, no para mezclar sus valores en una sola regresión.
- **Variedad:** las secuencias empiezan en el índice 36 (nunca se usan las 36 del pack v1, que quedan como prueba externa),
  salen solo de familias del tema (`--themes all` añade las de estrés), y la cámara se perturba alrededor de los tres
  beats (zoom ±15 %, desplazamiento, altura, horizonte).
- **Particiones por secuencia** (5 % test, 5 % val, 90 % train), sin fugas entre las tres keys de una escena.

## Mezcla propuesta (a decidir por B)

La brecha de dominio es el riesgo: el generador es plano y de formas limpias; el motor es 3D con ruido real.

| Fase | Motor (A17) | silgen perspectiva | silgen alzado | Para qué |
| --- | --- | --- | --- | --- |
| Preentrenar | 20 % | 40 % | 40 % | formas, clases y orden de capas con muchos ejemplos baratos |
| Entrenar | 50 % | 35 % | 15 % | el motor manda; el generador aporta variedad de composición |
| Afinar | 100 % | 0 | 0 | nada del generador en la última pasada |

Con `--mix a,b` se fija la proporción alzado/perspectiva (por defecto 1:1). Con 30.000 pares hay unas 10.000 secuencias.

## Evaluación por dominio (propuesta)

1. **Un conjunto de validación por dominio** (`split=val`), nunca mezclado: IoU de siluetas reconstruidas, exactitud por clase
   (landmark, building, smoke, people, ground) y error de la cabeza de cámara donde exista.
2. **Prueba de transferencia:** entrenar solo con silgen y evaluar sobre `engine_perspective` (val). Entrenar solo con el motor
   y evaluar sobre silgen. La diferencia mide la brecha de dominio y qué aporta el generador.
3. **Prueba externa:** las 36 siluetas del pack v1 (partición `test` de `src/silbench/pack.py`, 4 secuencias) y el banco
   `python -m src.silbench run`, que mide el sistema completo. Es ciega: no se ajusta nada mirando estas cuatro.
4. **Curva de datos:** 2.000 / 10.000 / 30.000 pares por dominio, para ver cuándo satura el generador.
5. Informar siempre por dominio, y las familias de estrés (si se generan con `--themes all`) aparte.

Límite conocido: las etiquetas de instancia son la composición visible (un hueco cortado en un edificio también lo
corta en los de detrás, como en la silueta); no hay oclusión parcial entre instancias.
