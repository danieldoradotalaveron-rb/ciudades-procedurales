from __future__ import annotations

import json

import cv2
import numpy as np

from src.agent.new_scene import NewSceneError, create_scene

import pytest


def _keys(tmp_path):
    out = []
    for i in range(3):
        im = np.full((1920, 1080), 255, np.uint8)
        im[400:1500, 200 + 150 * i:500 + 150 * i] = 0
        cv2.imwrite(str(tmp_path / f"in{i}.png"), im)
        out.append(str(tmp_path / f"in{i}.png"))
    return out


def test_new_with_mood_applies_it_and_defaults_do_not_change(tmp_path):
    keys = _keys(tmp_path)
    plain = create_scene("plain", keys, "", latlon=(1.0, 2.0), scenes_root=tmp_path / "s")
    res = create_scene("sad", keys, "", latlon=(1.0, 2.0), mood="grey_vigil", scenes_root=tmp_path / "s")
    assert res["errors"] == [], res["errors"]
    s, p = res["scene"], plain["scene"]
    assert "rig" not in p["camera"] and "city_style" not in p and "planes" not in p
    assert s["camera"]["rig"]["use"] == "move" and s["planes"]["foreground"]["recipe"] == "fg_exodus_road"
    assert "looks/grey-dawn" in s["extends"] and s["city_style"]["damage"]["collapsed_share"] == 0.01
    assert any(e["id"].startswith("mood_") for e in s["timeline"])
    assert "mood" in (tmp_path / "s" / "sad" / "brief.md").read_text()
    assert [k for k in p if k not in ("timeline", "extends", "camera", "planes", "city_style", "atmosphere", "smoke")] \
        == [k for k in s if k not in ("timeline", "extends", "camera", "planes", "city_style", "atmosphere", "smoke", "weather")]


def test_new_with_unknown_mood_leaves_nothing(tmp_path):
    with pytest.raises(NewSceneError, match="grey_vigil"):
        create_scene("x", _keys(tmp_path), "", latlon=(1.0, 2.0), mood="nope", scenes_root=tmp_path / "s")
    assert not (tmp_path / "s" / "x").exists()


def test_cli_mood_list_write_and_idempotent(tmp_path, monkeypatch, capsys):
    from src.cli import main
    monkeypatch.setattr("src.core.scene.SCENES", tmp_path / "s", raising=False)
    create_scene("demo", _keys(tmp_path), "", latlon=(1.0, 2.0), scenes_root=tmp_path / "s")
    assert main(["mood", "--list"]) == 0
    out = capsys.readouterr().out
    assert "grey_vigil" in out and "salt_silence" in out
    assert main(["mood", "demo", "nope"]) == 2
    assert "available" in capsys.readouterr().out
    assert main(["mood", "demo", "ash_requiem", "--out", str(tmp_path / "p.json")]) == 0
    assert json.loads((tmp_path / "p.json").read_text())["camera"]["rig"]["use"] == "descend"
    assert main(["mood", "demo", "ash_requiem", "--write", "--seed", "3"]) == 0
    first = (tmp_path / "s" / "demo" / "scene.json").read_text()
    assert main(["mood", "demo", "ash_requiem", "--write", "--seed", "3"]) == 0
    assert "already applied" in capsys.readouterr().out
    assert (tmp_path / "s" / "demo" / "scene.json").read_text() == first
