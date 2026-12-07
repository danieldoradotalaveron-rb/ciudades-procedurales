import csv
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from src.silgen.__main__ import main
from src.silgen.families import FAMILIES, on_theme
from src.silgen.frame import render
from src.silgen.pack import make_scenes, v1_scenes, write_pack
from src.silbench.pack import PACK_DIR


@pytest.fixture(scope="module")
def regen(tmp_path_factory):
    out = tmp_path_factory.mktemp("regen")
    write_pack(out, 36, sheets=False)
    return out


def test_regenerates_pack_v1_bit_for_bit(regen):
    for name in ("manifest.jsonl", "cities.json", "dataset.csv"):
        assert (regen / name).read_bytes() == (PACK_DIR / name).read_bytes(), name
    for f in sorted((PACK_DIR / "images").glob("*.png")):
        a = np.asarray(Image.open(f))
        b = np.asarray(Image.open(regen / "images" / f.name))
        assert np.array_equal(a, b), f.name


def test_same_seed_same_image():
    sc = make_scenes(3)[2]
    a, b = render(sc, 1)[0], render(sc, 1)[0]
    assert np.array_equal(np.asarray(a), np.asarray(b))


def test_images_are_binary():
    im, _ = render(make_scenes(1)[0], 2)
    assert set(np.unique(np.asarray(im)).tolist()) <= {0, 255}


def test_more_than_36_scenes_is_deterministic_and_valid():
    a, b = make_scenes(40), make_scenes(40)
    assert a == b and len(a) == 40
    assert a[:36] == make_scenes(36)
    for sc in a[36:]:
        assert sc["family"] in FAMILIES and sc["hero"] in FAMILIES[sc["family"]]["heroes"]
    assert {sc["split"] for sc in a} == {"train", "val", "test"}


def test_every_family_and_hero_renders():
    for fam, info in FAMILIES.items():
        for hero in info["heroes"]:
            sc = dict(make_scenes(1)[0], family=fam, hero=hero)
            im, _ = render(sc, 0)
            assert 0 < (np.asarray(im) == 0).mean() < 1


def test_theme_flags():
    assert not on_theme("alien") and on_theme("gothic")
    assert sum(not on_theme(s["family"]) for s in v1_scenes()) == 9


def test_cli(tmp_path, capsys):
    assert main(["--scenes", "2", "--out", str(tmp_path), "--no-sheets"]) == 0
    assert "2 sequences" in capsys.readouterr().out
    assert len(list((tmp_path / "images").glob("*.png"))) == 6
    assert len(json.loads((tmp_path / "cities.json").read_text())) == 2
    assert len(list(csv.DictReader((tmp_path / "dataset.csv").open()))) == 6
