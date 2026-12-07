# Kits recursivos (G7)

Para quién: quien componga escenas (agentes y personas) y quien conecte los kits al motor. Código en `src/kits/`, presets en `presets/kits/<kit>/`, tests en `tests/kits/`. Todo es geometría procedural en CPU (regla 1), determinista (regla 2) y sin ningún lugar en el código (regla 5: una catedral concreta es un preset).

## Qué hay

| Kit | Presets | Variantes (parámetro) | Interior | Piezas secundarias |
| --- | --- | --- | --- | --- |
| `cathedral` | gothic_twin_spire, romanesque_single_tower, brutalist_slab_nave, gothic_ruined_shell, chapel_small | `style`: gothic, romanesque, brutalist | sí (nave hueca, `interior_entry`) | nave, naves laterales, transepto, torres con aguja, rosetón, ábside, contrafuertes o aletas |
| `brutalist_block` | long_slab_on_pilotis, stepped_terraces, tower_slab_cores, squat_megablock | pilotis, escalonado, voladizos, aletas, núcleos | con pilotis (`pilotis_entry`) | pilotis, voladizo, aletas, núcleos de escalera, bandas de ventanas |
| `industrial_plant` | refinery_stacks, tank_farm, foundry_sheds, dockside_cranes | nº de chimeneas, depósitos, naves, grúas | no | chimeneas con anillos, depósitos, tuberías con soportes, naves dientes de sierra, grúas torre |
| `tower` | stone_keep_round, watch_tower_slim, water_tower_braced, signal_tower_three_legs, brutalist_stack | `rule`: medieval, industrial, brutalist | no | zócalo, almenas, cubierta cónica, patas, depósito, volúmenes apilados |
| `ruin_field` | scattered_stone, concrete_rubble_plain, monument_garden, cathedral_aftermath, industrial_aftermath | `source`: otro kit y su estado | no | montones, muñones de muro, columnas, arcos, monumentos caídos |
| `tiered_tower` | pagoda_five_tiers, minaret_slim, stepped_temple_terraces, pagoda_ruined | `rule`: pagoda, minaret, stepped_temple | no | pisos que se encogen, aleros, balcones, remate |
| `windmill` | tower_mill_four_blades, turbine_three_blades, post_mill_trestle, tower_mill_broken_blades | `rule`: tower_mill, turbine, post_mill | no | torre, cúpula o góndola, aspas que giran (`rotate`) y que se rompen y cuelgan |
| `ship` | liner_aground, barge_with_crane, ferry_two_decks, liner_broken_back | `hull`: liner, barge, ferry | no | casco en segmentos que se parte por el medio, superestructura, chimeneas con humo, mástiles, grúas |
| `wheel` | observation_wheel, ring_no_cabins, gasometer_ring, observation_wheel_fallen | `form`: observation, ring, gasometer | no | anillo, radios, cabinas, bastidor en A; al ceder el bastidor la rueda cae y queda tumbada |
| `bridge_span` | stone_arches_four, girder_viaduct, suspension_three_spans, stone_arches_one_span_down | `rule`: arch, girder, suspension | no | pilas, tableros por vano que cuelgan de la pila que queda y caen al hueco, hastiales, tirantes |

Las piezas secundarias se comparten entre kits (`src/kits/parts.py`): el eje de torre de `tower` es el mismo que el de las torres de `cathedral`, la losa rota sirve a los cuatro, la tubería a `industrial_plant`.

Los cinco últimos (`tiered_tower`, `windmill`, `ship`, `wheel`, `bridge_span`) responden a los huecos que el mapeo de siluetas (`docs/SILUETAS.md`, K→G) encontró en la biblioteca: pagoda y minarete, molino y aerogenerador, casco, noria y gasómetro, y el estado de daño que el generador de puentes no tiene.

## Contrato v2 (superconjunto del de `src/details`)

