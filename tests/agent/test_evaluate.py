from __future__ import annotations

import json
import types

import numpy as np
import pytest
from PIL import Image

from src.agent import evaluate as ev

H, W, FPS = 96, 54, 30


def _frame(i, n, dead=(), seam=False):
    """A dark scene with a bright block that travels; frames in `dead` repeat the previous position."""
    pos = i
    for a, b in dead:
        if a <= i <= b:
            pos = a
    img = np.full((H, W, 3), 20, np.uint8)
    x = int(pos / n * (W - 12))
    img[30:60, x:x + 12] = 230
    if seam and i == n - 1:
        img[:] = 200
    return img


def _write(d, n=48, **kw):
    d.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        Image.fromarray(_frame(i, n, **kw)).save(d / f"f{i:04d}.png")
    return d


def test_requires_follow_the_stage_graph():
    assert ev.requires_for("camera", 10, 20) == ["render:10-20", "post", "loops", "encode"]
    assert ev.requires_for("grading", 10, 20) == ["post", "loops", "encode"]
    assert ev.requires_for("text", 3, 3) == ["loops", "encode"]
    assert ev.requires_for("timeline", 5, 5, audio=True) == ["render:5", "post", "loops", "encode", "audio"]


def test_ui_mask_rectangles_and_default_preset():
    m = ev.ui_mask("instagram_reels_mask", (200, 100))
    assert m.shape == (200, 100) and m[5, 50] and not m[100, 10] and m[190, 10]


def test_contiguous_frames_stops_at_gap(tmp_path):
    _write(tmp_path, 5)
    (tmp_path / "f0002.png").unlink()
    assert [p.name for p in ev.contiguous_frames(tmp_path)] == ["f0000.png", "f0001.png"]


def test_dead_stretch_seam_and_keys(tmp_path):
    n = 120
    d = _write(tmp_path / "post", n, dead=[(14, 100)], seam=True)
    key = np.zeros((H, W), bool)
    key[30:60, int(14 / 120 * (W - 12)):int(14 / 120 * (W - 12)) + 12] = True   # the block at frame 14
    focus = np.zeros((n, H, W), bool)
    text = np.zeros((H, W), bool)
    text[0:10] = True
    res = ev.evaluate_sequence(
        d, fps=FPS, events=[{"id": "boom", "type": "flash", "t_s": 1.0}],
        keys=[{"id": "k1", "t_s": 14 / FPS, "mask": key, "polarity": "void"}],
        focus=focus, text=text, ui=np.zeros((H, W), bool), eval_width=W)
    comps = {(f["component"], f["evidence"]["metric"]) for f in res["findings"]}
    assert ("camera", "motion") in comps and ("timeline", "dead_stretch") not in comps     # one finding per stretch
    assert ("loop", "loop_seam") in comps
    assert res["keys"][0]["id"] == "k1"
    seam = next(f for f in res["findings"] if f["evidence"]["metric"] == "loop_seam")
    assert seam["requires"] == [f"render:{n - 1},0", "post", "loops", "encode"]
    still = next(f for f in res["findings"] if f["evidence"]["metric"] == "motion")
    assert still["requires"][0].startswith("render:") and still["requires"][1:] == ["post", "loops", "encode"]
    assert res["findings"] == sorted(res["findings"], key=lambda f: (ev.SEVERITY_ORDER[f["severity"]],
                                                                   f["evidence"]["frames"][0], f["component"]))
    assert res["summary"]["findings"] == len(res["findings"])
    json.dumps(res)                                  # serialisable


def test_partial_sequence_skips_seam_and_far_keys(tmp_path):
    d = _write(tmp_path / "post", 30, seam=True)
    key = np.zeros((H, W), bool)
    res = ev.evaluate_sequence(d, fps=FPS, keys=[{"id": "far", "t_s": 9.0, "mask": key}], complete=False, eval_width=W)
    assert not any(f["evidence"]["metric"] == "loop_seam" for f in res["findings"])
    assert res["keys"] == [] and res["complete"] is False


def test_needs_two_contiguous_frames(tmp_path):
    _write(tmp_path / "post", 1)
    with pytest.raises(ValueError):
        ev.evaluate_sequence(tmp_path / "post")


