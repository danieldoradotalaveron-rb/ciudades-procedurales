import pytest


@pytest.fixture
def hero_stub(monkeypatch):
    """A hero footprint without building a mesh: a tall thin ground tower."""
    from src.keyfit import assign
    from src.keyfit.footprints import Footprint
    fp = Footprint("landmark", "tower", "p", "tower", (2.0, 12.0), "ground", (100.0, 200.0), (15.0, 40.0), "solid",
                   (200.0, 3000.0), (0.5, 0.9), ("tower",))
    monkeypatch.setattr(assign, "hero_footprint", lambda hero: fp if hero else None)
    return fp
