from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.geo.heights import ExternalHeight, GradientBoostingHeightModel, estimate_heights
from src.geo.heights.geometry import area_perimeter_m


def _square(lon: float, lat: float, side_m: float) -> dict:
    dy = side_m / 111_320.0
    dx = dy / np.cos(np.deg2rad(lat))
    return {
        "type": "Polygon",
        "coordinates": [[[lon, lat], [lon + dx, lat], [lon + dx, lat + dy], [lon, lat + dy], [lon, lat]]],
    }


def _footprints() -> dict:
    features = []
    uses = ("apartments", "commercial", "school", "industrial")
    for index in range(20):
        geometry = _square(-3.70 + (index % 5) * 0.001, 40.41 + (index // 5) * 0.001, 10 + index)
        properties: dict = {"osm_id": 1000 + index, "building": uses[index % len(uses)]}
        if index in (0, 4, 8, 12, 16):
            properties["height"] = f"{9 + index * 0.8:.1f} m"
        elif index in (1, 5, 9, 13, 17):
            properties["building:levels"] = 3 + index % 4
        features.append(
            {
                "type": "Feature",
                "id": f"way/{1000 + index}",
                "properties": properties,
                "geometry": geometry,
            }
        )
    return {"type": "FeatureCollection", "center": [-3.693, 40.419], "features": features}


class FakeHeightClient:
    def __init__(self, records: list[ExternalHeight]):
        self.records = records
        self.bboxes: list[tuple[float, float, float, float]] = []

    def fetch(self, bbox: tuple[float, float, float, float]) -> list[ExternalHeight]:
        self.bboxes.append(bbox)
        return self.records


def test_estimate_twenty_footprints_with_remote_sources_and_imputation() -> None:
    document = _footprints()
    catastro = FakeHeightClient(
        [ExternalHeight("cat-2", None, "catastro_inspire", floors=8, confidence=0.95, osm_id=1002)]
    )
    overture = FakeHeightClient(
        [ExternalHeight("ov-3", None, "overture", height_m=31.5, floors=10, confidence=0.9, osm_id="1003")]
    )

    result = estimate_heights(document, catastro_client=catastro, overture_client=overture)

    assert len(result) == 20
    assert all(set(row) == {"osm_id", "height_m", "floors", "source", "confidence"} for row in result)
    assert [row["osm_id"] for row in result] == list(range(1000, 1020))
    assert result[2] == {
        "osm_id": 1002,
        "height_m": 24.0,
        "floors": 8,
        "source": "catastro_inspire",
        "confidence": 0.95,
    }
    assert result[3]["height_m"] == 31.5
    assert result[3]["source"] == "overture"
    assert sum(row["source"] == "imputed_gradient_boosting" for row in result) == 8
    assert all(3.0 <= row["height_m"] <= 300.0 for row in result)
    assert all(0.0 < row["confidence"] <= 1.0 for row in result)
    assert len(catastro.bboxes) == len(overture.bboxes) == 1
    assert catastro.bboxes[0] == overture.bboxes[0]


def test_spatial_matching_and_remote_priority_over_osm() -> None:
    document = _footprints()
    footprint = document["features"][0]
    client = FakeHeightClient(
        [ExternalHeight("spatial", footprint["geometry"], "catastro_inspire", floors=11, confidence=0.95)]
    )

    result = estimate_heights(document, catastro_client=client)
    assert result[0]["source"] == "catastro_inspire"
    assert result[0]["height_m"] == 33.0


def test_offline_path_input_and_default_when_nothing_is_known(tmp_path: Path) -> None:
    document = _footprints()
    for feature in document["features"]:
        feature["properties"].pop("height", None)
        feature["properties"].pop("building:levels", None)
    path = tmp_path / "footprints.geojson"
    path.write_text(json.dumps(document), encoding="utf-8")

    result = estimate_heights(path)
    assert len(result) == 20
    assert {row["source"] for row in result} == {"regional_default"}
    assert {row["height_m"] for row in result} == {12.0}


def test_gradient_boosting_learns_area_and_neighbour_signal() -> None:
    x = np.column_stack((np.arange(20), np.arange(20) % 3)).astype(np.float64)
    y = 5.0 + x[:, 0] * 2.0 + x[:, 1]
    model = GradientBoostingHeightModel(estimators=100, learning_rate=0.1).fit(x, y)
    prediction = model.predict(x)

    assert np.mean(np.abs(prediction - y)) < 2.0
    assert prediction[-1] > prediction[0] + 25.0


def test_multipolygon_area_counts_each_exterior() -> None:
    first = _square(-3.7, 40.4, 10)["coordinates"]
    second = _square(-3.699, 40.401, 10)["coordinates"]
    area, perimeter = area_perimeter_m({"type": "MultiPolygon", "coordinates": [first, second]})
    assert 190.0 < area < 210.0
    assert 75.0 < perimeter < 85.0


def test_validation_and_empty_collection() -> None:
    assert estimate_heights({"type": "FeatureCollection", "features": []}) == []
    bad = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {}, "geometry": _square(0, 0, 10)}
        ],
    }
    with np.testing.assert_raises_regex(ValueError, "needs properties.osm_id"):
        estimate_heights(bad)
    with np.testing.assert_raises_regex(ValueError, "FeatureCollection"):
        estimate_heights({"type": "Feature", "geometry": _square(0, 0, 10)})


