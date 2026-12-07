"""Injectable adapters for Catastro INSPIRE and Overture building heights."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class JsonTransport(Protocol):
    def get_json(self, url: str, *, params: dict[str, Any], timeout: float) -> Any: ...


class RequestsTransport:
    """Default transport, imported lazily so tests need no network library."""

    def get_json(self, url: str, *, params: dict[str, Any], timeout: float) -> Any:
        import requests

        response = requests.get(url, params=params, timeout=timeout)
        response.raise_for_status()
        return response.json()


@dataclass(frozen=True)
class ExternalHeight:
    external_id: str
    geometry: dict[str, Any] | None
    source: str
    height_m: float | None = None
    floors: int | None = None
    confidence: float = 0.8
    osm_id: str | int | None = None


def _property(properties: dict[str, Any], *names: str) -> Any:
    wanted = {name.lower() for name in names}
    for key, value in properties.items():
        local = key.rsplit(":", 1)[-1].lower()
        if local in wanted:
            return value
    return None


def _positive_float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result > 0 else None


def _positive_int(value: Any) -> int | None:
    number = _positive_float(value)
    return max(1, round(number)) if number is not None else None


def parse_catastro(payload: dict[str, Any]) -> list[ExternalHeight]:
    records: list[ExternalHeight] = []
    for index, feature in enumerate(payload.get("features", [])):
        properties = feature.get("properties") or {}
        floors = _positive_int(_property(properties, "numberOfFloorsAboveGround"))
        if floors is None:
            continue
        records.append(
            ExternalHeight(
                external_id=str(feature.get("id", f"catastro-{index}")),
                geometry=feature.get("geometry"),
                floors=floors,
                source="catastro_inspire",
                confidence=0.95,
                osm_id=_property(properties, "osm_id", "osmId"),
            )
        )
    return records


def parse_overture(payload: dict[str, Any]) -> list[ExternalHeight]:
    records: list[ExternalHeight] = []
    for index, feature in enumerate(payload.get("features", [])):
        properties = feature.get("properties") or {}
        height = _positive_float(_property(properties, "height", "height_m"))
        floors = _positive_int(_property(properties, "num_floors", "floors", "levels"))
        if height is None and floors is None:
            continue
        records.append(
            ExternalHeight(
                external_id=str(feature.get("id", f"overture-{index}")),
                geometry=feature.get("geometry"),
                height_m=height,
                floors=floors,
                source="overture",
                confidence=0.90 if height is not None else 0.82,
                osm_id=_property(properties, "osm_id", "osmId"),
            )
        )
    return records


class CatastroInspireClient:
    def __init__(self, endpoint: str, transport: JsonTransport | None = None, timeout: float = 30.0):
        self.endpoint = endpoint
        self.transport = transport or RequestsTransport()
        self.timeout = timeout

    def fetch(self, bbox: tuple[float, float, float, float]) -> list[ExternalHeight]:
        payload = self.transport.get_json(
            self.endpoint,
            params={
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": "BU.Building",
                "srsName": "EPSG:4326",
                "bbox": ",".join(map(str, bbox)) + ",EPSG:4326",
                "outputFormat": "application/json",
            },
            timeout=self.timeout,
        )
        return parse_catastro(payload)


class OvertureBuildingsClient:
    """Adapter for an HTTP GeoJSON gateway backed by Overture buildings."""

    def __init__(self, endpoint: str, transport: JsonTransport | None = None, timeout: float = 30.0):
        self.endpoint = endpoint
        self.transport = transport or RequestsTransport()
        self.timeout = timeout

    def fetch(self, bbox: tuple[float, float, float, float]) -> list[ExternalHeight]:
        payload = self.transport.get_json(
            self.endpoint,
            params={
                "bbox": ",".join(map(str, bbox)),
                "theme": "buildings",
                "type": "building",
                "format": "geojson",
            },
            timeout=self.timeout,
        )
        return parse_overture(payload)
