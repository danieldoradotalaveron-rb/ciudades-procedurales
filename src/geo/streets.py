"""Street graph ingestion, selection and routing in WGS84 coordinates.

Heavy geospatial dependencies are imported only by the loaders that need them.
The pure graph operations work with an OSMnx/NetworkX ``MultiDiGraph`` protocol,
which keeps unit tests and callers that already own a graph fully offline.
"""

from __future__ import annotations

import hashlib
import heapq
import importlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

DEFAULT_CACHE_DIR = Path("~/.cache/pac/streets").expanduser()
WGS84 = "EPSG:4326"


class StreetGraphError(RuntimeError):
    """Base error for street graph loading and traversal."""


class OptionalDependencyError(StreetGraphError):
    """Raised when a loader's optional dependency is not installed."""


class RouteNotFoundError(StreetGraphError):
    """Raised when no directed route connects the requested points."""


@dataclass(frozen=True)
class Polyline:
    """A WGS84 polyline whose coordinate pairs are always ``(latitude, longitude)``."""

    coordinates: tuple[tuple[float, float], ...]
    length_m: float
    highway: tuple[str, ...] = ()
    name: str | None = None
    edge_ids: tuple[tuple[Any, Any, Any], ...] = ()

    def __post_init__(self) -> None:
        if not self.coordinates:
            raise ValueError("a polyline must contain at least one coordinate")
        if not math.isfinite(self.length_m) or self.length_m < 0:
            raise ValueError("length_m must be finite and non-negative")
        for coordinate in self.coordinates:
            _validate_latlon(coordinate, "polyline coordinate")

    @property
    def points(self) -> tuple[tuple[float, float], ...]:
        """Readable alias for callers that refer to polyline points."""

        return self.coordinates


def load_graph_bbox(
    bbox: Sequence[float],
    *,
    network_type: str = "drive",
    cache_dir: str | Path | None = None,
    use_cache: bool = True,
    simplify: bool = True,
    retain_all: bool = False,
) -> Any:
    """Load an OSMnx graph for a WGS84 ``(left, bottom, right, top)`` bbox.

    This is the only loader that performs a network request. OSMnx's own Overpass
    response cache and the resulting GraphML both live below *cache_dir*.
    """

    bounds = _validate_bbox(bbox)
    ox = _optional_import("osmnx", "OSMnx is required to download a bbox graph")
    root = _cache_root(cache_dir)
    key = _cache_key("bbox", bounds, network_type, simplify, retain_all)
    cached = root / f"bbox-{key}.graphml"
    if use_cache and cached.is_file():
        return _load_graphml(ox, cached)
    _configure_osmnx_cache(ox, root / "overpass", enabled=use_cache)
    function = _resolve_attr(ox, "graph.graph_from_bbox", "graph_from_bbox")
    graph = function(
        bounds,
        network_type=network_type,
        simplify=simplify,
        retain_all=retain_all,
    )
    _ensure_wgs84(graph)
    if use_cache:
        _save_graphml(ox, graph, cached)
    return graph


def load_graph_pbf(
    path: str | Path,
    *,
    bbox: Sequence[float] | None = None,
    network_type: str = "drive",
    cache_dir: str | Path | None = None,
    use_cache: bool = True,
    simplify: bool = True,
) -> Any:
    """Load a local ``.osm.pbf`` with pyrosm and export an OSMnx-compatible graph."""

    source = _local_file(path, suffixes=(".osm.pbf", ".pbf"))
    bounds = _validate_bbox(bbox) if bbox is not None else None
    root = _cache_root(cache_dir)
    key = _source_cache_key("pbf", source, bounds, network_type, simplify)
    cached = root / f"pbf-{key}.graphml"
    ox = _try_import("osmnx")
    if use_cache and cached.is_file() and ox is not None:
        return _load_graphml(ox, cached)

    pyrosm = _optional_import("pyrosm", "pyrosm is required to read .osm.pbf files")
    kwargs = {"bounding_box": list(bounds)} if bounds is not None else {}
    reader = pyrosm.OSM(str(source), **kwargs)
    pyrosm_network_type = _pyrosm_network_type(network_type)
    get_graph = getattr(reader, "get_graph", None)
    if callable(get_graph):
        graph = get_graph(
            network_type=pyrosm_network_type,
            graph_type="networkx",
            osmnx_compatible=True,
            simplify=simplify,
        )
    else:
        nodes, edges = reader.get_network(
            network_type=pyrosm_network_type,
            nodes=True,
        )
        graph = reader.to_graph(
            nodes,
            edges,
            graph_type="networkx",
            osmnx_compatible=True,
            simplify=simplify,
        )
    if graph is None:
        raise StreetGraphError(f"PBF contains no {network_type!r} network: {source}")
    _ensure_wgs84(graph)
    if use_cache and ox is not None:
        root.mkdir(parents=True, exist_ok=True)
        _save_graphml(ox, graph, cached)
    return graph


