from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

import src.metrics.core as core
from src.metrics import (
    dark_ratio,
    evaluate,
    focus_visible,
    loop_seam,
    mobile_contrast,
    oklab_histogram,
    spectral_residual_saliency,
    ui_overlap,
)


def _write_png(path: Path, rgb: np.ndarray) -> None:
    Image.fromarray(np.asarray(np.clip(rgb, 0, 1) * 255, dtype=np.uint8), "RGB").save(path)


def _sequence(directory: Path, count: int = 4) -> tuple[list[np.ndarray], np.ndarray, np.ndarray]:
    directory.mkdir()
    frames: list[np.ndarray] = []
    focus = np.zeros((count, 48, 64), dtype=np.float32)
    text = np.zeros_like(focus)
    for index in range(count):
        frame = np.full((48, 64, 3), 0.03, dtype=np.float32)
        x = 8 + index * 3
        frame[16:32, x : x + 12] = (0.9, 0.35, 0.1)
        focus[index, 16:32, x : x + 12] = 1.0
        text[index, 40:45, 4:32] = 1.0
        frames.append(frame)
        _write_png(directory / f"frame_{index:04d}.png", frame)
    return frames, focus, text


def test_scalar_metrics_and_histograms() -> None:
    black = np.zeros((24, 32, 3), dtype=np.float32)
    split = black.copy()
    split[:, 16:] = 1.0

    assert dark_ratio(black) == 1.0
    assert dark_ratio(split) == 0.5
    assert mobile_contrast(black) == 0.0
    assert mobile_contrast(split) > 0.99
    assert loop_seam(black, split) == 0.5

    histogram = oklab_histogram(split, bins=8)
    assert set(histogram) == {"L", "a", "b"}
    assert all(len(histogram[channel]) == 8 for channel in histogram)
    assert all(np.isclose(sum(histogram[channel]), 1.0) for channel in histogram)

    saliency = spectral_residual_saliency(split)
    assert saliency.shape == black.shape[:2]
    assert saliency.dtype == np.float32
    assert 0.0 <= float(saliency.min()) <= float(saliency.max()) <= 1.0
    assert not np.any(spectral_residual_saliency(black))


def test_mask_metrics() -> None:
    focus = np.zeros((10, 10), dtype=np.float32)
    focus[2:6, 2:6] = 0.5
    interface = np.zeros_like(focus)
    interface[:, :4] = 1.0

    assert focus_visible(focus, reference_area=16.0) == 0.5
    assert np.isclose(ui_overlap(focus, interface), 0.5)

    image = np.full((10, 10, 3), 0.1, dtype=np.float32)
    image[2:6, 2:6] = 0.9
    binary_focus = focus > 0.0
    assert mobile_contrast(image, binary_focus) > 0.75


def test_numpy_motion_and_flicker_fallback(monkeypatch) -> None:
    previous = np.zeros((16, 16, 3), dtype=np.float32)
    current = np.full_like(previous, 0.25)
    monkeypatch.setattr(core, "cv2", None)

    assert np.isclose(core.motion_energy(previous, current), 0.25)
    assert np.isclose(core.flicker(previous, current), 0.25)


def test_evaluate_returns_curves_and_plan_finding_contract(tmp_path: Path) -> None:
    frames_dir = tmp_path / "frames"
    frames, focus, text = _sequence(frames_dir)
    ui = np.zeros(frames[0].shape[:2], dtype=np.float32)
    ui[38:, :] = 1.0

    report = evaluate(
        frames_dir,
        masks={"focus": focus, "text": text, "ui": ui},
        timeline={
            "fps": 2,
            "events": [{"id": "invisible_blast", "type": "explosion", "t_s": 0.5, "dur_s": 0.4}],
        },
        thresholds={
            "opening_motion_min": 1.0,
            "flicker_max": None,
            "dark_ratio_max": None,
            "mobile_contrast_min": None,
            "focus_visible_min": None,
            "focus_saliency_min": None,
            "ui_overlap_max": 0.1,
            "loop_seam_max": 0.001,
            "event_change_min": 1.0,
        },
    )

    assert set(report) == {"curves", "findings"}
    curves = report["curves"]
    for metric in (
        "motion_energy",
        "flicker",
        "saliency_peak",
        "focus_saliency",
        "oklab_histogram",
        "dark_ratio",
        "focus_visible",
        "focus_ui_overlap",
        "text_ui_overlap",
        "mobile_contrast",
    ):
        assert len(curves[metric]) == 4
    assert curves["text_ui_overlap"] == [1.0] * 4
    assert curves["loop_seam"] > 0.0

    required = {
        "time_range_s",
        "component",
        "finding",
        "severity",
        "evidence",
        "requires",
        "source",
    }
    assert report["findings"]
    assert all(set(finding) == required for finding in report["findings"])
    assert all(finding["source"] == "metric" for finding in report["findings"])
    assert all(finding["severity"] in {"media", "alta"} for finding in report["findings"])
    assert all("suggested_patch" not in finding for finding in report["findings"])
    assert any(finding["component"] == "text" for finding in report["findings"])
    assert any(finding["evidence"]["metric"] == "loop_seam" for finding in report["findings"])
    json.dumps(report, allow_nan=False)


def test_directory_masks_are_broadcast_or_naturally_sorted(tmp_path: Path) -> None:
    masks_dir = tmp_path / "masks"
    masks_dir.mkdir()
    np.save(masks_dir / "ui.npy", np.ones((5, 7), dtype=np.float32))
    for index in (0, 1, 2):
        np.save(masks_dir / f"focus_{index}.npy", np.full((5, 7), index / 2, dtype=np.float32))

    masks = core.load_masks(masks_dir, 3, (5, 7))
    assert len(masks["focus"]) == 3
    assert [float(item[0, 0]) for item in masks["focus"]] == [0.0, 0.5, 1.0]
    assert all(np.all(item == 1.0) for item in masks["ui"])


def test_input_validation(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    try:
        evaluate(empty)
    except ValueError as error:
        assert "no PNG frames" in str(error)
    else:  # pragma: no cover
        raise AssertionError("empty frame directories must be rejected")

    with np.testing.assert_raises_regex(ValueError, "unknown mask roles"):
        core.load_masks({"depth": np.zeros((3, 4))}, 1, (3, 4))
