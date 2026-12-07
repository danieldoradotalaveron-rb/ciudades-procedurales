# Detail generators

Contract: see `src/details/__init__.py`. Output is a `list[Mesh]`, one Mesh per material name (`base.group_by_material`),
metres, Z up, centred on x = y = 0, lowest point z = 0. `build(name, preset, seed, lod)` resolves preset ranges by seed.

## Material names (generic strings; the instancer maps each to an engine material id)

| name | meaning | emitted by |
| --- | --- | --- |
| `concrete_broken` | broken concrete / cornice / cast block | rubble_heap, facade_fragment, wrecked_vehicle (slab), street_furniture_down (base block), barricade |
| `stone` | masonry, facade wall, stone bollards, cut blocks | rubble_heap, facade_fragment, street_furniture_down, barricade |
| `metal_burnt` | any metal: car/bus bodies, rebar, posts, wire (always scorched; there is no clean metal) | all five |
| `glass` | window panes, lamp lens (thin boxes) | facade_fragment, wrecked_vehicle, street_furniture_down |
| `wood` | beams, pallets, furniture, bench slats | rubble_heap, street_furniture_down, barricade |
| `cloth` | sandbags, mattresses | barricade |
| `ash` | dust fines, soot patch, tyres (dark rubber) | rubble_heap, wrecked_vehicle, barricade |

## Generators (first batch)

| generator | presets | notes for the instancer |
| --- | --- | --- |
| `rubble_heap` | small_concrete_heap, collapsed_masonry_mound, scattered_street_debris | far LOD drops rebar and keeps ~35% of the chunks |
| `facade_fragment` | single_slab, scattered_pieces, long_collapsed_run | far LOD is one solid box per slab; `run` is long (~43 m) along x |
| `wrecked_vehicle` | car/bus/van x overturned/burnt_out/crushed (6 presets) | far LOD drops wheels and glass; burnt_out adds a thin `ash` patch larger than the vehicle |
| `street_furniture_down` | bench_toppled, lamp_post_bent, sign_post_fallen, bollards_row, stone_bollards_broken | lying poles are thin (0.1-0.2 m): LOD far uses 5-sided rods |
| `barricade` | pallets_and_furniture, car_line, sandbag_wall_with_wire, junk_heap | wire (thin rods) only in near; line along x, cars lie across it |

All are single-piece details: the instancer should place one mesh set per instance and yaw it freely (they are
rotation-symmetric in meaning). Variation comes from the seed, so use different seeds per placement.


## Personal objects, cables, trees, banners and stains (C1b)

| Generator | Output | Materials | Presets |
| --- | --- | --- | --- |
| `personal_objects` | list of `Mesh`, or list of `Instance` with `output: "instances"` (`variant = kind_index*16 + 8*toppled + shape`, kinds in the order suitcase, mattress, cart, pram, bundle) | `cloth`, `metal_burnt` | `suitcase_queue`, `mattress_camp`, `scattered_carts`, `luggage_instances` |
| `fallen_cables` | list of `Mesh` (thin tubes, poles) | `metal_burnt`, `wood` | `downed_power_line`, `tram_catenary`, `ground_tangle`, `pole_down_street` |
| `dead_tree` | list of `Mesh` | `wood`, `ash` | `charred_trunk`, `bare_broken_tree`, `fallen_tree`, `burnt_stump` |
| `torn_banner` | list of `Mesh` (cloth is double-sided) | `cloth`, `metal_burnt`, `concrete_broken` | `street_banner`, `poster_wall`, `tattered_flag`, `shredded_gantry` |
| `stain_puddle` | list of `Mesh`, flat (surface 0.5-3 cm, rim up to 4 cm) | `water`, `oil`, `ash`, `concrete_broken` | `rain_puddle`, `soot_patch`, `oil_sheen`, `ash_drift` |

Shared private helpers live in `_geom_b.py` (tubes, ribbons, flat blobs, transforms). All sizes are real metres, origin at the
centre of the footprint, lowest point at z = 0. `far` LOD reduces rows, sides and branches (3x to 20x fewer triangles).
