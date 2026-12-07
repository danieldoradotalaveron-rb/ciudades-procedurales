import pytest


@pytest.fixture(autouse=True)
def _private_taste(tmp_path, monkeypatch):
    """The studio tests never read or write the user's real taste memory."""
    monkeypatch.setenv("PAC_TASTE", str(tmp_path / "taste.json"))