def load_graph_geojson(
    path: str | Path,
    *,
    cache_dir: str | Path | None = None,
    use_cache: bool = True,
) -> Any:
    """Build an OSMnx-compatible graph from local LineString/MultiLineString GeoJSON.

    GeoJSON coordinates are read as longitude/latitude. Each feature is traversable
    in both directions unless its ``oneway`` property is truthy.
    """

    source = _local_file(path, suffixes=(".geojson", ".json"))
    root = _cache_root(cache_dir)
    key = _source_cache_key("geojson", source)
    cached = root / f"geojson-{key}.graphml"
    ox = _try_import("osmnx")
    if use_cache and cached.is_file() and ox is not None:
        return _load_graphml(ox, cached)

    nx = _optional_import("networkx", "NetworkX is required to build a GeoJSON graph")
    try:
        document = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StreetGraphError(f"cannot read GeoJSON {source}: {exc}") from exc
    features = _geojson_features(document)
    graph = nx.MultiDiGraph(crs=WGS84, source=str(source))
    node_ids: dict[tuple[float, float], int] = {}

    for feature_index, feature in enumerate(features):
        properties = dict(feature.get("properties") or {})
        geometry = feature.get("geometry") or {}
        sequences = _geojson_sequences(geometry, feature_index)
        for part_index, lonlat in enumerate(sequences):
            if len(lonlat) < 2:
                continue
            try:
                coordinates = tuple((float(point[0]), float(point[1])) for point in lonlat)
            except (TypeError, ValueError, IndexError) as exc:
                raise StreetGraphError(
                    f"feature {feature_index} part {part_index} has invalid coordinates"
                ) from exc
            for lon, lat in coordinates:
                _validate_latlon((lat, lon), "GeoJSON coordinate")
            u = _node_for_coordinate(graph, node_ids, coordinates[0])
            v = _node_for_coordinate(graph, node_ids, coordinates[-1])
            length = _lonlat_length(coordinates)
            edge = {
                **properties,
                "length": length,
                "geometry": _make_linestring(coordinates),
                "source_feature": feature_index,
                "source_part": part_index,
            }
            direction = _oneway_direction(properties.get("oneway"))
            if direction != "reverse":
                graph.add_edge(u, v, **edge)
            if direction != "forward":
                reverse = dict(edge)
                reverse["geometry"] = _make_linestring(tuple(reversed(coordinates)))
                graph.add_edge(v, u, **reverse)
    if graph.number_of_edges() == 0:
        raise StreetGraphError(f"GeoJSON contains no usable lines: {source}")
    if use_cache and ox is not None:
        root.mkdir(parents=True, exist_ok=True)
        _save_graphml(ox, graph, cached)
    return graph


