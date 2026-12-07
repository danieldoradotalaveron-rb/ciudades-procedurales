import pytest


@pytest.fixture(autouse=True)
def _no_network_water(monkeypatch):
    """`cli new` looks for water through Overpass by default; tests never go to the network."""
    monkeypatch.setattr("src.agent.place_data.overpass_water_finder", lambda lat, lon: None)