def _grid(n: int, known_every: int = 5, levels: int = 40) -> dict:
    features = []
    for index in range(n):
        properties: dict = {"osm_id": 5000 + index, "building": "yes"}
        if index % known_every == 0:
            properties["building:levels"] = levels  # tall neighbours: must not make everything tall
        features.append({"type": "Feature", "id": 5000 + index, "properties": properties,
                         "geometry": _square(2.10 + (index % 30) * 0.0003, 41.38 + (index // 30) * 0.0003, 14)})
    return {"type": "FeatureCollection", "features": features}


PROFILE = {
    "architecture": {"floor_height_m": 3.4, "block_geometry": {"floors": {"min": 4, "max": 7, "typical": 6}}},
    "building_heights": {"typical_height_m_by_osm_use": {"house": 8.0, "default": 22.0}},
}


def test_imputed_heights_follow_the_profile_with_per_building_variation() -> None:
    rows = estimate_heights(_grid(300), profile=PROFILE, seed=3)
    imputed = [r for r in rows if r["source"] == "imputed_profile"]
    assert len(imputed) == 240
    floors = {r["floors"] for r in imputed}
    assert floors <= set(range(4, 8)) and len(floors) >= 3  # profile range, genuinely varied
    assert all(abs(r["height_m"] - r["floors"] * 3.4) < 1e-6 for r in imputed)
    assert max(r["height_m"] for r in imputed) < 40 * 3.0  # the 40-level neighbours do not drag them up
    measured = [r for r in rows if r["source"] == "osm_levels"]
    assert all(r["floors"] == 40 for r in measured)


def test_imputation_is_deterministic_in_seed_and_way_id_not_in_order() -> None:
    document = _grid(120)
    first = estimate_heights(document, profile=PROFILE, seed=11)
    assert first == estimate_heights(document, profile=PROFILE, seed=11)
    other = estimate_heights(document, profile=PROFILE, seed=12)
    assert [r["height_m"] for r in first] != [r["height_m"] for r in other]


def test_use_specific_prior_and_profile_without_known_heights() -> None:
    document = _grid(40)
    for index, feature in enumerate(document["features"]):
        feature["properties"].pop("building:levels", None)
        feature["properties"]["building"] = "house" if index % 2 else "yes"
    rows = estimate_heights(document, profile=PROFILE, seed=1)
    assert {r["source"] for r in rows} == {"imputed_profile"}
    houses = [r["height_m"] for r in rows[1::2]]
    others = [r["height_m"] for r in rows[0::2]]
    assert max(houses) < min(others)  # houses stay low, generic buildings in the 4-7 floor band
    assert len(set(others)) >= 3


def test_without_profile_imputation_stays_inside_measured_range() -> None:
    document = _grid(200, levels=5)
    for index, feature in enumerate(document["features"]):
        if "building:levels" in feature["properties"]:
            feature["properties"]["building:levels"] = 3 + (index // 5) % 5  # measured: 3..7 levels
    rows = estimate_heights(document)
    imputed = [r["height_m"] for r in rows if r["source"] == "imputed_gradient_boosting"]
    assert imputed and max(imputed) <= 7 * 3.0 and len(set(imputed)) >= 2


def test_neighbour_search_matches_bruteforce() -> None:
    from src.geo.heights.estimator import _known_value, _matrix
    from src.geo.heights.geometry import centroid_lonlat, distance_m

    document = _grid(60)
    features = document["features"]
    known = [_known_value(f) for f in features]
    centroids = [centroid_lonlat(f["geometry"]) for f in features]
    matrix = _matrix(features, known, centroids[0], centroids)
    for index in (0, 1, 7, 33):
        near = sorted((distance_m(centroids[index], centroids[o]), known[o][0])
                      for o in range(60) if o != index and known[o] is not None)[:5]
        assert abs(matrix[index, 2] - np.mean([h for _, h in near])) < 1e-9