def select_streets(
    graph: Any,
    highway_classes: Iterable[str],
    min_length_m: float,
    name: str | None = None,
) -> list[Polyline]:
    """Select edge polylines by OSM highway class, length and optional exact name."""

    classes = ({highway_classes} if isinstance(highway_classes, str)
               else {str(item) for item in highway_classes})
    if not classes:
        return []
    if not math.isfinite(min_length_m) or min_length_m < 0:
        raise ValueError("min_length_m must be finite and non-negative")
    selected: list[Polyline] = []
    seen: set[tuple[Any, ...]] = set()
    for u, v, key, data in _iter_edges(graph):
        highway = _string_values(data.get("highway"))
        if classes.isdisjoint(highway):
            continue
        names = _string_values(data.get("name"))
        if name is not None and name not in names:
            continue
        sequences = _edge_lonlat_sequences(graph, u, v, data)
        for lonlat in sequences:
            length = _edge_or_geometry_length(data, lonlat, len(sequences))
            if length < min_length_m:
                continue
            latlon = tuple((lat, lon) for lon, lat in lonlat)
            identity = _undirected_polyline_key(latlon, highway, names)
            if identity in seen:
                continue
            seen.add(identity)
            selected.append(Polyline(
                coordinates=latlon,
                length_m=length,
                highway=tuple(sorted(highway)),
                name=next(iter(sorted(names)), None),
                edge_ids=((u, v, key),),
            ))
    selected.sort(key=lambda item: (-item.length_m, item.name or "", item.coordinates))
    return selected


def route(graph: Any, a_latlon: Sequence[float], b_latlon: Sequence[float]) -> Polyline:
    """Return the shortest-length route between the nearest graph nodes.

    The implementation is dependency-free Dijkstra over the NetworkX adjacency
    protocol, avoiding OSMnx's optional nearest-neighbour index dependencies.
    """

    start_point = _validate_latlon(a_latlon, "a_latlon")
    end_point = _validate_latlon(b_latlon, "b_latlon")
    start = _nearest_node(graph, start_point)
    end = _nearest_node(graph, end_point)
    nodes = _shortest_path_nodes(graph, start, end)
    if len(nodes) == 1:
        data = _node_data(graph, nodes[0])
        return Polyline(coordinates=((float(data["y"]), float(data["x"])),), length_m=0.0)

    joined: list[tuple[float, float]] = []
    total_length = 0.0
    highways: set[str] = set()
    names: set[str] = set()
    edge_ids: list[tuple[Any, Any, Any]] = []
    for u, v in zip(nodes, nodes[1:]):
        key, data = _shortest_parallel_edge(graph, u, v)
        sequences = _edge_lonlat_sequences(graph, u, v, data)
        lonlat = _stitch_sequences(sequences)
        lonlat = _orient_edge(graph, u, v, lonlat)
        if joined and _same_lonlat(joined[-1], lonlat[0]):
            joined.extend(lonlat[1:])
        else:
            joined.extend(lonlat)
        total_length += _edge_or_geometry_length(data, lonlat, 1)
        highways.update(_string_values(data.get("highway")))
        names.update(_string_values(data.get("name")))
        edge_ids.append((u, v, key))
    if not joined:
        raise RouteNotFoundError("route has no usable geometry")
    return Polyline(
        coordinates=tuple((lat, lon) for lon, lat in joined),
        length_m=total_length,
        highway=tuple(sorted(highways)),
        name=next(iter(names)) if len(names) == 1 else None,
        edge_ids=tuple(edge_ids),
    )


def _optional_import(module: str, message: str) -> Any:
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise OptionalDependencyError(f"{message}; install the C3 requirements") from exc


def _try_import(module: str) -> Any | None:
    try:
        return importlib.import_module(module)
    except ImportError:
        return None


def _validate_bbox(bbox: Sequence[float]) -> tuple[float, float, float, float]:
    try:
        valid_length = not isinstance(bbox, (str, bytes)) and len(bbox) == 4
    except TypeError:
        valid_length = False
    if not valid_length:
        raise ValueError("bbox must be (left, bottom, right, top)")
    try:
        left, bottom, right, top = (float(value) for value in bbox)
    except (TypeError, ValueError) as exc:
        raise ValueError("bbox values must be numeric") from exc
    if not all(math.isfinite(value) for value in (left, bottom, right, top)):
        raise ValueError("bbox values must be finite")
    if not (-180 <= left < right <= 180 and -90 <= bottom < top <= 90):
        raise ValueError("bbox must satisfy -180 <= left < right <= 180 and -90 <= bottom < top <= 90")
    return left, bottom, right, top


def _validate_latlon(value: Sequence[float], label: str) -> tuple[float, float]:
    try:
        valid_length = not isinstance(value, (str, bytes)) and len(value) == 2
    except TypeError:
        valid_length = False
    if not valid_length:
        raise ValueError(f"{label} must be (latitude, longitude)")
    try:
        lat, lon = float(value[0]), float(value[1])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} values must be numeric") from exc
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"{label} is outside WGS84 bounds")
    return lat, lon


