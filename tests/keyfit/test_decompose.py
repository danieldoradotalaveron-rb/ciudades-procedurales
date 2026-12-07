from pathlib import Path

import numpy as np
import pytest

from src.keyfit.decompose import Blob, classify, decompose, describe, render_debug

H, W = 480, 270
KEYS = [Path("~/projects/paris-after-collapse/scenes/barcelona-sagrada/keys") / f"k{i}.png" for i in (1, 2, 3)]


def blank():
    return np.zeros((H, W), bool)


def top_label(b):
    return classify(b)[0][0]


def test_tower():
    m = blank()
    m[200:480, 120:140] = True
    bl = decompose(m)
    assert len(bl) == 1
    assert top_label(bl[0]) == "tower_or_column"
    assert bl[0].anchored_ground and bl[0].aspect > 10


def test_low_mass():
    m = blank()
    m[400:480, 10:260] = True
    bl = decompose(m)
    assert len(bl) == 1 and top_label(bl[0]) == "mass_low_wide"


def test_sky_blob():
    m = blank()
    yy, xx = np.mgrid[:H, :W]
    m[(yy - 90) ** 2 + (xx - 135) ** 2 < 50**2] = True
    bl = decompose(m)
    assert len(bl) == 1
    assert bl[0].floating_sky and not bl[0].anchored_ground
    assert top_label(bl[0]) == "sky_plume_or_blast"


def test_ring():
    m = blank()
    yy, xx = np.mgrid[:H, :W]
    r2 = (yy - 240) ** 2 + (xx - 135) ** 2
    m[(r2 < 90**2) & (r2 > 55**2)] = True
    bl = decompose(m)
    assert len(bl) == 1 and bl[0].holes == 1
    assert top_label(bl[0]) == "ring_or_gap"


def test_three_towers():
    m = blank()
    for x, top in ((30, 300), (120, 150), (210, 230)):
        m[top:480, x : x + 18] = True
    bl = decompose(m, horizon_y=470)
    assert len(bl) == 3
    assert all(top_label(b) == "tower_or_column" for b in bl)
    assert sorted(b.rel_height for b in bl) == pytest.approx([180 / H, 250 / H, 330 / H])


def test_text_overlap():
    m = blank()
    m[100:300, 50:200] = True
    t = blank()
    t[100:200, 0:W] = True
    b = decompose(m, text_mask=t)[0]
    assert b.text_overlap == pytest.approx(0.5, abs=0.02)
    assert decompose(m)[0].text_overlap == 0.0


def test_noise_removed():
    m = blank()
    m[200:480, 120:140] = True
    rng = np.random.default_rng(0)
    for _ in range(40):
        y, x = rng.integers(0, 190), rng.integers(0, W - 3)
        m[y : y + 2, x : x + 2] = True
    m[300, 125:130] = False  # thin pepper gap inside the tower
    bl = decompose(m)
    assert len(bl) == 1


def test_ground_mass_group():
    m = blank()
    m[380:480, 5:265] = True
    for x, top in ((20, 250), (90, 300), (150, 220), (215, 290)):
        m[top:380, x : x + 25] = True
    bl = decompose(m)
    assert len(bl) == 1 and bl[0].peaks >= 3
    assert top_label(bl[0]) == "ground_mass_group"


def test_empty():
    assert decompose(blank()) == []
    assert describe([]) 


def test_determinism_and_invariants():
    rng = np.random.default_rng(1)
    m = rng.random((H, W)) < 0.002
    m[300:480, 50:90] = True
    m[40:120, 150:230] = True
    a, b = decompose(m), decompose(m)
    assert [x.bbox for x in a] == [x.bbox for x in b]
    assert describe(a) == describe(b)
    assert sum(x.area for x in a) <= m.sum()
    for x in a:
        x0, y0, x1, y1 = x.bbox
        assert 0 <= x0 < x1 <= W and 0 <= y0 < y1 <= H
        assert x.mask.shape == (y1 - y0, x1 - x0)


def test_debug_image():
    m = blank()
    m[200:480, 120:140] = True
    im = render_debug(m, decompose(m))
    assert im.size == (W, H)


@pytest.mark.parametrize("path", KEYS)
def test_provisional_keys(path):
    if not path.exists():
        pytest.skip("provisional keys not available")
    from src.scene.keys import load_key

    m = load_key(path)
    bl = decompose(m)
    assert 1 <= len(bl) <= 12
    assert sum(b.area for b in bl) <= m.sum()
    assert isinstance(bl[0], Blob)
    d = describe(bl)
    assert d and "blob" in d
    for b in bl:
        assert classify(b)
