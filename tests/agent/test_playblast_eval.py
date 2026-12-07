"""Playblast evaluation and key-window mode: synthetic frames, no GPU, no video codec."""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from src.agent import evaluate as ev
from src.agent import key_window as kw
from src.agent import playblast_eval as pe

H, W, FPS, N = 96, 54, 30, 60


def _key():
    """Black rectangle in the middle (the silhouette)."""
    m = np.zeros((H, W), bool)
    m[20:70, 15:40] = True
    return m


def _clay(i, n=N, still=(), shape_ok=True):
    pos = i
    for a, b in still:
        if a <= i <= b:
            pos = a
    img = np.full((H, W, 3), 200, np.uint8)             # light clay
    top, bot = (20, 70) if shape_ok else (60, 95)
    img[top:bot, 15:40] = 40                             # dark figure; the key's black
    img[:, :, :] = np.roll(img, int(pos % 6), axis=1)    # a little camera drift
    img[85:, : int(pos / n * W)] = 120                   # moving marker
    return img


def _frames(**kw_):
    return [_clay(i, **kw_) for i in range(N)]


KEYS = [{"id": "k1", "t_s": 1.0, "mask": _key(), "polarity": "figure"}]


def test_window_frames_and_spec():
    assert kw.window_frames(1.0, 30, 100, 3) == [21, 24, 27, 30, 33, 36, 39]
    assert kw.window_frames(0.0, 30, 100, 3)[0] == 0
    assert kw.spec_of([0, 1, 2, 5, 7, 8]) == "0-2,5,7-8"
    assert len(kw.frames_for_keys([{"t_s": 1}, {"t_s": 5}], 30, 450, 3)) == 14


def test_score_keys_sparse_window():
    frames = {i: _clay(i) for i in kw.window_frames(1.0, FPS, N, 3)}
    rep = kw.score_keys(frames.get, KEYS, FPS, N)
    row = rep["keys"][0]
    assert row["iou"] > 0.75 and row["window_measured"] == 7 < row["window_size"] and not rep["findings"]
    bad = {i: _clay(i, shape_ok=False) for i in frames}
    rep = kw.score_keys(bad.get, KEYS, FPS, N)
    assert {f["evidence"]["metric"] for f in rep["findings"]} >= {"key_iou"}
    assert kw.score_keys({}.get, KEYS, FPS, N)["missing"] == ["k1"]


def _write(d, frames, only=None):
    d.mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(frames):
        if only is None or i in only:
            Image.fromarray(f).save(d / f"f{i:04d}.png")
    return d


def test_evaluate_keys_only_marks_partial_and_skips_whole_sequence_checks(tmp_path):
    have = set(kw.window_frames(1.0, FPS, N, 3))
    d = _write(tmp_path, _frames(shape_ok=False), have)
    assert ev.post_is_gappy(d)
    res = ev.evaluate_keys_only(d, keys=KEYS, fps=FPS, n_total=N)
    assert res["partial"] and res["mode"] == "keys_only" and res["complete"] is False
    assert res["frames"] == len(have) and "partial" in res["notes"][0]
    metrics = {f["evidence"]["metric"] for f in res["findings"]}
    assert "key_iou" in metrics and not metrics & {"loop_seam", "dead_stretch", "hook", "motion"}
    f = res["findings"][0]
    assert f["requires"][0].startswith("render:") and "post" in f["requires"]
    assert "keys-only" in ev.format_summary({**res, "scene": "s", "post_key": "k", "path": "p"})


def test_post_is_gappy(tmp_path):
    d = _write(tmp_path / "a", _frames(), set(range(10)))
    assert not ev.post_is_gappy(d)
    d = _write(tmp_path / "b", _frames(), {0, 1, 5})
    assert ev.post_is_gappy(d)
    assert ev.post_is_gappy(_write(tmp_path / "c", _frames(), {7}))
    assert not ev.post_is_gappy(tmp_path / "missing")


def test_playblast_clean_scene_has_no_blocking_findings():
    res = pe.evaluate_playblast(_frames(), fps=FPS, keys=KEYS, annotated=False)
    assert not [f for f in res["findings"] if f["severity"] == "alta"]
    assert res["keys"][0]["iou"] > 0.75 and len(res["curves"]["motion_energy"]) == N
    assert res["mode"] == "playblast"


def test_playblast_dead_stretch_loop_seam_and_requires():
    frames = _frames(still=[(10, 55)])
    res = pe.evaluate_playblast(frames, fps=FPS, annotated=False, thresholds={"dead_min_s": 1.0, "motion_min": 0.002})
    dead = [f for f in res["findings"] if f["evidence"]["metric"] == "dead_stretch"]
    assert dead and dead[0]["requires"][0] == "playblast" and res["dead_stretches"]
    frames = _frames()
    frames[-1] = np.full((H, W, 3), 255, np.uint8)
    res = pe.evaluate_playblast(frames, fps=FPS, annotated=False)
    seam = [f for f in res["findings"] if f["evidence"]["metric"] == "loop_seam"]
    assert seam and seam[0]["requires"][0] == "playblast" and "loops" in seam[0]["requires"]


def test_playblast_key_miss_is_alta_and_decoder_is_injectable(tmp_path):
    calls = []

    def decoder(path):
        calls.append(path)
        return _frames(shape_ok=False), FPS
    res = pe.evaluate_playblast(video=tmp_path / "x.mp4", decoder=decoder, keys=KEYS, annotated=False)
    assert calls == [tmp_path / "x.mp4"]
    assert any(f["severity"] == "alta" and f["evidence"]["metric"] == "key_iou" for f in res["findings"])


def test_overlay_is_painted_away():
    base = _clay(30)
    marked = base.copy()
    marked[30:34, 10:44] = (255, 40, 40)                                  # red key outline
    marked[:5, :10] = 255                                                  # label
    static = pe.overlay_mask((H, W), [(0.1, 0.5, 0.9, 0.9)])
    clean = pe.clean_frame(marked, static)
    assert np.abs(clean.astype(int) - base.astype(int)).mean() < 12
    assert not ((clean[..., 0] > 150) & (clean[..., 1] < 100)).any()
    assert np.array_equal(pe.clean_frame(base, None), base)


def test_ffmpeg_decoder_roundtrip_if_available(tmp_path):
    import shutil
    if not shutil.which("ffmpeg"):
        pytest.skip("no ffmpeg")
    import subprocess
    frames = _frames()
    frames = [np.pad(f, ((0, 0), (0, 0), (0, 0))) for f in frames]
    out = tmp_path / "v.mp4"
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                          "-r", "30", "-i", "-", "-pix_fmt", "yuv420p", str(out)], stdin=subprocess.PIPE)
    for f in frames:
        p.stdin.write(f.tobytes())
    p.stdin.close()
    if p.wait() != 0:
        pytest.skip("ffmpeg could not encode")
    dec, fps = pe._decode_ffmpeg(out)
    assert len(dec) == N and abs(fps - 30) < 1e-6 and dec[0].shape == (H, W, 3)
    dec2, _ = pe.decode_video(out)
    assert len(dec2) == N


def test_command_registered():
    from src.agent.commands import discover
    assert "playblast-eval" in {m.NAME for m in discover()}
