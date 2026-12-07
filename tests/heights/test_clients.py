from __future__ import annotations

from src.geo.heights import CatastroInspireClient, OvertureBuildingsClient


def _polygon(lon: float = -3.69, lat: float = 40.42) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[
            [lon, lat],
            [lon + 0.0001, lat],
            [lon + 0.0001, lat + 0.0001],
            [lon, lat + 0.0001],
            [lon, lat],
        ]],
    }


class FakeTransport:
    def __init__(self, payload: dict):
        self.payload = payload
        self.calls: list[tuple[str, dict, float]] = []

    def get_json(self, url: str, *, params: dict, timeout: float) -> dict:
        self.calls.append((url, params, timeout))
        return self.payload


def test_catastro_wfs_request_and_namespaced_floor_parser() -> None:
    transport = FakeTransport(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "id": "ES.SDGC.BU.1",
                    "type": "Feature",
                    "geometry": _polygon(),
                    "properties": {"bu-core2d:numberOfFloorsAboveGround": 6, "osm_id": 101},
                }
            ],
        }
    )
    records = CatastroInspireClient("https://catastro.test/wfs", transport).fetch((-3.7, 40.4, -3.6, 40.5))

    assert len(records) == 1
    assert records[0].floors == 6
    assert records[0].source == "catastro_inspire"
    assert records[0].osm_id == 101
    url, params, timeout = transport.calls[0]
    assert url == "https://catastro.test/wfs"
    assert params["service"] == "WFS"
    assert params["typeNames"] == "BU.Building"
    assert params["outputFormat"] == "application/json"
    assert timeout == 30.0


def test_overture_gateway_request_and_height_parser() -> None:
    transport = FakeTransport(
        {
            "type": "FeatureCollection",
            "features": [
                {
                    "id": "overture:building:1",
                    "type": "Feature",
                    "geometry": _polygon(),
                    "properties": {"height": 23.4, "num_floors": 7, "osm_id": "202"},
                },
                {"id": "empty", "type": "Feature", "geometry": _polygon(), "properties": {}},
            ],
        }
    )
    records = OvertureBuildingsClient("https://overture.test/buildings", transport).fetch((-3.7, 40.4, -3.6, 40.5))

    assert len(records) == 1
    assert records[0].height_m == 23.4
    assert records[0].floors == 7
    assert records[0].source == "overture"
    _, params, _ = transport.calls[0]
    assert params["theme"] == "buildings"
    assert params["type"] == "building"
