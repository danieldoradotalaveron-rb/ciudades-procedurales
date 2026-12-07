import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.studio import rounds as R
from src.studio import scenes as S
from src.studio.app import create_app
from src.studio.jobs import JobQueue
from src.studio.rounds import look
from src.studio.state import SceneState, StudioError

REPO = Path(__file__).resolve().parents[2]


def test_blend_keeps_ints_and_lerps_lists():
    a = {"g": {"exposure": 1.0, "px": 2, "tint": [0.0, 0.5, 1.0], "name": "a"}}
    b = {"g": {"exposure": 2.0, "px": 4, "tint": [1.0, 0.5, 0.0], "name": "b"}}
    m = R.blend(a, b, 0.5)["g"]
    assert m == {"exposure": 1.5, "px": 3, "tint": [0.5, 0.5, 0.5], "name": "a"}


def test_jitter_is_seeded_bounded_and_leaves_ints():
    patch = {"grading": {"saturation": 0.8, "warm_bias": -0.12, "chromatic_px": 1, "tint": [0.2, 0.4, 1.0], "on": True}}
    one = R.jitter(patch, np.random.default_rng(3), 0.2)
    two = R.jitter(patch, np.random.default_rng(3), 0.2)
    assert one == two != patch
    g = one["grading"]
    assert g["chromatic_px"] == 1 and g["on"] is True and g["saturation"] >= 0 and g["warm_bias"] <= 0
    assert all(0 <= x <= 1 for x in g["tint"])


def test_farthest_point_spreads_and_avoids_the_anchor():
    feats = np.array([[0, 0], [0.1, 0], [10, 0], [10.1, 0], [0, 10], [5, 5]], dtype=float)
    pick = R.farthest_point(feats, 3, anchor=np.array([0.0, 0.0]))
    assert len(set(pick)) == 3 and 0 not in pick and 1 not in pick       # nothing that equals the current state
    assert (2 in pick or 3 in pick) and (4 in pick or 5 in pick)


def test_real_look_presets_are_candidates():
    ps = look.preset_looks(REPO)
    assert len(ps) >= 8 and all("grading" in p["patch"] for p in ps)
    assert len({R.patch_hash(p["patch"]) for p in ps}) == len(ps)


# ------------------------------------------------------------------ a whole round with fake thumbnails
def fake_task(task):
    slug, aov_dir, frames, patch, outs = task
    seed = int(R.patch_hash(patch), 16) % 255 if patch else 0
    res = []
    for f, out in zip(frames, outs):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        img = np.full((48, 27, 3), seed, np.uint8)
        img[:, : seed % 27] = 255 - seed
        cv2.imwrite(str(out), img)
        res.append((str(out), 0.01))
    return res


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "scenes"
    d = root / "demo"
    (d / "renders" / "aov" / "k1").mkdir(parents=True)
    for f in (0, 10, 20, 30):
        (d / "renders" / "aov" / "k1" / f"f{f:04d}.npz").write_bytes(b"x")
    (d / "scene.json").write_text(json.dumps({"version": 2, "output": {"frames": 40, "fps": 10}, "grading": {"exposure": 1.0}}))
    (d / "manifest.json").write_text(json.dumps({"stages": {"render": {"key": "k1", "path": "renders/aov/k1"}}}))
    info = {"output": {"frames": 40, "fps": 10}, "keys": [{"id": "k1", "frame": 10}, {"id": "k2", "frame": 30}], "events": []}
    plan = lambda slug, patch: {"stages": ["post", "loops", "encode"], "frames": 80, "seconds": 90.0}
    ctx = {"st": SceneState(root, "demo"), "scenes_root": root, "root": REPO, "info": info, "plan_fn": plan}
    return root, ctx


def test_pick_frames_uses_keys_that_are_in_the_cache(world):
    root, ctx = world
    assert look.pick_frames(ctx["info"], root / "demo/renders/aov/k1", 40) == [10, 30]


def test_start_round_gives_five_distinct_proposals_with_cost_and_origin(world):
    _, ctx = world
    r = look.propose(ctx, "start", seed=1, task_fn=fake_task, pool_factory="inline")
    assert len(r["proposals"]) == 5 and len({p["id"] for p in r["proposals"]}) == 5
    p = r["proposals"][0]
    assert p["by"]["kind"] == "code" and p["cost"]["stages"] == ["post", "loops", "encode"] and len(p["thumbs"]) == 2
    assert (ctx["st"].root / p["thumbs"][0]).exists()
    assert R.load_round(ctx["st"], r["id"])["proposals"][0]["patch"] == p["patch"]


