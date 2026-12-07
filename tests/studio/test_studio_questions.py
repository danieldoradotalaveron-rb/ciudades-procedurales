import json

import pytest
from fastapi.testclient import TestClient

from src.studio import questions as Q
from src.studio.app import create_app
from src.studio.jobs import JobQueue
from src.studio.state import SceneState, StudioError


@pytest.fixture
def st(tmp_path):
    d = tmp_path / "scenes" / "demo"
    d.mkdir(parents=True)
    (d / "scene.json").write_text(json.dumps({"version": 2, "smoke": {"density": 1.0}}))
    return SceneState(tmp_path / "scenes", "demo")


def finding(i, sev="alta", comp="smoke", suggestion=None, **kw):
    return {"severity": sev, "component": comp, "finding": f"problem {i}", "evidence": {"frames": [i * 10, i * 10 + 30], "metric": "m"},
            "requires": ["render:0,10", "post"], "suggestion": suggestion, "suggestion_note": "menos humo" if suggestion else None, **kw}


PLAN = lambda slug, patch: {"stages": ["render", "post"], "frames": 450, "seconds": 120.0}


def test_findings_become_few_questions_most_severe_first(st):
    doc = {"findings": [finding(1, "media"), finding(2, "baja"), finding(3, "alta", suggestion={"smoke": {"density": 0.5}}),
                        finding(4), finding(5), finding(6)]}
    out = Q.ingest_evaluation(st, "abc123", doc, plan_fn=PLAN)
    assert len(out["asked"]) == Q.MAX_OPEN and out["noted"] == 1 and out["deferred"] == 2
    qs = {q["id"]: q for q in st.questions()}
    first = qs[out["asked"][0]]
    assert first["context"]["finding"]["severity"] == "alta" and first["blocks"] == "deliver"
    ids = [[o["id"] for o in q["options"]] for q in qs.values()]
    assert any("fix1" in i for i in ids) and all("ignore" in i and "text" in i for i in ids)
    suggested = next(q for q in qs.values() if any(o["id"] == "fix1" for o in q["options"]))
    o = next(o for o in suggested["options"] if o["id"] == "fix1")
    assert o["recommended"] and o["cost"]["seconds"] == 120.0
    # asking again changes nothing: the same findings are not asked twice
    again = Q.ingest_evaluation(st, "abc123", doc, plan_fn=PLAN)
    assert again["asked"] == [] and again["already"] >= 3


def test_answered_findings_are_not_reasked_and_free_a_slot(st):
    doc = {"findings": [finding(i) for i in range(1, 6)]}
    first = Q.ingest_evaluation(st, "k", doc)["asked"]
    Q.answer(st, first[0], "ignore")
    nxt = Q.ingest_evaluation(st, "k", doc)
    assert len(nxt["asked"]) == 1 and nxt["asked"][0] not in first


def test_blockers_and_answer_with_patch_and_job(st):
    q = Q.ask_deliver(st, 300.0)
    assert [b["id"] for b in Q.blockers(st, "deliver")] == [q["id"]]
    jobs = []
    committed = []
    out = Q.answer(st, q["id"], "yes", submit_fn=lambda b: (jobs.append(b), {"id": "j9"})[1],
                   commit_fn=lambda *a, **k: committed.append(a))
    assert jobs == [{"kind": "deliver", "confirm": True, "slug": "demo"}] and out["effects"]["job"] == "j9"
    assert Q.blockers(st, "deliver") == []                       # its own blocker is gone before the job resumes
    with pytest.raises(StudioError, match="already answered"):
        Q.answer(st, q["id"], "no")


def test_answer_with_patch_commits_a_decision_first(st):
    Q.ingest_evaluation(st, "k", {"findings": [finding(1, suggestion={"smoke": {"density": 0.5}})]})
    qid = st.questions()[0]["id"]
    seen = []
    def commit(stage, title, patch, **kw):
        seen.append((stage, patch, kw["question"]))
        return {"id": "d0001"}
    out = Q.answer(st, qid, "fix1", commit_fn=commit)
    assert seen == [("evaluate", {"smoke": {"density": 0.5}}, qid)] and out["effects"]["decision"] == "d0001"
    # a patch that does not validate leaves the question open
    Q.ingest_evaluation(st, "k2", {"findings": [finding(2, suggestion={"x": 1})]})
    q2 = [q for q in st.questions() if q["status"] == "open"][0]["id"]
    def bad(*a, **k):
        raise StudioError("does not validate")
    with pytest.raises(StudioError):
        Q.answer(st, q2, "fix1", commit_fn=bad)
    assert next(q for q in st.questions() if q["id"] == q2)["status"] == "open"


