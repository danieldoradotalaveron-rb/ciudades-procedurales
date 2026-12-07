# Street graphs (`src.geo.streets`)

This package loads routable WGS84 street graphs and exposes two engine-independent
operations. It does not convert coordinates into scene space.

```python
from src.geo.streets import load_graph_bbox, route, select_streets

graph = load_graph_bbox((-3.75, 40.38, -3.65, 40.45), network_type="drive")
arterials = select_streets(graph, {"motorway", "trunk", "primary"}, 100)
path = route(graph, (40.419, -3.693), (40.415, -3.688))
```

`Polyline.coordinates` always contains `(latitude, longitude)` pairs. Loader bbox
arguments always use `(left, bottom, right, top)` in WGS84, matching OSMnx 2.1.
Edges are selected by OSM `highway`, optional exact `name`, and metres. Routing
snaps each endpoint to the nearest node and minimizes the edge `length` attribute.

## Sources

- `load_graph_bbox(...)` uses OSMnx 2.1 and is the only networked operation.
- `load_graph_pbf(...)` reads a local `.osm.pbf` through pyrosm. Current pyrosm's
  direct `get_graph` export is preferred; the older `get_network(nodes=True)` plus
  `to_graph` path remains supported.
- `load_graph_geojson(...)` reads local LineString and MultiLineString features.
  GeoJSON is bidirectional unless `oneway` is true; `oneway=-1` means reverse-only.

GraphML and OSMnx's Overpass responses default to `~/.cache/pac/streets`. Pass
`cache_dir=` or `use_cache=False` to control this. No cache is written in the repo.
Dependencies are imported lazily, so `Polyline`, `select_streets`, and `route` work
without importing OSMnx, pyrosm, GeoPandas or Shapely.

## OpenStreetMap licence and attribution

OpenStreetMap data is available under the Open Data Commons Open Database Licence
(ODbL). Products using these graphs must credit **OpenStreetMap contributors** and
make clear that the data is under the ODbL; database adaptations may carry
share-alike obligations. See the official copyright and attribution guidance:
https://www.openstreetmap.org/copyright

Local PBF or GeoJSON inputs can include additional upstream terms. The caller is
responsible for preserving their provenance and attribution. This module does not
strip edge properties, add attribution to rendered output, or grant data rights.

API references used by the implementation:

- https://osmnx.readthedocs.io/en/stable/user-reference.html
- https://pyrosm.readthedocs.io/en/latest/api/pyrosm.OSM.get_graph.html
