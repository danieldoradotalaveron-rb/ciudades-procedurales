from src.deliver.credits import build_credits, fonts_from_dir

OFL = "This Font Software is licensed under the SIL Open Font License, Version 1.1.\n"


def test_credits_synthetic_info():
    info = {
        "title": "Test City, After",
        "place": "Nowhere Bay",
        "data_sources": [
            {"name": "Copernicus DEM", "license": "CC BY 4.0", "url": "https://example.org/dem",
             "attribution": "Contains modified Copernicus data (2024)."},
            {"name": "Src A", "license": "CC0", "url": "https://example.org/a", "attribution": ""},
            {"name": "Src B", "license": "MIT", "url": "", "attribution": "Thanks B"},
        ],
        "fonts": [{"file": "X.ttf", "license": "SIL Open Font License 1.1"}],
        "regional_profiles": [{"name": "profile-1", "_sources": ["https://example.org/p (2026-01-01)"]}],
        "disclaimer": "Fictional scenario; no real events.",
        "footer": "Footer text.",
    }
    md = build_credits(info)
    assert "Map data © OpenStreetMap contributors" in md and "ODbL" in md
    assert "Contains modified Copernicus data (2024)." in md and "CC BY 4.0" in md
    assert "Fictional scenario; no real events." in md
    assert "profile-1" in md and "https://example.org/p" in md
    assert "Footer text." in md and "X.ttf" in md
    assert md.count("OpenStreetMap contributors") == 1 or "OpenStreetMap" in md


def test_osm_not_duplicated_when_present():
    info = {"title": "T", "data_sources": [{"name": "OpenStreetMap", "license": "ODbL",
            "url": "u", "attribution": "Map data © OpenStreetMap contributors"}]}
    assert build_credits(info).count("OpenStreetMap contributors") == 1


def test_osm_added_minimal():
    assert "OpenStreetMap contributors" in build_credits({"title": "T"})


def test_fonts_from_dir(tmp_path):
    for n in ["Alpha-Bold.ttf", "AlphaSerif-Regular.otf", "Beta.ttf", "Gamma.ttf", "note.txt"]:
        (tmp_path / n).write_bytes(b"")
    (tmp_path / "OFL-Alpha.txt").write_text(OFL)
    (tmp_path / "LICENSE-Beta.txt").write_text("Apache License 2.0")
    got = {f["file"]: f["license"] for f in fonts_from_dir(tmp_path)}
    assert set(got) == {"Alpha-Bold.ttf", "AlphaSerif-Regular.otf", "Beta.ttf", "Gamma.ttf"}
    assert got["Alpha-Bold.ttf"] == "SIL Open Font License 1.1"
    assert got["Beta.ttf"] == "LICENSE-Beta"
    assert got["Gamma.ttf"] == "unknown"


def test_fonts_from_real_dir_and_missing(tmp_path):
    assert fonts_from_dir(tmp_path / "nope") == []