def test_other_batch_never_repeats_what_was_shown_and_more_like_stays_near(world):
    _, ctx = world
    r1 = look.propose(ctx, "start", seed=1, task_fn=fake_task, pool_factory="inline")
    r2 = look.propose(ctx, "other", seed=2, task_fn=fake_task, pool_factory="inline")
    shown = {R.patch_hash(p["patch"]) for p in r1["proposals"]}
    assert not shown & {R.patch_hash(p["patch"]) for p in r2["proposals"]}
    r3 = look.propose(ctx, "more_like", of=r1["id"], n=2, seed=3, task_fn=fake_task, pool_factory="inline")
    ref = r1["proposals"][1]["patch"]
    assert all(R.patch_distance(ref, p["patch"]) < 0.25 for p in r3["proposals"])
    r4 = look.propose(ctx, "mix", of=r1["id"], mix=(1, 2), seed=4, task_fn=fake_task, pool_factory="inline")
    assert len(r4["proposals"]) == 5 and r4["parent"]["mix"] == [1, 2]


def test_round_is_deterministic_for_a_seed(world):
    _, ctx = world
    c1 = look.derived_looks(look.preset_looks(REPO), 6, 7)
    c2 = look.derived_looks(look.preset_looks(REPO), 6, 7)
    assert c1 == c2


def test_no_aov_cache_is_a_clear_error(world):
    root, ctx = world
    (root / "demo" / "manifest.json").write_text("{}")
    with pytest.raises(StudioError, match="AOV cache"):
        look.propose(ctx, "start", task_fn=fake_task, pool_factory="inline")


def test_text_round_with_a_fake_model_previews_a_look_only_patch(world):
    _, ctx = world
    fake = lambda slug, request, raw: {"patch": {"grading": {"exposure": 0.5}},
                                       "by": {"kind": "model", "model": "qwen3.5:9b", "latency_ms": 900, "tokens": 300}}
    r = look.text_round(ctx, "más oscuro", text_fn=fake, task_fn=fake_task, pool_factory="inline")
    p = r["proposals"][0]
    assert p["by"]["model"] == "qwen3.5:9b" and not p["needs_render"] and len(p["thumbs"]) == 2
    far = lambda slug, patch: {"stages": ["render", "post"], "frames": 900, "seconds": 400.0}
    ctx2 = {**ctx, "plan_fn": far}
    r2 = look.text_round(ctx2, "mueve la cámara", text_fn=fake, task_fn=fake_task, pool_factory="inline")
    assert r2["proposals"][0]["needs_render"] and r2["proposals"][0]["thumbs"] == []


def test_without_a_local_model_text_says_so():
    from src.studio import agents

    class Down:
        def run(self, *a, **k):
            raise ConnectionError("ollama is not running")
    with pytest.raises(agents.ModelUnavailable):
        agents.text_to_patch("demo", "más oscuro", {}, router=Down())


# ------------------------------------------------------------------ choosing and forking through the API
def test_choose_commits_a_node_and_read_only_scenes_are_refused(world):
    root, ctx = world
    r = look.propose(ctx, "start", seed=1, task_fn=fake_task, pool_factory="inline")
    q = JobQueue(root, lease_fn=False)
    c = TestClient(create_app(root, queue=q))
    import src.agent.patch as P
    orig = P.apply_patch
    P.apply_patch = lambda slug, patch: (lambda raw: (Path(root / slug / "scene.json").write_text(
        json.dumps(P.merge_patch(raw, patch))), {"ok": True})[1])(json.loads((root / slug / "scene.json").read_text()))
    try:
        import src.core.scene as cs
        cs_set, cs.set_scene = cs.set_scene, lambda slug: None
        resp = c.post(f"/api/scenes/demo/rounds/{r['id']}/choose", json={"n": 2})
        assert resp.status_code == 200, resp.text
        node = resp.json()
        assert node["stage"] == "look" and node["round"] == r["id"] and node["proposal"] == 2
        assert json.loads((root / "demo/scene.json").read_text())["grading"] != {"exposure": 1.0}
        tree = c.get("/api/scenes/demo/tree").json()
        assert tree["head"] == node["id"]
        assert c.post(f"/api/scenes/demo/rounds/{r['id']}/choose", json={"n": 9}).status_code == 404
    finally:
        P.apply_patch = orig
        cs.set_scene = cs_set
        q.close()


def test_fork_shares_caches_and_never_writes_the_original(tmp_path):
    root = tmp_path / "scenes"
    src = root / "paris-after-collapse"
    (src / "renders" / "aov").mkdir(parents=True)
    (src / "data").mkdir()
    (src / "scene.json").write_text("{}")
    name = S.fork(root, "paris-after-collapse")
    assert name == "paris-after-collapse-studio" and (root / name / "renders").is_symlink()
    assert S.fork(root, "paris-after-collapse") == "paris-after-collapse-studio-2"
    (root / name / "scene.json").write_text('{"x": 1}')
    assert (src / "scene.json").read_text() == "{}"
    st = SceneState(root, "paris-after-collapse")
    with pytest.raises(StudioError):
        st.commit("look", "t", {"a": 1}, apply_fn=lambda *a: None)