def test_free_text_needs_text_and_goes_to_the_model_job(st):
    Q.ingest_evaluation(st, "k", {"findings": [finding(1)]})
    qid = st.questions()[0]["id"]
    with pytest.raises(StudioError):
        Q.answer(st, qid, "text", "  ")
    got = []
    out = Q.answer(st, qid, "text", "menos humo a la izquierda", text_fn=lambda t, q: (got.append(t), {"id": "j1"})[1])
    assert got == ["menos humo a la izquierda"] and out["effects"]["job"] == "j1"


def test_deliver_is_blocked_by_open_questions_over_the_api(tmp_path):
    root = tmp_path / "scenes"
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "scene.json").write_text(json.dumps({"version": 2, "output": {"frames": 5}}))
    st = SceneState(root, "demo")
    q = JobQueue(tmp_path, lease_fn=False)
    c = TestClient(create_app(root, queue=q))
    Q.ingest_evaluation(st, "k", {"findings": [finding(1)]})
    r = c.post("/api/jobs", json={"kind": "deliver", "slug": "demo", "confirm": True})
    assert r.status_code == 409 and r.json()["detail"]["blocked_by"]
    qid = st.questions()[0]["id"]
    assert c.post(f"/api/scenes/demo/questions/{qid}/answer", json={"choice": "ignore"}).status_code == 200
    ok = c.post("/api/jobs", json={"kind": "deliver", "slug": "demo", "confirm": True})
    assert ok.status_code == 200
    q.cancel(ok.json()["id"])
    q.close()


class _FakeProc:
    """A finished process with no output, for the queue's popen."""
    pid = 0
    stdout = iter(())
    def wait(self):
        return 0


def test_findings_become_questions_before_the_evaluate_job_reads_done(tmp_path):
    root = tmp_path / "scenes"
    d = root / "demo"
    (d / "evaluations").mkdir(parents=True)
    (d / "scene.json").write_text(json.dumps({"version": 2, "output": {"frames": 5}}))
    (d / "evaluations" / "post123.json").write_text(json.dumps({"findings": [finding(i) for i in range(1, 6)]}))
    q = JobQueue(tmp_path, lease_fn=False, popen=lambda *a, **k: _FakeProc())
    c = TestClient(create_app(root, queue=q))
    q.bus.subscribe()
    j = c.post("/api/jobs", json={"kind": "evaluate", "slug": "demo"}).json()
    q.wait(j["id"], 10)
    qs = c.get("/api/scenes/demo/questions").json()                       # no sleeping: "done" already means they exist
    assert len(qs) == Q.MAX_OPEN and all(x["source"] == "evaluate" for x in qs)
    q.close()


def test_a_job_hook_failure_is_logged_and_never_fails_the_job(tmp_path):
    q = JobQueue(tmp_path, lease_fn=False)
    j = q.submit("x", lane="cpu", fn=lambda job, emit: 1, after=lambda job: 1 / 0)
    q.wait(j.id)
    assert j.status == "done" and any("after-hook failed" in line for line in j.log)
    q.close()


def test_yes_is_refused_while_other_questions_block_the_same_work(st):
    Q.ingest_evaluation(st, "k", {"findings": [finding(1), finding(2)]})
    ask = Q.ask_deliver(st, 100.0)
    jobs = []
    with pytest.raises(StudioError, match="answer first"):
        Q.answer(st, ask["id"], "yes", submit_fn=lambda b: (jobs.append(b), {"id": "j"})[1])
    assert jobs == [] and next(x for x in st.questions() if x["id"] == ask["id"])["status"] == "open"   # nothing half-done
    for x in [x for x in st.questions() if x.get("source") == "evaluate"]:
        Q.answer(st, x["id"], "ignore")
    out = Q.answer(st, ask["id"], "yes", submit_fn=lambda b: (jobs.append(b), {"id": "j"})[1])
    assert jobs and out["effects"]["job"] == "j"
