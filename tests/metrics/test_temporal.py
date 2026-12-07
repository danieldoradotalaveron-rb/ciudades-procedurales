from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from src.metrics.temporal import dead_stretches, event_perception, hook
from src.metrics.__main__ import main

FPS = 30
H, W = 114, 64


def _textured(shift: int, level: float = 0.4) -> np.ndarray:
    x = np.arange(W)[None, :] + shift
    y = np.arange(H)[:, None]
    base = 0.5 + 0.5 * np.sin(x * 0.7) * np.cos(y * 0.5)
    return np.repeat((base * level)[..., None], 3, axis=2).astype(np.float32)


def _moving(n: int, start: int = 0) -> list[np.ndarray]:
    return [_textured((start + i) * 2) for i in range(n)]


def _flat(n: int, value: float = 0.2) -> list[np.ndarray]:
    return [np.full((H, W, 3), value, dtype=np.float32) for _ in range(n)]


def test_flash_is_perceived_and_quiet_event_is_not() -> None:
    frames = _flat(90)
    for i in range(45, 90):
        frames[i] = np.full((H, W, 3), 0.8, dtype=np.float32)
    res = event_perception(frames, FPS, [{"id": "flash", "t_s": 1.5}, {"id": "quiet", "t_s": 0.9}])
    assert res[0]["perceived"] and res[0]["luma_delta"] > 0.5
    assert not res[1]["perceived"]
    assert res[1]["luma_delta"] == 0.0


def test_static_opening_is_flagged_and_moving_is_not() -> None:
    static = _flat(60) 
    assert hook(static, FPS)["findings"]
    moving = _moving(60)
    result = hook(moving, FPS)
    assert not result["findings"]
    assert result["motion"] > 0


def test_dead_stretch_in_the_middle() -> None:
    frames = _moving(30) + _flat(60, 0.3) + _moving(30)
    stretches = dead_stretches(frames, FPS, min_s=1.5)
    assert len(stretches) == 1
    t0, t1 = stretches[0]
    assert 0.9 <= t0 <= 1.2 and 2.9 <= t1 <= 3.2
    assert dead_stretches(_moving(60), FPS) == []


def test_cli_temporal(tmp_path: Path, capsys) -> None:
    frames = _flat(30)
    for i, frame in enumerate(frames):
        Image.fromarray((frame * 255).astype(np.uint8), "RGB").save(tmp_path / f"{i:03d}.png")
    ev = tmp_path / "events.json"
    ev.write_text(json.dumps([{"id": "e", "t_s": 0.5}]), encoding="utf-8")
    assert main(["temporal", str(tmp_path), "--fps", "30", "--events", str(ev)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["events"][0]["perceived"] is False
    assert report["findings"]


def test_one_frame_flash_is_perceived_by_its_peak() -> None:
    frames = _flat(90)
    frames[45] = np.full((H, W, 3), 0.4, dtype=np.float32)       # a single bright frame: the 0.5 s mean barely moves
    res = event_perception(frames, FPS, [{"id": "flash", "t_s": 1.5, "dur_s": 0.2}])
    assert res[0]["perceived"] and res[0]["luma_peak"] >= 0.19 and res[0]["luma_delta"] < 0.03
