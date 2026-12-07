from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from src.metrics.__main__ import main


def test_cli_writes_json_report(tmp_path: Path) -> None:
    frames = tmp_path / "frames"
    frames.mkdir()
    for index, value in enumerate((0, 40, 0)):
        rgb = np.full((12, 16, 3), value, dtype=np.uint8)
        Image.fromarray(rgb, "RGB").save(frames / f"{index}.png")

    timeline = tmp_path / "timeline.json"
    timeline.write_text(json.dumps({"fps": 12}), encoding="utf-8")
    thresholds = tmp_path / "thresholds.json"
    thresholds.write_text(
        json.dumps(
            {
                "flicker_max": None,
                "dark_ratio_max": None,
                "mobile_contrast_min": None,
                "opening_motion_min": None,
                "loop_seam_max": None,
                "event_change_min": None,
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "nested" / "report.json"

    assert main([str(frames), "--timeline", str(timeline), "--thresholds", str(thresholds), "--out", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert set(report) == {"curves", "findings"}
    assert np.allclose(report["curves"]["time_s"], [0.0, 1 / 12, 1 / 6], atol=1e-6)
