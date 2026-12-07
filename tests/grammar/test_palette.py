"""A reference image lends its colours to the palette override; a missing image is reported, not ignored."""
import json
from pathlib import Path

import numpy as np
from PIL import Image

from src.grammar import compose
from src.grammar.palette import ramps_from_image


def _img(tmp_path):
    a = np.zeros((60, 60, 3), np.uint8)
    a[:, :20] = (20, 25, 60); a[:, 20:40] = (180, 120, 60); a[:, 40:] = (200, 200, 190); a[:15] = (5, 5, 10)
    p = tmp_path / "ref.png"
    Image.fromarray(a).save(p)
    return p


def test_ramps_are_valid_overrides(tmp_path):
    r = ramps_from_image(_img(tmp_path))["ramps"]
    from src.compositor.pixelart import RAMP_GROUPS
    assert set(r) <= set(RAMP_GROUPS)
    for stops in r.values():
        assert len(stops) >= 2 and all(len(s) == 3 and all(0 <= c <= 1 for c in s) for s in stops)
        lum = [0.2126 * s[0] + 0.7152 * s[1] + 0.0722 * s[2] for s in stops]
        assert lum == sorted(lum)
    assert ramps_from_image(_img(tmp_path)) == ramps_from_image(_img(tmp_path))
    from src.compositor.pixelart import build_palette
    build_palette({"ramps": r})                       # the engine accepts it


def test_compose_uses_the_reference(tmp_path):
    base = json.load(open("scenes/barcelona-sagrada/scene.json"))
    c = compose({"prompt": "una ciudad con la paleta de esta imagen", "style": {"palette_from": str(_img(tmp_path))}}, base)
    assert "ramps" in c.patch["pixel_art"]["palette"]
    assert any(e["asked"].startswith("paleta") and e["status"] == "ok" for e in c.explanation)
    c = compose({"prompt": "una ciudad con la paleta de esta imagen", "style": {"palette_from": "no/existe.png"}}, base)
    assert "palette" not in c.patch.get("pixel_art", {}) and any(e["status"] == "missing" and "existe.png" in e["note"] for e in c.explanation)