def _cache_root(cache_dir: str | Path | None) -> Path:
    return Path(cache_dir).expanduser() if cache_dir is not None else DEFAULT_CACHE_DIR


def _cache_key(*parts: Any) -> str:
    encoded = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()[:20]


def _source_cache_key(kind: str, source: Path, *parts: Any) -> str:
    stat = source.stat()
    return _cache_key(kind, str(source.resolve()), stat.st_size, stat.st_mtime_ns, *parts)


def _local_file(path: str | Path, suffixes: tuple[str, ...]) -> Path:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    lowered = source.name.lower()
    if not any(lowered.endswith(suffix) for suffix in suffixes):
        raise ValueError(f"unsupported file extension for {source.name}")
    return source


def _resolve_attr(root: Any, *paths: str) -> Any:
    for path in paths:
        value = root
        try:
            for component in path.split("."):
                value = getattr(value, component)
            return value
        except AttributeError:
            pass
    raise OptionalDependencyError(f"installed dependency lacks required API: {paths[0]}")


def _configure_osmnx_cache(ox: Any, path: Path, *, enabled: bool) -> None:
    settings = getattr(ox, "settings", None)
    if settings is not None:
        settings.use_cache = enabled
        if enabled:
            path.mkdir(parents=True, exist_ok=True)
            settings.cache_folder = path


def _load_graphml(ox: Any, path: Path) -> Any:
    return _resolve_attr(ox, "io.load_graphml", "load_graphml")(filepath=path)


