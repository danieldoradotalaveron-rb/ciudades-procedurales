"""The Eiffel Tower must not pick up a hand-drawn outline from leaflet crushing.

Leaflets that would cross the iron are dropped in 3D (``leaflet_hits_tower``). A screen-space
pass that dilates the tower mask and darkens the halo paints a rim into the smoke. That pass
must stay out of the pipeline.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_no_screen_space_leaflet_crush():
    render = (ROOT / "src/render_frame.py").read_text(encoding="utf-8")
    glitch = (ROOT / "src/compositor/tower_glitch.py").read_text(encoding="utf-8")
    assert "crush_tower_leaflets" not in render
    assert "crush_tower_leaflets" not in glitch
    assert "def tower_silhouette" not in glitch
    assert "dilate=3" not in glitch
