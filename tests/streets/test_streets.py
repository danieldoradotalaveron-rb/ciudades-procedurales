from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from src.geo.streets import (
    Polyline,
    RouteNotFoundError,
    StreetGraphError,
    load_graph_bbox,
    load_graph_geojson,
    load_graph_pbf,
    route,
    select_streets,
)


class _Nodes:
    def __init__(self, graph: "FakeMultiDiGraph"):
        self.graph = graph

    def __call__(self, data: bool = False):
        return list(self.graph._nodes.items()) if data else list(self.graph._nodes)

    def __getitem__(self, node):
        return self.graph._nodes[node]


class FakeMultiDiGraph:
    def __init__(self, **attributes):
        self.graph = dict(attributes)
        self._nodes = {}
        self._edges = []
        self.adj = {}
        self.nodes = _Nodes(self)

    def add_node(self, node, **data):
        self._nodes[node] = data
        self.adj.setdefault(node, {})

    def add_edge(self, u, v, **data):
        key = len(self.adj.setdefault(u, {}).setdefault(v, {}))
        self.adj[u][v][key] = data
        self.adj.setdefault(v, {})
        self._edges.append((u, v, key, data))
        return key

    def edges(self, keys=False, data=False):
        if keys and data:
            return list(self._edges)
        if data:
            return [(u, v, values) for u, v, _, values in self._edges]
        return [(u, v) for u, v, _, _ in self._edges]

    def number_of_edges(self):
        return len(self._edges)


class Line:
    def __init__(self, coordinates):
        self.coords = coordinates


def synthetic_graph() -> FakeMultiDiGraph:
    graph = FakeMultiDiGraph(crs="EPSG:4326")
    graph.add_node(0, x=-3.000, y=40.000)
    graph.add_node(1, x=-2.999, y=40.000)
    graph.add_node(2, x=-2.998, y=40.000)
    # Geometry is deliberately backwards to exercise route orientation.
    graph.add_edge(0, 1, length=100.0, highway="primary", name="Gran Via",
                   geometry=Line([(-2.999, 40.000), (-3.000, 40.000)]))
    graph.add_edge(1, 2, length=100.0, highway=["primary", "secondary"],
                   name="Gran Via", geometry=Line([(-2.999, 40.000), (-2.998, 40.000)]))
    graph.add_edge(0, 2, length=500.0, highway="motorway", name="Long way")
    return graph


class SelectionTests(unittest.TestCase):
    def test_selects_filters_and_returns_latlon(self):
        graph = synthetic_graph()
        # Reciprocal edge must be de-duplicated in the selected street geometry.
        graph.add_edge(1, 0, length=100.0, highway="primary", name="Gran Via",
                       geometry=Line([(-3.000, 40.000), (-2.999, 40.000)]))
        selected = select_streets(graph, {"primary"}, 90, name="Gran Via")
        self.assertEqual(len(selected), 2)
        self.assertTrue(all(isinstance(item, Polyline) for item in selected))
        self.assertEqual(selected[0].coordinates[0][0], 40.0)
        self.assertEqual(selected[0].name, "Gran Via")

    def test_selection_validates_length(self):
        with self.assertRaises(ValueError):
            select_streets(synthetic_graph(), {"primary"}, -1)


class RouteTests(unittest.TestCase):
    def test_shortest_route_uses_edge_length_and_orients_geometry(self):
        result = route(synthetic_graph(), (40.0, -3.0), (40.0, -2.998))
        self.assertEqual(result.length_m, 200.0)
        self.assertEqual(result.coordinates,
                         ((40.0, -3.0), (40.0, -2.999), (40.0, -2.998)))
        self.assertEqual(result.highway, ("primary", "secondary"))
        self.assertEqual(result.name, "Gran Via")

    def test_no_directed_route_is_explicit(self):
        with self.assertRaises(RouteNotFoundError):
            route(synthetic_graph(), (40.0, -2.998), (40.0, -3.0))

    def test_same_nearest_node_returns_point(self):
        result = route(synthetic_graph(), (40.0, -3.0), (40.000001, -3.0))
        self.assertEqual(result.coordinates, ((40.0, -3.0),))
        self.assertEqual(result.length_m, 0)


