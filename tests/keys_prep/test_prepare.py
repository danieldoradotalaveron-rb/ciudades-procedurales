import cv2
import numpy as np

from src.keys_prep import prepare_key
from src.keys_prep.__main__ import main


def _circle(shape, color=0, bg=255, antialias=True):
    h, w = shape[:2]
    im = np.full(shape, bg, np.uint8)
    cv2.circle(im, (w // 2, h // 2), min(h, w) // 4, (color,) * (shape[2] if len(shape) == 3 else 1) if len(shape) == 3 else color, -1,
               cv2.LINE_AA if antialias else cv2.LINE_8)
    return im


def _write(tmp_path, name, im):
    p = tmp_path / name
    cv2.imwrite(str(p), im)
    return p


def _read(p):
    return cv2.imread(str(p), cv2.IMREAD_UNCHANGED)


def test_greys_become_binary(tmp_path):
    im = cv2.GaussianBlur(_circle((400, 225)), (9, 9), 0)
    r = prepare_key(_write(tmp_path, "a.png", im), tmp_path / "o.png")
    out = _read(tmp_path / "o.png")
    assert out.shape == (1920, 1080) and out.ndim == 2
    assert set(np.unique(out)) <= {0, 255}
    assert not r["inverted"] and r["errors"] == []


def test_inverted_detected_and_forced(tmp_path):
    im = _circle((400, 225), color=255, bg=0)  # white figure on black: >60 % black
    p = _write(tmp_path, "a.png", im)
    r = prepare_key(p, tmp_path / "o.png")
    assert r["inverted"] and r["warnings"] and r["black_ratio"] < 0.4
    r2 = prepare_key(_write(tmp_path, "b.png", _circle((400, 225))), tmp_path / "o2.png", invert=True)
    assert r2["inverted"] and r2["black_ratio"] > 0.6 and r2["errors"] == []


def test_other_aspect_pad_and_crop(tmp_path):
    p = _write(tmp_path, "w.png", _circle((300, 600)))
    pad = prepare_key(p, tmp_path / "pad.png", fit="pad")
    crop = prepare_key(p, tmp_path / "crop.png", fit="crop")
    a, b = _read(tmp_path / "pad.png"), _read(tmp_path / "crop.png")
    assert a.shape == b.shape == (1920, 1080)
    assert (a[:100] == 255).all() and pad["warnings"] and pad["errors"] == []
    assert b.mean() < a.mean() and crop["fit"] == "crop"


def test_rgb_and_rgba(tmp_path):
    rgb = cv2.cvtColor(_circle((320, 180)), cv2.COLOR_GRAY2BGR)
    rgb[..., 2] = np.minimum(rgb[..., 2], 200)  # tinted
    r = prepare_key(_write(tmp_path, "c.jpg", rgb), tmp_path / "o.png")
    out = _read(tmp_path / "o.png")
    assert out.ndim == 2 and set(np.unique(out)) <= {0, 255} and r["errors"] == []


def test_cli(tmp_path):
    ps = [str(_write(tmp_path, f"s{i}.png", _circle((320, 180)))) for i in range(3)]
    assert main(ps + ["--out", str(tmp_path / "out")]) == 0
    assert all((tmp_path / "out" / f"k{i}.png").exists() for i in (1, 2, 3))
