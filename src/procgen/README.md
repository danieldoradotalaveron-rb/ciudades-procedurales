# Generadores procedurales

Paquete CPU independiente del motor. Produce mallas trianguladas en metros, con
Z hacia arriba y el origen en la base. No importa `src.core`, `src.scene` ni
`src.rendering`.

## Contrato

Toda salida es un `Mesh` con:

- `positions: float32[N, 3]`
- `normals: float32[N, 3]`
- `faces: int32[M, 3]`
- `material: str`

## Fuentes y grupos escultóricos

`generate_fountain(params, grid_size)` (en `fountain.py`) genera cualquier fuente
a partir de datos: un vaso (diámetro, altura, borde, pedestal opcional), una lista
de `tiers` (tazas superpuestas, cada una con `radius_m` y `height_m`) y una lista
de `bodies`. Cada cuerpo lleva una primitiva SDF (`ellipsoid`, `sphere`,
`rounded_box`, `cylinder_z`, `capsule`, `torus_z`, `torus_x`), `size`, `position`,
`yaw_deg` y `mirror_x` opcional. Los cuerpos se escriben en un marco de referencia
(`reference_size_m`) que se estira a `sculpture_size_m`. El frente es +Y. El LOD es
la resolución de la rejilla y no cambia las dimensiones.

Los monumentos concretos son datos en `presets/landmarks/fountain/*.json`
(`cibeles`, `three_tier`, `obelisk_basin`); cada uno lleva `_sources`, `_notes` y
`_expected` (anchura y altura objetivo, que usan los tests).

```python
from src.procgen.fountain import generate_fountain, load_preset

mesh = generate_fountain(load_preset("three_tier"), grid_size=(112, 112, 64))
```

`generate_cibeles`, `CibelesParameters` y `cibeles_sdf` (`cibeles.py`) están
obsoletos: son un envoltorio de `generate_fountain(load_preset("cibeles"))`.
Fuente de las medidas del preset `cibeles`:
<https://patrimonioypaisaje.madrid.es/portales/monumenta/es/Monumentos-y-Edificios-Singulares/Monumentos/Fuente-de-Cibeles/>.
`grid_size` puede ser un entero o `(nx, ny, nz)`; el resultado se normaliza a
`min(z) == 0`.

## Gramática regional

`generate_building(width_m, depth_m, region=..., floors=..., seed=...)`
combina basamento, retranqueo superior, cornisa y cubierta. Devuelve un solo
`Mesh`; el campo `material` identifica la familia regional completa.

Estilos: el único estilo incorporado en el código es `generic` (regla neutral con las cuatro cubiertas). Los
demás salen de datos: `RegionStyle.from_profile(profile)` lee el bloque `architecture.grammar` de un perfil
regional (`floors`, `storey_height_m`, `upper_setback_m`, `upper_setback_floors`, `roof_types`, `roof_pitch_deg`,
`material`) y `load_region_style(path)` carga un perfil de `presets/regions/`. `region=` acepta un `RegionStyle`,
una ruta a un perfil, `"generic"` o el id de un perfil incluido (`available_regions()` los lista). Un perfil sin
bloque `grammar` cae en `generic` con su propio `floor_height_m` y `roof_pitch_deg`. `building_recipe()` permite
inspeccionar la regla elegida. La selección se deriva de BLAKE2, por lo que un mismo `region` y `seed` es
determinista entre procesos y versiones de Python.

## Dependencias y pruebas

Instala `REQUIREMENTS.txt`. Los tests usan rejillas pequeñas, solo CPU, sin red
ni render:

```bash
pytest -q tests/procgen
```

## Manzanas de cuadrícula y agrupaciones de torres

- `grid_block(GridBlockParameters(...))`: manzana de cuadrícula genérica. Chaflán
  (`chamfer_length_m`, 0 = esquina recta), patio opcional (`buildable_depth_m`,
  `courtyard_built_fraction`, `courtyard_setback_m`), parcelas
  (`parcels_per_side` o `parcel_frontage_m`) y plantas por parcela con variación
  determinista por `seed`. `GridBlockParameters.from_profile(...)` lee
  `architecture.block_geometry` de un perfil regional (p. ej.
  `presets/regions/barcelona.json`). Los juegos de parámetros de prueba están en
  `tests/procgen/data/`. Frentes de parcela, retranqueo y alturas por planta son
  convenciones de producción.
- `spire_cluster(spec)`: agrupación genérica de torres o agujas (SDF + marching
  cubes) con cuerpo base opcional (cajas o planta extruida). El spec es un dict
  (formato en el docstring de `spires.py`). Los datos de cada lugar viven en
  `presets/landmarks/*.json`; la Sagrada Família (18 torres, fuentes y
  discrepancias de altura de los apóstoles, +-10 m) está en
  `presets/landmarks/spire_cluster/sagrada_familia.json`. Presets de test (catedral gótica de
  dos torres, rascacielos) en `tests/procgen/data/`. Base en z = 0.
