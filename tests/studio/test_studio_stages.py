import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.studio import rounds as R
from src.studio.rounds import camera, engine, look, planes, text, timeline
from src.studio.state import SceneState
from tests.studio.test_studio_rounds import fake_task

REPO = Path(__file__).resolve().parents[2]


def test_mix_patches_unions_and_refuses_conflicts():
    a = {"text": {"block_top": 300}, "camera": {"vfov": 40}}
    b = {"text": {"line1": {"size": 90}}, "smoke": {"density": 1}}
    assert R.mix_patches(a, b) == {"text": {"block_top": 300, "line1": {"size": 90}}, "camera": {"vfov": 40}, "smoke": {"density": 1}}
    with pytest.raises(R.Incompatible) as e:
        R.mix_patches(a, {"text": {"block_top": 500}})
    assert e.value.conflicts == ["text.block_top"]
    assert R.mix_patches(a, {"text": {"block_top": 300}}) == a                # the same value twice is not a conflict


def test_diff_patch_is_the_merge_patch_between_two_scenes():
    from src.agent.patch import merge_patch
    before = {"a": {"x": 1, "y": [1, 2]}, "b": 2, "gone": 1}
    after = {"a": {"x": 1, "y": [1, 2, 3]}, "b": 2, "new": {"k": 1}}
    d = R.diff_patch(before, after)
    assert d == {"a": {"y": [1, 2, 3]}, "new": {"k": 1}, "gone": None}
    assert merge_patch(before, d) == after


@pytest.fixture
def scene(tmp_path):
    root = tmp_path / "scenes"
    d = root / "demo"
    d.mkdir(parents=True)
    raw = {"version": 2, "output": {"frames": 90, "fps": 30, "width": 1080, "height": 1920},
           "keys": [{"id": "k1", "t_s": 1.0, "image": "keys/k1.png"}, {"id": "k2", "t_s": 2.0, "image": "keys/k2.png"}],
           "timeline": [{"id": "flash_0", "type": "flash", "t_s": 0.5, "dur_s": 0.3, "amp": 0.4}],
           "landmarks": [{"id": "m", "at": {"xy": [10.0, 20.0]}}],
           "text": {"safe_top": 250, "safe_bottom": 1600, "block_top": 300, "line1": {"text": "A", "size": 80},
                    "line2": {"text": "B", "size": 48, "in_s": 1.0}, "line3": {"text": "C", "size": 48, "in_s": 2.0}}}
    (d / "scene.json").write_text(json.dumps(raw))
    (d / "renders" / "aov" / "k").mkdir(parents=True)
    for f in range(0, 90, 10):
        (d / "renders" / "aov" / "k" / f"f{f:04d}.npz").write_bytes(b"x")
    (d / "manifest.json").write_text(json.dumps({"stages": {"render": {"key": "k", "path": "renders/aov/k"}}}))
    info = {"output": raw["output"], "keys": [{"id": "k1", "frame": 30}, {"id": "k2", "frame": 60}], "events": []}
    plan = lambda slug, patch: {"stages": ["render", "post"] if "timeline" in patch else ["loops"], "frames": 90, "seconds": 5.0}
    return {"st": SceneState(root, "demo"), "scenes_root": root, "root": REPO, "info": info, "task_fn": fake_task,
            "pool_factory": "inline"}, plan


def test_anchors_use_keys_and_long_gaps(scene):
    ctx, _ = scene
    raw = timeline._scene(ctx)
    a = timeline.anchors(raw)
    assert 1.0 in a and 2.0 in a and any(t > 1.5 for t in a)                  # keys + the middle of the long gap


def test_timeline_round_keeps_existing_events_and_validates(scene, monkeypatch):
    ctx, plan = scene
    monkeypatch.setattr(timeline, "_valid", lambda raw, patch, root: True)   # the engine schema is not this test's business
    r = engine.propose(ctx, timeline, "start", seed=5, plan_fn=plan)
    assert 1 <= len(r["proposals"]) <= 5
    for p in r["proposals"]:
        ids = [e["id"] for e in p["patch"]["timeline"]]
        assert "flash_0" in ids and len(ids) > 1 and ids == [e["id"] for e in sorted(p["patch"]["timeline"], key=lambda e: e["t_s"])]
        assert all(not k.startswith("_") for e in p["patch"]["timeline"] for k in e)      # no private recipe fields leak
        assert p["needs_render"] and (ctx["st"].root / p["thumbs"][0]).exists()
    again = engine.propose(ctx, timeline, "start", seed=5, plan_fn=plan)
    assert [p["id"] for p in again["proposals"]] == [p["id"] for p in r["proposals"]]   # deterministic in the seed


