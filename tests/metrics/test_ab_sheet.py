import numpy as np
from PIL import Image

from src.metrics.ab_sheet import ab_sheet, diff_mean


def _write(d, i, value, w=36, h=64):
    d.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(i)
    arr = np.clip(rng.random((h, w, 3)) * 0.3 + value, 0, 1)
    Image.fromarray((arr * 255).astype(np.uint8)).save(d / f"frame_{i:04d}.png")


def test_sheet_width_and_identical_diff_zero(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for i in range(3):
        _write(a, i, 0.3)
        _write(b, i, 0.3)
    out = ab_sheet(a, b, [0, 1], tmp_path / "out" / "s.png", labels=("old", "new"),
                   keys=[{"id": "k1", "t_s": 1 / 30}])
    img = Image.open(out)
    assert img.width == 1080 and img.height > 100
    ia = np.asarray(Image.open(a / "frame_0000.png").convert("RGB"), dtype=np.float32) / 255
    assert diff_mean(ia, ia.copy()) == 0.0


def test_different_frames_and_missing(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for i in range(3):
        _write(a, i, 0.1)
    for i in range(2):
        _write(b, i, 0.6)
    out = ab_sheet(a, b, [0, 2, 9], tmp_path / "s.png")
    assert out.exists()
    ia = np.asarray(Image.open(a / "frame_0000.png").convert("RGB"), dtype=np.float32) / 255
    ib = np.asarray(Image.open(b / "frame_0000.png").convert("RGB"), dtype=np.float32) / 255
    assert diff_mean(ia, ib) > 0.3


def test_empty_dirs_do_not_fail(tmp_path):
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    assert ab_sheet(tmp_path / "a", tmp_path / "b", [0, "x.png"], tmp_path / "s.png").exists()
