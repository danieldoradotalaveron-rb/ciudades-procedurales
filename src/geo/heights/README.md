# Building heights

`estimate_heights(footprints_geojson)` returns, in input order, dictionaries with
`osm_id`, `height_m`, `floors`, `source`, and `confidence`. The input is a GeoJSON
FeatureCollection (or its local path); every feature needs `properties.osm_id` or
`id`. Existing OSM `height`/`building:levels` values work offline.

Optional `catastro_client=` and `overture_client=` adapters enrich the footprints.
Pass `profile=` (a regional profile such as `cfg["region"]`) and `seed=` (the scene seed) so imputed
heights follow the region's storey height, floor range and typical height per use, with a deterministic
per-building variation seeded from seed + way id; without a profile the measured range of the collection
bounds the imputation. Neighbour search uses a k-d tree (30k footprints in a few seconds).

Both request GeoJSON over an injectable `JsonTransport`, so production can supply
its endpoint while tests use a fake transport. Matching prefers `osm_id` and falls
back to nearby footprint centroids. Missing values are filled by a deterministic
NumPy gradient-boosted stump model using area, perimeter, OSM use, neighbouring
known heights, and distance to the collection/city centre.

```python
from src.geo.heights import CatastroInspireClient, estimate_heights

client = CatastroInspireClient("https://example.invalid/inspire/wfs")
rows = estimate_heights(footprints, catastro_client=client)
```

Catastro INSPIRE building data is published by Spain's Dirección General del
Catastro under its reuse conditions; attribution and the access date must travel
with a production scene. Overture Maps building data is licensed under CDLA
Permissive 2.0, with some source records carrying their own attribution. This
package bundles no source data and performs no request unless a client is passed.
