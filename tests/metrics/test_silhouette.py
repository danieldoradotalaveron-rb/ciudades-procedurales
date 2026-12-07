from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from src.metrics import evaluate_keys, key_iou, key_mask
from src.metrics.__main__ import main
from src.metrics.silhouette import parse_keys_arg

H, W = 640, 360


def _rect(x0: int, x1: int, y0: int = 160, y1: int = 480) -> np.ndarray:
    m = np.zeros((H, W), bool)
    m[y0:y1, x0:x1] = True
    return m


def _frame(figure: np.ndarray, dark_figure: bool = True) -> np.ndarray:
    lum = np.where(figure, 25, 215) if dark_figure else np.where(figure, 215, 25)
    return np.repeat(lum.astype(np.uint8)[..., None], 3, axis=-1)


def test_matching_frame_scores_near_one():
    key = _rect(120, 240)
    res = key_iou(_frame(key), key)
    assert res["iou"] > 0.95 and res["polarity_used"] == "figure"
    assert (key_mask(_frame(key)) & key).sum() / key.sum() > 0.95


def test_shifted_frame_scores_low():
    key = _rect(60, 160)
    assert key_iou(_frame(_rect(200, 300)), key)["iou"] < 0.1


def test_void_polarity_and_auto_selection():
    key = _rect(120, 240)
    frame = _frame(key, dark_figure=False)  # the silhouette is the bright hole
    assert key_iou(frame, key, "figure")["iou"] < 0.1
    assert key_iou(frame, key, "void")["iou"] > 0.95
    auto = key_iou(frame, key, None)
    assert auto["polarity_used"] == "void" and auto["iou"] > 0.95


def _sequence(tmp_path: Path, shapes: list[np.ndarray]) -> Path:
    d = tmp_path / "frames"
    d.mkdir()
    for i, s in enumerate(shapes):
        Image.fromarray(_frame(s)).save(d / f"{i:04d}.png")
    return d


def test_evaluate_keys_pass_and_fail(tmp_path: Path):
    good, bad = _rect(120, 240), _rect(10, 60)
    frames = _sequence(tmp_path, [good] * 10 + [bad] * 10)
    keys = [{"id": "k1", "t_s": 0.4, "mask": good, "polarity": "figure"}, {"id": "k2", "t_s": 1.6, "mask": good, "polarity": "figure"}]
    out = evaluate_keys(frames, keys, fps=10)
    assert out["keys"][0]["iou"] > 0.95 and out["keys"][0]["min_iou_window"] > 0.95
    assert out["keys"][1]["iou"] < 0.1
    assert [f["severity"] for f in out["findings"]] == ["alta", "alta"]
    assert all(f["component"] == "keys" and f["evidence"]["key"] == "k2" for f in out["findings"])
    assert {f["evidence"]["metric"] for f in out["findings"]} == {"key_iou", "key_hold_iou"}
    json.dumps(out, allow_nan=False)


def test_window_catches_a_frame_that_only_flashes_the_key(tmp_path: Path):
    good, bad = _rect(120, 240), _rect(10, 60)
    frames = _sequence(tmp_path, [bad] * 8 + [good] + [bad] * 8)
    out = evaluate_keys(frames, [{"t_s": 0.8, "mask": good, "polarity": "figure"}], fps=10)
    assert out["keys"][0]["iou"] > 0.95
    assert [f["evidence"]["metric"] for f in out["findings"]] == ["key_hold_iou"]


def test_text_overlap(tmp_path: Path):
    key = _rect(120, 240)
    frames = _sequence(tmp_path, [key] * 4)
    inside = _rect(130, 230, 300, 340)
    clear = _rect(0, 100, 560, 620)
    hit = evaluate_keys(frames, [{"t_s": 0.2, "mask": key}], fps=10, text_mask=inside)
    miss = evaluate_keys(frames, [{"t_s": 0.2, "mask": key}], fps=10, text_mask=clear)
    assert hit["keys"][0]["text_overlap"] > 0.9
    assert any(f["evidence"]["metric"] == "key_text_overlap" for f in hit["findings"])
    assert miss["keys"][0]["text_overlap"] == 0.0 and miss["findings"] == []


def test_cli_keys(tmp_path: Path):
    key = _rect(120, 240)
    frames = _sequence(tmp_path, [key] * 6)
    Image.fromarray(np.where(key, 0, 255).astype(np.uint8)).save(tmp_path / "k1.png")
    out = tmp_path / "r.json"
    assert main(["keys", str(frames), "--keys", f"{tmp_path / 'k1.png'}@0.3", "--fps", "10", "--out", str(out)]) == 0
    rep = json.loads(out.read_text())
    assert rep["keys"][0]["id"] == "k1" and rep["keys"][0]["iou"] > 0.95 and rep["findings"] == []
    assert parse_keys_arg("a.png@2.5:void,b.png@8")[0]["polarity"] == "void"
