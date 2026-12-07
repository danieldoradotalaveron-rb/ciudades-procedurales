import json
import sys
import time

import pytest

from src.studio.jobs import JobQueue
from src.studio.state import SceneState, StudioError


@pytest.fixture
def scene(tmp_path):
    root = tmp_path / "scenes" / "demo"
    root.mkdir(parents=True)
    (root / "scene.json").write_text(json.dumps({"version": 2, "look": {"a": 1}}))
    return tmp_path / "scenes", SceneState(tmp_path / "scenes", "demo")


def fake_apply(root):
    def apply(slug, patch):
        p = root / slug / "scene.json"
        raw = json.loads(p.read_text())
        raw.update(patch)
        p.write_text(json.dumps(raw))
    return apply


def test_tree_commit_checkout_branch(scene):
    root, st = scene
    ap = fake_apply(root)
    a = st.commit("look", "dark", {"look": {"a": 2}}, apply_fn=ap)
    b = st.commit("look", "warm", {"look": {"a": 3}}, apply_fn=ap)
    assert b["parent"] == a["id"] and st.head() == b["id"]
    st.checkout(a["id"], validate_fn=lambda raw, r: [])
    assert json.loads((st.root / "scene.json").read_text())["look"] == {"a": 2}
    c = st.commit("look", "cold", {"look": {"a": 4}}, apply_fn=ap)          # a branch off a, b stays
    assert c["parent"] == a["id"]
    assert {n["id"] for n in st.tree()["nodes"]} == {a["id"], b["id"], c["id"]}
    # reopening reads the same tree
    assert SceneState(root, "demo").head() == c["id"]


def test_checkout_refuses_invalid_snapshot(scene):
    root, st = scene
    n = st.commit("look", "x", {"look": {"a": 2}}, apply_fn=fake_apply(root))
    with pytest.raises(StudioError):
        st.checkout(n["id"], validate_fn=lambda raw, r: ["bad"])


def test_read_only_scene_is_never_written(tmp_path):
    (tmp_path / "paris-after-collapse").mkdir()
    st = SceneState(tmp_path, "paris-after-collapse")
    with pytest.raises(StudioError):
        st.commit("look", "x", {"a": 1}, apply_fn=lambda *a: None)


def test_questions_roundtrip_and_torn_line(scene):
    _, st = scene
    q = st.ask("¿Menos humo?", [{"id": "a", "label": "menos humo"}, {"id": "b", "label": "mover cámara", "recommended": True}])
    assert [x["status"] for x in st.questions()] == ["open"]
    st.answer(q["id"], "b")
    (st.dir / "questions.jsonl").open("a").write('{"id": "q9", "tor')           # crash mid-write
    qs = st.questions()
    assert qs[0]["status"] == "answered" and qs[0]["answer"] == "b" and qs[0]["question"] == "¿Menos humo?"
    with pytest.raises(StudioError):
        st.answer("nope", "a")


def py(code):
    return [sys.executable, "-c", code]


def test_job_runs_parses_progress_and_persists(tmp_path):
    done = []
    q = JobQueue(tmp_path, on_finish=done.append, lease_fn=False)
    j = q.submit("post", lane="cpu", argv=py("print('[post] 5/10', flush=True)"))
    q.wait(j.id)
    assert j.status == "done" and j.progress == 1.0 and "[post] 5/10" in j.log and done and done[0].id == j.id
    bad = q.submit("post", lane="cpu", argv=py("import sys; sys.exit(3)"))
    q.wait(bad.id)
    assert bad.status == "failed" and bad.returncode == 3
    q.close()


def test_cancel_kills_running_job_and_skips_queued(tmp_path):
    q = JobQueue(tmp_path, lease_fn=False)
    j = q.submit("playblast", lane="gpu", argv=py("import time; print('go', flush=True); time.sleep(60)"))
    k = q.submit("frame", lane="gpu", argv=py("print(1)"))                      # waits behind j in the GPU lane
    while j.status != "running":
        time.sleep(0.01)
    q.cancel(k.id)
    q.cancel(j.id)
    q.wait(j.id, 10)
    assert j.status == "cancelled" and k.status == "cancelled"
    q.close()


def test_gpu_lane_holds_lease_except_render(tmp_path):
    taken = []

    class L:
        def release(self):
            taken.append("release")

    q = JobQueue(tmp_path, lease_fn=lambda job: (taken.append(job.kind), L())[1])
    for kind in ("playblast", "render", "post"):
        lane = "cpu" if kind == "post" else "gpu"
        q.wait(q.submit(kind, lane=lane, fn=lambda job, emit: 1).id)
    assert taken == ["playblast", "release"]                                     # render takes its own; CPU needs none
    q.close()


def test_fn_job_emits_progress(tmp_path):
    q = JobQueue(tmp_path, lease_fn=False)
    seen = q.bus.subscribe()
    j = q.submit("look", lane="cpu", fn=lambda job, emit: (emit(0.5, "half"), "ok")[1])
    q.wait(j.id)
    assert j.result == "ok"
    events = []
    while not seen.empty():
        events.append(seen.get()["job"]["status"])
    assert events[0] == "queued" and events[-1] == "done"
    q.close()