def test_work_dir_kept_for_sheets(tmp_path):
    d = _write(tmp_path / "post", 12)
    res = ev.evaluate_sequence(d, fps=FPS, work_dir=tmp_path / "small", eval_width=W)
    assert len(list((tmp_path / "small").glob("f*.png"))) == 12 and res["frames_dir_small"]


def test_sheet_frames_prefers_keys_then_findings():
    res = {"frames": 100, "keys": [{"frame": 75}, {"frame": 10}],
           "findings": [{"evidence": {"frames": [40, 50]}}, {"evidence": {"frames": [10, 11]}}, {"evidence": {"frames": [200, 201]}}]}
    assert ev.sheet_frames(res) == [10, 40, 75]


def test_command_is_discovered_and_runs(monkeypatch, capsys):
    from src.agent.commands import discover, evaluate as cmd
    assert "evaluate" in [m.NAME for m in discover()] and cmd.NEEDS_SCENE
    fake = {"path": "evaluations/k.json", "summary": {"findings": 0, "by_severity": {"alta": 0, "media": 0, "baja": 0}},
            "findings": [], "sheets": {}, "scene": "s", "post_key": "k", "frames": 2, "keys": [], "notes": []}
    monkeypatch.setattr(ev, "evaluate_scene", lambda **kw: fake)
    args = types.SimpleNamespace(ui="", thresholds='{"flicker_max": 0.2}', no_sheets=True, json=True)
    assert cmd.run(args) == 0
    assert json.loads(capsys.readouterr().out)["path"] == "evaluations/k.json"


def _scene(tmp_path, monkeypatch, frames=24):
    """A scene folder in tmp_path (the Paris scene.json shrunk to a tiny film) with synthetic post frames."""
    import shutil
    from src.core import scene as scene_mod
    from src.core.common import load_config
    from src.pipeline.graph import stage_dirs, stage_keys
    root = tmp_path / "scenes"
    (root / "t").mkdir(parents=True)
    src = scene_mod.ROOT / "scenes" / "paris-after-collapse"
    cfg = json.loads((src / "scene.json").read_text())
    cfg["output"].update(frames=frames, loops=1)
    cfg["keys"] = [{"id": "k1", "t_s": 0.4, "image": "keys/k1.png"}]
    cfg.pop("evaluate", None)
    (root / "t" / "scene.json").write_text(json.dumps(cfg))
    shutil.copy(src / "translations.json", root / "t" / "translations.json")
    (root / "t" / "keys").mkdir()
    key = np.full((1920, 1080), 255, np.uint8)
    key[600:1200, 300:700] = 0
    Image.fromarray(key).save(root / "t" / "keys" / "k1.png")
    monkeypatch.setattr(scene_mod, "SCENES", root)
    monkeypatch.setenv("SCENE", "t")
    p = scene_mod.paths("t")
    keys = stage_keys(load_config(p.scene_json), p)
    post = stage_dirs(keys, p)["post"]
    post.mkdir(parents=True)
    for i in range(frames):
        im = np.full((1920, 1080, 3), 20, np.uint8)
        x = 40 + 30 * i
        im[600:1200, x:x + 300] = 230
        Image.fromarray(im).save(post / f"f{i:04d}.png")
    return p, keys


def test_evaluate_scene_writes_report_and_sheets(tmp_path, monkeypatch):
    p, keys = _scene(tmp_path, monkeypatch)
    res = ev.evaluate_scene("t")
    out = p.root / "evaluations" / f"{keys['post']}.json"
    assert out.exists() and json.loads(out.read_text())["post_key"] == keys["post"]
    assert res["frames"] == 24 and res["inputs"]["keys"] == 1 and res["keys"][0]["id"] == "k1"
    assert (p.root / res["sheets"]["silhouettes"]).exists()
    assert any("AOVs missing" in n for n in res["notes"])          # no render cache: the focus is skipped, said so
    assert "ab" not in res["sheets"]                                 # no previous version
    assert "findings" in ev.format_summary(res)


