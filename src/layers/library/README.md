# Capas de biblioteca (plugins)

Una carpeta por capa: `src/layers/library/<nombre>/`.

| Archivo | Qué |
| --- | --- |
| `layer.py` | Una clase `@register` que hereda de `LibraryLayer` (`src/layers/__init__.py`). Se descubre sola; no se importa a mano |
| `material.glsl` | Opcional: `int lib_<nombre>_material(int mat, vec3 P, vec3 N, vec2 uv, float seed, float p0, float p1, float time, inout vec3 albedo, inout vec3 emis, inout float rough, inout float thin, inout float wet, inout float ao)` |
| `fx.glsl` | Opcional: `int lib_<nombre>_fx(int kind, vec2 uv, float seed, float p0, float p1, float time, out vec4 color)` |

Reglas:

- **Opt-in.** La capa se construye solo si la escena trae su bloque (`scene.json::<nombre>`), así que añadir un plugin no cambia ninguna escena existente.
- **Ids.** Los de material y de FX van en 100–199, y el registro rechaza colisiones. Pide tu rango en *Coordinación* para no pisar a otro plugin.
- **Retorno de las funciones GLSL.** 0 = no es mío, 1 = sombreado, 2 = descartar el fragmento. Las utilidades del motor (`hash11`, `fbm`…) están disponibles.
- **Pixel art.** `pixel_classes = {material: "thin" | "arch"}` decide cómo se pixela cada material.
- **Determinismo y bucle.** Todo sale de `rng(seed, …)` y el movimiento usa armónicos del bucle de 15 s.
- **Plantilla.** `dust_motes/` (FX kind 100). Ningún nombre de lugar en el código.

## C allocations (ids 101-199, plugin layers by agent C / B)

| Layer | Material ids | FX kinds | Notes |
| --- | --- | --- | --- |
| `dust_motes` (A8 template) | - | 100 | additive specks |
| `paper_drift` | - | 101 | paper sheets on the wind (over blend) |
| `bird_flock` | - | 102 | bird silhouettes, wheel or takeoff at `t_s` |
| `cable_sparks` | - | 103 (spark), 104 (glow) | additive; 0-4 point lights, TRIM rank 2 |

Free for the next plugin: materials 100-199 (none taken), FX 105-199. `tests/layers_library` checks there are no collisions among
`REGISTRY` and that all C ids lie in 101-199. Each layer folder has `INTEGRATION.md`, `preview.py` and a block
`validate()` / `describe()` (the catalog lists it); shared helpers are in `_util.py` and `_preview.py`.