class LoaderTests(unittest.TestCase):
    def test_bbox_uses_osmnx_21_order_and_external_cache(self):
        calls = []
        downloaded = FakeMultiDiGraph(crs="EPSG:4326")
        loaded = FakeMultiDiGraph(crs="EPSG:4326", cached=True)
        settings = types.SimpleNamespace(use_cache=False, cache_folder=None)

        def graph_from_bbox(bbox, **kwargs):
            calls.append((bbox, kwargs))
            return downloaded

        def save_graphml(graph, filepath):
            Path(filepath).write_text("cached", encoding="utf-8")

        def load_graphml(filepath):
            return loaded

        osmnx = types.ModuleType("osmnx")
        osmnx.settings = settings
        osmnx.graph = types.SimpleNamespace(graph_from_bbox=graph_from_bbox)
        osmnx.io = types.SimpleNamespace(save_graphml=save_graphml, load_graphml=load_graphml)
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"osmnx": osmnx}):
            bounds = (-3.8, 40.3, -3.6, 40.5)
            first = load_graph_bbox(bounds, cache_dir=directory)
            second = load_graph_bbox(bounds, cache_dir=directory)
            self.assertTrue(str(settings.cache_folder).startswith(directory))
        self.assertIs(first, downloaded)
        self.assertIs(second, loaded)
        self.assertEqual(calls, [(bounds, {
            "network_type": "drive", "simplify": True, "retain_all": False,
        })])

    def test_pbf_uses_current_pyrosm_osmnx_compatible_export(self):
        calls = {}
        expected = FakeMultiDiGraph(crs="EPSG:4326")

        class OSM:
            def __init__(self, path, **kwargs):
                calls["init"] = (path, kwargs)

            def get_graph(self, **kwargs):
                calls["get_graph"] = kwargs
                return expected

        pyrosm = types.ModuleType("pyrosm")
        pyrosm.OSM = OSM
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "madrid.osm.pbf")
            source.write_bytes(b"offline fixture")
            with patch.dict(sys.modules, {"pyrosm": pyrosm, "osmnx": None}):
                result = load_graph_pbf(
                    source, bbox=(-3.8, 40.3, -3.6, 40.5),
                    network_type="drive", use_cache=False,
                )
        self.assertIs(result, expected)
        self.assertEqual(calls["init"][1]["bounding_box"], [-3.8, 40.3, -3.6, 40.5])
        self.assertEqual(calls["get_graph"], {
            "network_type": "driving", "graph_type": "networkx",
            "osmnx_compatible": True, "simplify": True,
        })

    def test_pbf_falls_back_to_get_network_then_to_graph(self):
        calls = []
        expected = FakeMultiDiGraph(crs="EPSG:4326")

        class OSM:
            def __init__(self, path, **kwargs):
                pass

            def get_network(self, **kwargs):
                calls.append(("get_network", kwargs))
                return "nodes", "edges"

            def to_graph(self, nodes, edges, **kwargs):
                calls.append(("to_graph", nodes, edges, kwargs))
                return expected

        pyrosm = types.ModuleType("pyrosm")
        pyrosm.OSM = OSM
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "old.pbf")
            source.write_bytes(b"fixture")
            with patch.dict(sys.modules, {"pyrosm": pyrosm, "osmnx": None}):
                result = load_graph_pbf(source, network_type="walk", use_cache=False)
        self.assertIs(result, expected)
        self.assertEqual(calls[0], ("get_network", {"network_type": "walking", "nodes": True}))
        self.assertEqual(calls[1][3]["osmnx_compatible"], True)

    def test_geojson_lines_and_multilines_are_offline(self):
        networkx = types.ModuleType("networkx")
        networkx.MultiDiGraph = FakeMultiDiGraph
        document = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {"highway": "primary", "name": "A"},
                 "geometry": {"type": "LineString",
                              "coordinates": [[-3.0, 40.0], [-2.999, 40.0]]}},
                {"type": "Feature", "properties": {"highway": "secondary", "oneway": -1},
                 "geometry": {"type": "MultiLineString", "coordinates": [
                     [[-2.999, 40.0], [-2.998, 40.0]],
                     [[-2.998, 40.0], [-2.997, 40.0]],
                 ]}},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "streets.geojson")
            source.write_text(json.dumps(document), encoding="utf-8")
            with patch.dict(sys.modules, {"networkx": networkx, "osmnx": None,
                                          "shapely.geometry": None}):
                graph = load_graph_geojson(source, use_cache=False)
        # Bidirectional first feature (2 edges), reverse-only two-part feature (2 edges).
        self.assertEqual(graph.number_of_edges(), 4)
        selected = select_streets(graph, {"secondary"}, 1)
        self.assertEqual(len(selected), 2)
        self.assertTrue(all(item.coordinates[0][0] == 40.0 for item in selected))

    def test_rejects_non_line_geojson(self):
        networkx = types.ModuleType("networkx")
        networkx.MultiDiGraph = FakeMultiDiGraph
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory, "points.json")
            source.write_text(json.dumps({"type": "Point", "coordinates": [0, 0]}),
                              encoding="utf-8")
            with patch.dict(sys.modules, {"networkx": networkx, "osmnx": None}):
                with self.assertRaises(StreetGraphError):
                    load_graph_geojson(source, use_cache=False)


if __name__ == "__main__":
    unittest.main()