def test_previous_version_adds_the_ab_sheet(tmp_path, monkeypatch):
    p, keys = _scene(tmp_path, monkeypatch)
    old_post = dict(keys, post="oldpost0000")
    old_dir = p.renders / "post" / "oldpost0000"
    old_dir.mkdir(parents=True)
    for i in range(24):
        Image.fromarray(np.full((1920, 1080, 3), 60, np.uint8)).save(old_dir / f"f{i:04d}.png")
    (p.root / "versions" / "v001").mkdir(parents=True)
    (p.root / "versions" / "v001" / "version.json").write_text(json.dumps({"keys": old_post}))
    res = ev.evaluate_scene("t")
    assert res["ab_against"] == "v001" and (p.root / res["sheets"]["ab"]).exists()
    assert (p.root / res["compare"]["path"]).name.startswith("compare_v001_") and "no evaluation" in " ".join(res["compare"]["notes"])


def test_partial_post_frames_are_evaluated_and_flagged(tmp_path, monkeypatch):
    p, keys = _scene(tmp_path, monkeypatch)
    from src.pipeline.graph import stage_dirs
    d = stage_dirs(keys, p)["post"]
    for i in range(10, 24):
        (d / f"f{i:04d}.png").unlink()
    res = ev.evaluate_scene("t")
    assert res["frames"] == 10 and any("partial" in n for n in res["notes"]) and not res["complete"]


def test_gappy_post_frames_switch_to_keys_only_mode(tmp_path, monkeypatch):
    p, keys = _scene(tmp_path, monkeypatch)
    post = p.renders / "post" / keys["post"]
    for i in range(24):
        if not 8 <= i <= 14:                      # keep only the frames around the key at 0.4 s (frame 12)
            (post / f"f{i:04d}.png").unlink()
    res = ev.evaluate_scene("t")
    assert res["mode"] == "keys_only" and res["partial"] and res["keys"][0]["id"] == "k1"
    assert (p.root / "evaluations" / f"{keys['post']}_keys.json").exists()
    assert all("suggestion" in f for f in res["findings"])
    assert ev.evaluate_scene("t", keys_only=True)["mode"] == "keys_only"
    frames, spec = ev.keys_only_frames("t", stride=3)
    assert 12 in frames and spec


# ----------------------------------------------------------------------------- C10 distinction
def _entry(name, base, cfg):
    from src.metrics import distinction as dn
    return {"name": name, "descriptor": dn.descriptor(base, cfg)}


def test_distinction_noop_without_other_scene(tmp_path, monkeypatch):
    p, keys = _scene(tmp_path, monkeypatch)
    res = ev.evaluate_scene("t")
    assert "distinction" not in res and not any(f["component"] == "distinction" for f in res["findings"])
    res2 = ev.evaluate_scene("t", distinction=True)
    assert res2["distinction"]["compared"] == 0 and "skipped" in res2["distinction"]
    assert ev.evaluate_scene("t", distinction=False, distinction_index=[_entry("x", None, {})]).get("distinction") is None


def test_distinction_finding_from_fake_index(tmp_path, monkeypatch):
    p, keys = _scene(tmp_path, monkeypatch)
    from src.core.common import load_config
    cfg = load_config(p.scene_json)
    twin = _entry("twin", [np.asarray(Image.open(f)) for f in sorted((p.renders / "post" / keys["post"]).glob("*.png"))[::6]], cfg)
    res = ev.evaluate_scene("t", distinction_index=[twin, _entry("t", None, cfg)])      # own entry is ignored
    sec = res["distinction"]
    assert sec["compared"] == 1 and sec["nearest"][0]["name"] == "twin" and sec["findings"] == 1
    f = [x for x in res["findings"] if x["component"] == "distinction"]
    assert len(f) == 1 and f[0]["severity"] in ("media", "baja") and f[0]["time_range_s"] is None
    assert res["summary"]["findings"] == len(res["findings"])
    assert "whole distinction" in ev.format_summary(res, top=30)
    far = _entry("far", [np.full((60, 40, 3), 200, np.uint8)], {"layers": ["rave"], "extends": ["looks/dawn"]})
    res = ev.evaluate_scene("t", distinction_index=[far])
    assert res["distinction"]["findings"] == 0 and not any(x["component"] == "distinction" for x in res["findings"])


def test_distinction_failure_does_not_break_evaluation(tmp_path, monkeypatch):
    p, keys = _scene(tmp_path, monkeypatch)
    res = ev.evaluate_scene("t", distinction_index=[{"name": "bad", "descriptor": {"frames": {"colour": 1}}}])
    assert "distinction" not in res and any("distinction: skipped" in n for n in res["notes"])
