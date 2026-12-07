import json

import pytest
from fastapi.testclient import TestClient

from src.studio.app import create_app
from src.studio.jobs import JobQueue


@pytest.fixture
def client(tmp_path):
    root = tmp_path / "scenes"
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "scene.json").write_text(json.dumps({"version": 2, "output": {"frames": 10}}))
    (root / "demo" / "secret.txt").write_text("x")
    (tmp_path / "outside.txt").write_text("no")
    q = JobQueue(tmp_path, lease_fn=False)
    app = create_app(root, queue=q)
    yield TestClient(app), q, root
    q.close()


def test_lists_scenes_and_degrades_without_data(client):
    c, _, _ = client
    assert [s["slug"] for s in c.get("/api/scenes").json()] == ["demo"]
    r = c.get("/api/scenes/demo")
    assert r.status_code == 200 and r.json()["errors"]            # unreadable scene: reported, not a 500
    assert c.get("/api/scenes/nope").status_code == 404


def test_file_endpoint_stays_inside_the_scene(client):
    c, _, _ = client
    assert c.get("/api/scenes/demo/file", params={"path": "scene.json"}).status_code == 200
    assert c.get("/api/scenes/demo/file", params={"path": "../../outside.txt"}).status_code == 404
    assert c.get("/api/scenes/demo/frame/3").status_code == 404


def test_job_whitelist_and_confirmation(client):
    c, q, _ = client
    assert c.post("/api/jobs", json={"kind": "rm -rf", "slug": "demo"}).status_code == 400
    assert c.post("/api/jobs", json={"kind": "frame", "slug": "demo", "frames": "1;ls"}).status_code == 400
    r = c.post("/api/jobs", json={"kind": "render", "slug": "demo"})
    assert r.status_code == 409 and r.json()["detail"]["needs_confirm"]     # a full render needs the user's go


def test_job_argv_is_built_from_typed_options(client):
    c, q, _ = client
    r = c.post("/api/jobs", json={"kind": "frame", "slug": "demo", "frames": [0, 5], "stage": "blocking"})
    j = q.jobs[r.json()["id"]]
    assert j.argv[1:] == ["-m", "src.cli", "frame", "demo", "--frames", "0,5", "--stage", "blocking"]
    assert j.lane == "gpu"
    q.cancel(j.id)


def test_tree_and_questions_endpoints(client):
    c, _, root = client
    assert c.get("/api/scenes/demo/tree").json() == {"head": None, "nodes": [], "read_only": False}
    from src.studio.state import SceneState
    qid = SceneState(root, "demo").ask("¿Ok?", [{"id": "y", "label": "sí"}])["id"]
    assert c.get("/api/scenes/demo/questions").json()[0]["status"] == "open"
    c.post(f"/api/scenes/demo/questions/{qid}/answer", json={"choice": "y"})
    assert c.get("/api/scenes/demo/questions").json()[0]["status"] == "answered"
    assert c.post("/api/scenes/demo/checkout", json={"id": "d0001"}).status_code == 409


def test_front_end_is_served(client):
    c, _, _ = client
    r = c.get("/")
    assert r.status_code == 200 and "Estudio" in r.text
    assert c.get("/app.js").status_code == 200