def _save_graphml(ox: Any, graph: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _resolve_attr(ox, "io.save_graphml", "save_graphml")(graph, filepath=path)


def _ensure_wgs84(graph: Any) -> None:
    attrs = getattr(graph, "graph", None)
    if isinstance(attrs, dict):
        crs = attrs.get("crs")
        if crs is None:
            attrs["crs"] = WGS84
        elif "4326" not in str(crs).upper() and "WGS 84" not in str(crs).upper():
            raise StreetGraphError(f"street graph must use WGS84/EPSG:4326, got {crs!r}")


def _pyrosm_network_type(network_type: str) -> str:
    aliases = {
        "walk": "walking", "walking": "walking", "bike": "cycling",
        "cycling": "cycling", "drive": "driving", "driving": "driving",
        "drive_service": "driving+service", "driving+service": "driving+service",
        "all": "all", "all_public": "all_public",
    }
    try:
        return aliases[network_type]
    except KeyError as exc:
        raise ValueError(f"unsupported network_type {network_type!r}") from exc


def _geojson_features(document: Any) -> list[Mapping[str, Any]]:
    if not isinstance(document, dict):
        raise StreetGraphError("GeoJSON root must be an object")
    kind = document.get("type")
    if kind == "FeatureCollection":
        features = document.get("features")
        if not isinstance(features, list):
            raise StreetGraphError("GeoJSON FeatureCollection.features must be an array")
        return features
    if kind == "Feature":
        return [document]
    if kind in {"LineString", "MultiLineString"}:
        return [{"type": "Feature", "properties": {}, "geometry": document}]
    raise StreetGraphError("GeoJSON must contain LineString or MultiLineString features")


def _geojson_sequences(geometry: Mapping[str, Any], index: int) -> list[list[Sequence[float]]]:
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if kind == "LineString" and isinstance(coordinates, list):
        return [coordinates]
    if kind == "MultiLineString" and isinstance(coordinates, list):
        return coordinates
    raise StreetGraphError(f"feature {index} is not a LineString or MultiLineString")


def _node_for_coordinate(graph: Any, node_ids: dict[tuple[float, float], int],
                         coordinate: tuple[float, float]) -> int:
    if coordinate not in node_ids:
        identifier = len(node_ids)
        node_ids[coordinate] = identifier
        graph.add_node(identifier, x=coordinate[0], y=coordinate[1])
    return node_ids[coordinate]


def _make_linestring(coordinates: Sequence[tuple[float, float]]) -> Any:
    shapely_geometry = _try_import("shapely.geometry")
    if shapely_geometry is not None:
        return shapely_geometry.LineString(coordinates)
    return tuple(coordinates)


def _oneway_direction(value: Any) -> str:
    if isinstance(value, bool):
        return "forward" if value else "both"
    normalized = str(value).strip().lower()
    if normalized == "-1":
        return "reverse"
    if normalized in {"yes", "true", "1"}:
        return "forward"
    return "both"


def _iter_edges(graph: Any) -> Iterator[tuple[Any, Any, Any, Mapping[str, Any]]]:
    edges = getattr(graph, "edges", None)
    if not callable(edges):
        raise TypeError("graph must expose edges(...)")
    try:
        yield from edges(keys=True, data=True)
    except TypeError:
        for u, v, data in edges(data=True):
            yield u, v, 0, data


def _node_data(graph: Any, node: Any) -> Mapping[str, Any]:
    nodes = getattr(graph, "nodes", None)
    try:
        data = nodes[node]
    except (KeyError, TypeError, AttributeError) as exc:
        raise StreetGraphError(f"node {node!r} has no coordinate attributes") from exc
    if "x" not in data or "y" not in data:
        raise StreetGraphError(f"node {node!r} must contain x=longitude and y=latitude")
    return data


def _edge_lonlat_sequences(graph: Any, u: Any, v: Any,
                           data: Mapping[str, Any]) -> list[tuple[tuple[float, float], ...]]:
    geometry = data.get("geometry")
    if geometry is None:
        first, second = _node_data(graph, u), _node_data(graph, v)
        return [((float(first["x"]), float(first["y"])),
                 (float(second["x"]), float(second["y"])))]
    if hasattr(geometry, "geoms"):
        return [tuple((float(x), float(y)) for x, y, *_ in part.coords)
                for part in geometry.geoms]
    if hasattr(geometry, "coords"):
        return [tuple((float(x), float(y)) for x, y, *_ in geometry.coords)]
    if isinstance(geometry, dict):
        return [tuple((float(x), float(y)) for x, y, *_ in sequence)
                for sequence in _geojson_sequences(geometry, -1)]
    if isinstance(geometry, (list, tuple)):
        return [tuple((float(point[0]), float(point[1])) for point in geometry)]
    raise StreetGraphError(f"unsupported edge geometry {type(geometry).__name__}")


def _string_values(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {value}
    if isinstance(value, (list, tuple, set)):
        return {str(item) for item in value if item is not None}
    return {str(value)}


def _edge_or_geometry_length(data: Mapping[str, Any],
                             lonlat: Sequence[tuple[float, float]], parts: int) -> float:
    value = data.get("length")
    if parts == 1:
        try:
            length = float(value)
            if math.isfinite(length) and length >= 0:
                return length
        except (TypeError, ValueError):
            pass
    return _lonlat_length(lonlat)


def _lonlat_length(coordinates: Sequence[tuple[float, float]]) -> float:
    return sum(_haversine((a[1], a[0]), (b[1], b[0]))
               for a, b in zip(coordinates, coordinates[1:]))


def _haversine(a_latlon: tuple[float, float], b_latlon: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a_latlon)
    lat2, lon2 = map(math.radians, b_latlon)
    delta_lat, delta_lon = lat2 - lat1, lon2 - lon1
    term = (math.sin(delta_lat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2)
    return 2 * 6_371_008.8 * math.asin(min(1.0, math.sqrt(term)))


def _undirected_polyline_key(coordinates: tuple[tuple[float, float], ...],
                             highway: set[str], names: set[str]) -> tuple[Any, ...]:
    rounded = tuple((round(lat, 8), round(lon, 8)) for lat, lon in coordinates)
    directionless = min(rounded, tuple(reversed(rounded)))
    return directionless, tuple(sorted(highway)), tuple(sorted(names))


def _nearest_node(graph: Any, point: tuple[float, float]) -> Any:
    nodes = getattr(graph, "nodes", None)
    if not callable(nodes):
        raise TypeError("graph must expose nodes(data=True)")
    best_node = None
    best_distance = math.inf
    for node, data in nodes(data=True):
        if "x" not in data or "y" not in data:
            continue
        distance = _haversine(point, (float(data["y"]), float(data["x"])))
        if distance < best_distance:
            best_node, best_distance = node, distance
    if best_node is None:
        raise StreetGraphError("graph has no nodes with x/y WGS84 coordinates")
    return best_node


def _shortest_path_nodes(graph: Any, start: Any, end: Any) -> list[Any]:
    distances: dict[Any, float] = {start: 0.0}
    previous: dict[Any, Any] = {}
    serial = 0
    queue: list[tuple[float, int, Any]] = [(0.0, serial, start)]
    while queue:
        distance, _, node = heapq.heappop(queue)
        if distance != distances.get(node):
            continue
        if node == end:
            break
        for neighbour, edges in _adjacent(graph, node):
            weight = min(_usable_edge_length(graph, node, neighbour, data)
                         for _, data in edges)
            candidate = distance + weight
            if candidate < distances.get(neighbour, math.inf):
                distances[neighbour] = candidate
                previous[neighbour] = node
                serial += 1
                heapq.heappush(queue, (candidate, serial, neighbour))
    if end not in distances:
        raise RouteNotFoundError(f"no directed route between nearest nodes {start!r} and {end!r}")
    path = [end]
    while path[-1] != start:
        path.append(previous[path[-1]])
    path.reverse()
    return path


def _adjacent(graph: Any, node: Any) -> Iterator[tuple[Any, list[tuple[Any, Mapping[str, Any]]]]]:
    try:
        adjacency = graph.adj[node]
    except (KeyError, TypeError, AttributeError) as exc:
        raise TypeError("graph must expose NetworkX-style adjacency") from exc
    for neighbour, value in adjacency.items():
        if _looks_like_edge_data(value):
            yield neighbour, [(0, value)]
        else:
            yield neighbour, list(value.items())


def _looks_like_edge_data(value: Any) -> bool:
    return isinstance(value, Mapping) and any(
        key in value for key in ("length", "geometry", "highway", "name")
    )


def _usable_edge_length(graph: Any, u: Any, v: Any, data: Mapping[str, Any]) -> float:
    sequences = _edge_lonlat_sequences(graph, u, v, data)
    return _edge_or_geometry_length(data, _stitch_sequences(sequences), 1)


def _shortest_parallel_edge(graph: Any, u: Any, v: Any) -> tuple[Any, Mapping[str, Any]]:
    for neighbour, edges in _adjacent(graph, u):
        if neighbour == v:
            return min(edges, key=lambda item: _usable_edge_length(graph, u, v, item[1]))
    raise RouteNotFoundError(f"route edge {u!r}->{v!r} disappeared")


def _stitch_sequences(sequences: Sequence[Sequence[tuple[float, float]]]) -> tuple[tuple[float, float], ...]:
    if not sequences:
        return ()
    joined = list(sequences[0])
    remaining = [list(sequence) for sequence in sequences[1:]]
    while remaining:
        found = None
        for index, sequence in enumerate(remaining):
            if _same_lonlat(joined[-1], sequence[0]):
                found = index, sequence[1:]
                break
            if _same_lonlat(joined[-1], sequence[-1]):
                found = index, list(reversed(sequence[:-1]))
                break
        if found is None:
            joined.extend(remaining.pop(0))
        else:
            index, extension = found
            joined.extend(extension)
            remaining.pop(index)
    return tuple(joined)


def _orient_edge(graph: Any, u: Any, v: Any,
                 coordinates: tuple[tuple[float, float], ...]) -> tuple[tuple[float, float], ...]:
    if not coordinates:
        raise StreetGraphError(f"edge {u!r}->{v!r} has empty geometry")
    start = _node_data(graph, u)
    start_latlon = (float(start["y"]), float(start["x"]))
    first = (coordinates[0][1], coordinates[0][0])
    last = (coordinates[-1][1], coordinates[-1][0])
    return tuple(reversed(coordinates)) if _haversine(start_latlon, last) < _haversine(start_latlon, first) else coordinates


def _same_lonlat(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return math.isclose(a[0], b[0], abs_tol=1e-10) and math.isclose(a[1], b[1], abs_tol=1e-10)
