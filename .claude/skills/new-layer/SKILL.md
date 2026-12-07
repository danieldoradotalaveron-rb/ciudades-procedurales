---
name: new-layer
description: Cuando el brief pide algo que la biblioteca no tiene. Primero comprueba kits, efectos, tipos de evento, recetas y presets; una capa o un generador nuevo es el último recurso y empieza por la regla contra el sobreajuste. Úsala solo después de consultar el catálogo.
---

# new-layer: una pieza nueva en la biblioteca

## 0. Antes de escribir código: ¿ya existe como dato?
`python -m src.cli catalog --for "<lo que pide el brief>"` y `cli catalogue`. Y lo que el catálogo aún no indexa:
- un **monumento** es un preset de `presets/landmarks/<type>/` (datos con `_sources`) o un **kit** de
  `presets/kits/<kit>/` (landmark `{"type": "kit", "preset": "<kit>/<preset>"}`); 10 kits con variantes y deterioro;
- un **objeto o escombro** es un preset de `presets/details` (o un grupo `"generator": "kit:<kit>"`);
- una **masa o persona** es un preset de `presets/people` y `people.groups`;
- un **suceso** es una receta de `presets/events`, un tipo registrado de `src/event_types` o un **efecto**
  (`scene.json::effects`, tipos en `src/effects/`); un efecto nuevo es del agente E: pídelo en *Coordinación*;
- un **ambiente** es un preset de `presets/atmospheres`, un look de `presets/looks` (con `pixel_art.palette` y
  `style`) o un mood de `presets/moods`;
- un **sitio** es un perfil de `presets/regions`.
Si algo sirve con otros parámetros, úsalo. Si falta de verdad, anótalo en `docs/HUECOS_BIBLIOTECA.md` (con la regla de los 3 presets que ya usan sus entradas) y en
*Coordinación* con su dueño (B: presets y recetas; G: kits; E: efectos; A: motor) antes de hacerlo tú.

## Checklist de una capa o generador nuevo (en este orden)
1. **Regla contra el sobreajuste (bloquea).** ¿Sirve, solo con parámetros, para al menos otros dos lugares o ideas
   distintos del que la motiva? Escribe esos dos usos en el docstring. ¿Aparece un nombre de ciudad, monumento, calle
   o una medida de un sitio? Va a `presets/` o a `scene.json`. Un adaptador por proveedor de datos es la única excepción.
2. **Ids.** Materiales y FX libres: `REGISTRY` y los `INTEGRATION.md` (núcleo 1–24 y FX 30–35; plugins de biblioteca
   en `src/layers/library/` (FX 100 `dust_motes`, 101 `paper_drift`, 102 `bird_flock`, 103–104 `cable_sparks`; FX 105–199
   libres; plantilla y reglas en `src/layers/library/README.md`); detalles 90–97; personas 98). `register` lanza error en colisión; compruébalo antes.
3. **Semillas.** `rng(cfg["seed"], <id>, k)`; nada con hora ni orden de diccionario.
4. **Bucle.** Ciclos enteros por 15 s o ventana declarada; `t = 15` igual a `t = 0` a precisión de float.
5. **Luces y spots** por grupo con prioridad (192 puntuales y 4 spots en total).
6. **Contrato.** Clase que hereda de `Layer` (`src/layers/__init__.py`) con `name`, `materials`, `fx_kinds`, `static`,
   `lights`, `dynamic`, `fx`, `uniforms`, `enabled`; registrada en `src/layers/builtin.py`; parámetros desde su bloque
   de `scene.json` con valores por defecto genéricos; posiciones por `{"place": {...}}`, nunca fijas.
7. **Shaders** en `shader_snippets.glsl` del paquete, con las marcas de pegado de las otras capas.
8. **`INTEGRATION.md`** (formato de `src/rave/INTEGRATION.md`): ficheros, ids, colocación, luces, paleta, audio, bucle.
9. **`preview.py`** autónomo (arnés EGL) con hoja de contacto en `scenes/<slug>/previews/`.
10. **Test** sin GPU en `tests/` (modelo `tests/test_layers.py`): registro sin colisiones, determinismo, cierre de bucle.
11. **París no se rompe.** Capa nueva y desactivada por defecto: demuéstralo con `python -m src.validation.golden check`.
    Y recuerda: editar `src/` fuera de `NOT_ENGINE` cambia la clave de render de todas las escenas.
12. **Catálogo.** `python -m src.cli catalog` la recoge solo; no lo escribas a mano. Anúnciala en *Coordinación*.

## Cuándo has terminado
La regla contra el sobreajuste se cumple y está escrita, los tests pasan, el `INTEGRATION.md` describe cada id, y la
pieza se ha usado en una escena distinta de la que la motivó (un frame en blocking basta). Vuelve a `layout-layers`.