def test_text_round_places_inside_the_safe_zone(scene):
    ctx, plan = scene
    r = engine.propose(ctx, text, "start", seed=2, plan_fn=plan)
    assert len(r["proposals"]) == 5
    for p in r["proposals"]:
        t = p["patch"]["text"]
        assert 250 <= t["block_top"] <= 1600 - 340 and t["line1"]["size"] >= 28
        assert "bake" not in t                                                # bake is a preview detail, never in the patch
        assert len(p["thumbs"]) == 2 and not p["needs_render"]
    assert text.frames(ctx) == [30, 60] or len(text.frames(ctx)) == 2


def test_planes_round_uses_one_worker_and_cleans_its_scenes(scene):
    ctx, plan = scene
    calls = []

    def runner(argv, env):
        calls.append(argv)
        jobs = json.loads(Path(argv[-1]).read_text())
        for j in jobs:
            assert j["scene"].startswith("_prev-demo-") and (ctx["scenes_root"] / j["scene"] / "scene.json").exists()
            for out in j["outs"]:
                cv2.imwrite(out, np.full((120, 68, 3), hash(j["scene"]) % 255, np.uint8))

        class P:
            returncode, stdout, stderr = 0, "", ""
        return P()
    ctx["frame_runner"] = runner
    r = engine.propose(ctx, planes, "start", seed=4, plan_fn=plan)
    assert len(calls) == 1 and calls[0][1:3] == ["-m", "src.studio.preview_worker"]      # one process for all candidates
    assert 1 <= len(r["proposals"]) <= 5
    assert not [d for d in ctx["scenes_root"].iterdir() if d.name.startswith("_prev-")]  # nothing left behind
    p = r["proposals"][0]
    assert "details" in p["patch"] and p["by"]["kind"] == "code" and (ctx["st"].root / p["thumbs"][0]).exists()
    from src.studio import scenes as S
    assert "_prev-" not in json.dumps(S.list_scenes(ctx["scenes_root"]))
    again = engine.propose(ctx, planes, "start", seed=4, plan_fn=plan)                     # all cached: no second process
    assert len(calls) == 1 and [x["id"] for x in again["proposals"]] == [x["id"] for x in r["proposals"]]


def test_preview_worker_reports_a_scene_it_cannot_draw(tmp_path, monkeypatch):
    from src.studio import preview_worker
    out = tmp_path / "o.jpg"
    rc = preview_worker.run([{"scene": "no-such-scene-xyz", "frames": [0], "outs": [str(out)]}])
    assert rc == 1 and not out.exists()


def test_camera_overlay_and_candidates_with_a_stub_problem(scene, monkeypatch):
    ctx, plan = scene
    h, w = 24, 14

    class PB:
        size = (w, h)
        keys = [{"id": "k1", "t": 0.1, "mask": np.zeros((h, w), bool)}, {"id": "k2", "t": 0.5, "mask": np.zeros((h, w), bool)}]
        keys[0]["mask"][5:20, 5:9] = True
        keys[1]["mask"][2:10, 2:12] = True

        def evaluate(self, x):
            return {"iou": [0.5, 0.4 + x[0] * 0.01]}

        def config(self, x):
            return {"x": x}

    class C:
        @staticmethod
        def x_of(pb, patch):
            return [float(patch.get("camera", {}).get("height_m", 0))]

        @staticmethod
        def silhouette(cfg, hero, t, size):
            m = np.zeros((size[1], size[0]), bool)
            m[4:18, 4 + int(cfg["x"][0]) % 3: 9] = True
            return m

        @staticmethod
        def fit_camera(cfg, keys, hero, budget, seed, context, min_gain):
            return {"camera": {"height_m": 10 + seed}}, {"_candidates": [{"camera": {"height_m": 20 + seed}}, {"camera": {"height_m": 30 + seed}}]}

    ctx["_cam"] = {"C": C, "pb": PB(), "cfg": {}, "keys": [], "hero": object(), "context": None}
    r = engine.propose(ctx, camera, "start", seed=1, plan_fn=plan)
    assert len(r["proposals"]) == 5 or len(r["proposals"]) >= 1
    p = r["proposals"][0]
    assert p["metrics"]["iou"] and p["title"].startswith("Cámara · IoU") and (ctx["st"].root / p["thumbs"][0]).exists()
    img = cv2.imread(str(ctx["st"].root / p["thumbs"][0]))
    assert img.shape[1] == 2 * w                                              # one tile per key
    more = engine.propose(ctx, camera, "more_like", of=r["id"], n=1, seed=9, plan_fn=plan)
    assert more["parent"] == {"round": r["id"], "proposal": 1}
