import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.studio import taste_bridge as T
from src.studio.app import create_app
from src.studio.jobs import JobQueue
from src.studio.rounds import engine, look, planes, timeline
from tests.studio.test_studio_rounds import fake_task
from tests.studio.test_studio_stages import scene  # noqa: F401  (the fixture)


def test_patch_features_use_the_memorys_vocabulary():
    f = T.patch_features({"grading": {"saturation": 0.4, "contrast": 1.4}})
    assert "param:grading.saturation=low" in f and "param:grading.contrast=high" in f
    assert not any(x.startswith(("render:", "pace:")) for x in f)             # defaults of the null intent are not features


def test_without_memory_selection_is_the_thumbnail_spread():
    feats = np.eye(8, dtype=np.float32)
    cands = [{"features": [f"look:{i}"]} for i in range(8)]
    pick, biased = T.pick(cands, feats, None, 5, 1, "aesthetic")
    assert len(set(pick)) == 5 and biased is False


def test_choosing_teaches_and_the_next_round_is_biased(scene, tmp_path, monkeypatch):
    ctx, plan = scene
    # a timeline round: every proposal carries the events it adds as features
    import src.studio.rounds.timeline as tl
    monkeypatch.setattr(tl, "_valid", lambda raw, patch, root: True)
    r = engine.propose(ctx, tl, "start", seed=2, plan_fn=plan)
    assert r["axis"] == "narrative" and r["taste"] is False
    assert all(p["features"] and all(f.startswith("event:") for f in p["features"]) for p in r["proposals"])
    liked = r["proposals"][0]["features"][0]
    for _ in range(4):                                   # the user keeps choosing proposals with that event
        pick = next((i for i, p in enumerate(r["proposals"], 1) if liked in p["features"]), 1)
        T.record_choice(r, pick)
    mem = T.memory()
    assert mem.choices == 4 and mem.weight(liked) > 0.5
    r2 = engine.propose(ctx, tl, "other", seed=3, plan_fn=plan)
    assert r2["taste"] is True                           # the memory has learnt something: selection is biased
    assert len(r2["proposals"]) >= 1


def test_only_the_rounds_axis_learns(scene):
    ctx, plan = scene
    rnd = {"id": "r0001", "axis": "structural", "proposals": [{"features": ["look:a", "plane:x"]}, {"features": ["look:b", "plane:y"]}]}
    assert T.record_choice(rnd, 1)
    counts = T.memory().counts
    assert "plane:x" in counts and "look:a" not in counts


def test_taste_endpoints_show_forget_disable_and_pin(tmp_path):
    root = tmp_path / "scenes"
    root.mkdir()
    q = JobQueue(tmp_path, lease_fn=False)
    c = TestClient(create_app(root, queue=q))
    rnd = {"id": "r0001", "axis": None, "proposals": [{"features": ["look:a"]}, {"features": ["look:b"]}]}
    for _ in range(3):
        T.record_choice(rnd, 1)
    t = c.get("/api/taste").json()
    assert t["choices"] == 3 and "look:a" in t["markdown"] or t["likes"]
    assert c.post("/api/taste/weight", json={"feature": "look:b", "weight": 0.9}).status_code == 200
    assert c.post("/api/taste/forget", json={"prefix": "look:"}).json()["forgotten"] == 2
    assert c.post("/api/taste/enabled", json={"enabled": False}).json() == {"enabled": False}
    assert T.record_choice(rnd, 1) is False               # disabled: nothing is learnt
    assert c.post("/api/taste/forget").json()["forgotten"] == 0
    q.close()


def test_look_round_records_its_features_and_axis(scene):
    ctx, plan = scene
    ctx["task_fn"], ctx["pool_factory"] = fake_task, "inline"
    r = look.propose(ctx, "start", seed=1, task_fn=fake_task, pool_factory="inline", plan_fn=plan, axis="aesthetic")
    assert r["axis"] == "aesthetic" and all(any(f.startswith("look:") for f in p["features"]) for p in r["proposals"])
