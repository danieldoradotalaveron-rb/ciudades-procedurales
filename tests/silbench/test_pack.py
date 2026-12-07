import cv2
import numpy as np
import pytest

from src.silbench.pack import ASPECT, PACK_DIR, SPLITS, load_pack, validate_pack


def test_counts_and_splits():
    seqs = load_pack()
    assert len(seqs) == 36
    assert sum(len(s.keys) for s in seqs) == 108
    assert len(list(PACK_DIR.glob("images/*.png"))) == 108
    assert {sp: len(load_pack(sp)) for sp in SPLITS} == {"train": 26, "val": 6, "test": 4}


def test_no_leak_between_splits():
    ids = [{s.scene_id for s in load_pack(sp)} for sp in SPLITS]
    assert not (ids[0] & ids[1]) and not (ids[0] & ids[2]) and not (ids[1] & ids[2])


def test_sequences_are_ordered_and_share_seed():
    for s in load_pack():
        assert [k.beat for k in s.keys] == ["ESTABLISH", "APPROACH", "REVEAL"]
        assert {k.meta["seed"] for k in s.keys} == {s.seed}
        assert s.city["hero"] == s.hero


def test_images_are_binary_540x960():
    for s in load_pack():
        for k in s.keys:
            im = cv2.imread(str(k.path), cv2.IMREAD_UNCHANGED)
            assert im.shape == (960, 540)
            assert set(np.unique(im).tolist()) <= {0, 255}
            assert abs(im.shape[1] / im.shape[0] - ASPECT) < 1e-6


def test_pack_passes_key_contract():
    assert validate_pack() == []


def test_theme_flag():
    seqs = load_pack()
    assert any(not s.on_theme for s in seqs) and any(s.on_theme for s in seqs)
    assert sum(not s.on_theme for s in seqs) == 9


def test_bad_split():
    with pytest.raises(ValueError):
        load_pack("dev")