```python
from src.kits import build, attach, footprint
res = build("cathedral", "gothic_twin_spire", seed=3, state=0.5)      # KitResult
res.meshes          # list[Mesh] de src/procgen, una por material (metros, Z arriba, base en z = 0): la geometría ESTÁTICA
res.part_meshes     # {parte: list[Mesh]} de las partes que anima algún comportamiento (`Behaviour.params["part"]`), con el pivote en `Behaviour.pos`
res.all_meshes()    # estática + partes animadas en reposo: lo que dibuja un consumidor sin animación (adaptador, huella, vista previa)
res.sockets         # Socket(id, kind, pos, dir, size_m, accepts)
res.behaviours      # Behaviour(id, kind, pos, cycles, params, event)
res.tags            # family, style, interior, grounded, height_m, scale_m, state_name
res.debris          # {"volume_m3", "radius_m", "extent", "materials"}: lo que perdió al deteriorarse
res.footprint()     # siluetas frontal, lateral y de planta (máscaras) + medidas
```

- **Compatible con los generadores de detalle:** cada módulo tiene `generate(params, seed, lod)` → `list[Mesh]`, acepta el diccionario del instanciador (`{"params": {...}, "seed": n, ...}`, con rangos `{"range"}` y `{"choice"}`) y el parámetro extra `state`.
- **Estados de deterioro 0..1:** 0 intacto, ~0,3 dañado, ~0,6 derrumbado, 1 escombro (`state_name`). Por debajo de 0,08 todo está intacto. Cada parte tiene un rango estructural: los tejados, agujas y voladizos caen primero y la cimentación la última. El azar de cada parte sale de `(semilla, kit, id de parte)`, no del estado, así que el mismo ruido da una ruina coherente a lo largo de todos los estados. Lo perdido se conserva: el volumen que cae forma un montículo (`debris`) que `ruin_field` redistribuye.
- **Sin restos flotantes:** una parte apoyada en otra solo existe mientras su apoyo está entero (`parts.supported`); los volúmenes apilados se asientan al suelo (`tests/kits`: `test_nothing_floats`).
- **Sockets:** puntos de enganche con tipo y dirección (`walkway`, `spire`, `smoke`, `crane_base`, `pipe`, `roof`, `entry`, `camera_entry`, `anchor`). `attach(padre, hijo, "walkway_n", child_socket="walkway_s")` coloca el hijo sobre el socket, orientado a su dirección, y devuelve sus sockets con prefijo (`walkway_n/top`). Un socket solo acepta los tipos de su lista `accepts`.
- **Comportamientos como datos:** `rotate` (grúa), `emit` (humo, polvo), `blink` (baliza), `sway`, `yield` (ceder en un evento, `event="collapse"`). `cycles` es un número entero de ciclos por bucle (regla 3); el motor (A14) o una capa plugin los ejecutan. Hoy ninguno se dibuja: ver peticiones.
- **Huella de silueta:** `footprint(res.meshes)` da máscaras derivadas de la propia malla (frontal, lateral, planta) y `mask_iou` las compara. Es lo que key-fit puede usar para elegir un kit que encaje con una silueta (G→B).

## Cómo llegan al motor sin tocarlo

`src/kits/adapter.py`:

- **Instanciador (A10):** un grupo con `"generator": "kit:cathedral"` se resuelve con `instancer_generate` y `instancer_preset`. **Hecho en A**: el motor enruta `kit:` y `type: kit` (`preset: "<kit>/<preset>"`); `engine_shim.install()` solo parchea en memoria lo que un motor antiguo aún no haga.
- **Landmarks:** `landmark_mesh(kit, preset, params, lod, seed, state)` devuelve un único `Mesh` con material `stone` o `metal`. **Pendiente en A**: tipo de landmark `kit` en `procgen_mesh`.
- **Catálogo:** `catalog_entries()` lista cada preset con etiquetas, altura, escala e interior (**pendiente en B**: indexarlos).

Mientras tanto, `src/kits/preview.py` dibuja una vista sombreada en CPU (hoja de estados) sin motor ni GPU.

## Límites conocidos

- Materiales del motor: no hay metal limpio; el hormigón intacto se emite como `concrete_broken`; el vidrio solo existe en detalles y no se pinta con transparencia (A).
- Los comportamientos y el estado `yield` no se ejecutan hasta A14.
- El interior de la catedral y del bloque es un casco abierto (sin mobiliario ni bóveda): basta para leerlo desde arriba o entrar con un rig de cámara que aún no existe.
- La ventana de deterioro es 0,4 de estado: dos partes con rangos muy cercanos caen casi a la vez. Es intencional (una ruina real cae por zonas).
