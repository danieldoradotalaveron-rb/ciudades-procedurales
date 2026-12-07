"""Patches reproduce exactly the stage sets tests/test_stage_keys.py asserts (GPU-free, read-only on the scene)."""
from __future__ import annotations

import copy
import re
import time
from pathlib import Path
import json

import pytest

from src.agent import patch as P
from src.core.scene import paths

SLUG = "paris-after-collapse"


@pytest.fixture(scope="module")
def pp():
    return paths(SLUG)


@pytest.fixture(scope="module")
def raw(pp):
    return json.loads(pp.scene_json.read_text())


def _stages(raw, pp, patch):
    return set(P.plan_patch(raw, patch, pp)["stages"])


def test_look_patch(raw, pp):
    assert _stages(raw, pp, {"grading": {"saturation": 1.3}}) == {"post", "loops", "encode"}


def test_text_patch(raw, pp):
    assert _stages(raw, pp, {"text": {"out_s": 14.0}}) == {"loops", "encode"}


def test_delivery_patch(raw, pp):
    assert _stages(raw, pp, {"output": {"instagram": {"crf": 14}}}) == {"encode"}


def test_camera_patch(raw, pp):
    assert _stages(raw, pp, {"camera": {"height_m": 210.0}}) == {"render", "post", "loops", "audio", "encode"}


def test_timeline_patch_rerenders(raw, pp):
    tl = copy.deepcopy(raw["timeline"])
    tl[0]["amp"] = 0.9
    assert _stages(raw, pp, {"timeline": tl}) == {"render", "post", "loops", "audio", "encode"}


def test_noop_patch(raw, pp):
    assert P.plan_patch(raw, {"camera": {"height_m": raw["camera"]["height_m"]}}, pp)["stages"] == []


def test_estimate_defaults_and_manifest():
    cfg = {"output": {"frames": 100, "loops": 2}}
    d = P.estimate(["render", "loops", "encode"], cfg)
    assert d["render"] == {"frames": 100, "seconds": round(100 * P.DEFAULT_S_PER_FRAME["render"], 1), "source": "default"}
    assert d["loops"]["frames"] == 200 and d["encode"]["frames"] == 0
    m = {"stages": {"render": {"s_per_frame": 2.0}, "encode": {"seconds": 12.5}}}
    e = P.estimate(["render", "encode"], cfg, m)
    assert e["render"] == {"frames": 100, "seconds": 200.0, "source": "manifest"}
    assert e["encode"]["seconds"] == 12.5 and e["encode"]["source"] == "manifest"


def test_merge_patch_rfc7386():
    assert P.merge_patch({"a": {"b": 1, "c": 2}, "l": [1, 2]}, {"a": {"b": None, "d": 3}, "l": [9]}) == \
        {"a": {"c": 2, "d": 3}, "l": [9]}
    assert P.merge_patch({"a": 1}, 5) == 5


def _scene_dir(tmp_path, raw):
    (tmp_path / "scene.json").write_text(json.dumps(raw))
    return tmp_path


def test_apply_writes_and_notes_brief(tmp_path, raw):
    root = _scene_dir(tmp_path, raw)
    res = P.apply_raw(raw, {"text": {"out_s": 14.0}}, root, ["loops", "encode"])
    assert res["ok"]
    assert json.loads((root / "scene.json").read_text())["text"]["out_s"] == 14.0
    brief = (root / "brief.md").read_text()
    assert "out_s" in brief and "loops, encode" in brief


def test_apply_refuses_invalid_and_leaves_scene_untouched(tmp_path, raw):
    root = _scene_dir(tmp_path, raw)
    before = (root / "scene.json").read_text()
    res = P.apply_raw(raw, {"timeline": [{"id": "x", "type": "flash", "t_s": {"event": "nope"}}]}, root)
    assert not res["ok"] and res["errors"]
    assert (root / "scene.json").read_text() == before and not (root / "brief.md").exists()


def test_summarize_patch_groups_by_block():
    patch = {"layers": {"fire": {"enabled": True, "sources": [1, 2]}, "smoke": {"on": True}}, "camera": {"from": [1, 2, 3]},
             "text": {"old": None}}
    sm = P.summarize_patch(patch)
    assert sm["blocks"]["layers"]["keys"] == 3 and sm["blocks"]["layers"]["names"] == ["fire", "smoke"]
    assert sm["blocks"]["camera"]["keys"] == 1 and sm["blocks"]["text"]["deleted"] == 1
    assert sm["keys"] == 5 and sm["deleted"] == 1


def test_apply_notes_compact_summary_and_saves_full_patch(tmp_path, raw):
    root = _scene_dir(tmp_path, raw)
    big = {"text": {"out_s": 14.0}, "layers": {f"l{i}": {"a": list(range(50))} for i in range(40)}}
    big = {"text": big["text"]}
    res = P.apply_raw(raw, big, root, ["encode"], cmd="layout", skipped=[{"layer": "crowd", "reason": "no street"}])
    assert res["ok"]
    brief = (root / "brief.md").read_text()
    assert "```json" not in brief and len(brief.splitlines()) < 14
    assert "Command: layout" in brief and "Skipped crowd: no street" in brief and "text (1 key: out_s)" in brief
    f = Path(res["patch_file"])
    assert f.parent.name == "patches" and f.name.endswith("-layout.json") and re.match(r"\d{8}T\d{6}Z-layout", f.name)
    assert json.loads(f.read_text()) == big and f"patches/{f.name}" in brief
    again = P.write_patch_file(root, big, "layout", time.gmtime(0))
    assert again != P.write_patch_file(root, big, "layout", time.gmtime(0))  # never overwrites


# ----------------------------------------------------------------------------------------------- calibrated defaults
def _cfg450():
    return {"output": {"frames": 450, "loops": 3}}


def test_default_estimates_are_in_the_measured_order_of_magnitude():
    from src.agent.patch import estimate
    full = sum(e["seconds"] for e in estimate(["render", "post", "loops", "audio", "encode"], _cfg450()).values())
    assert 300 <= full <= 1000                      # measured: ~600 s for a full run (render ~65, post ~180, loops ~260)
    render = estimate(["render"], _cfg450())["render"]["seconds"]
    assert 45 <= render <= 200                      # measured 58-150 s for 450 frames with the GPU free


def test_look_change_is_cheaper_than_camera_change_and_both_ordered():
    from src.agent.patch import estimate
    look = sum(e["seconds"] for e in estimate(["post", "loops", "encode"], _cfg450()).values())
    text = sum(e["seconds"] for e in estimate(["loops", "encode"], _cfg450()).values())
    camera = sum(e["seconds"] for e in estimate(["render", "post", "loops", "audio", "encode"], _cfg450()).values())
    assert text < look < camera
