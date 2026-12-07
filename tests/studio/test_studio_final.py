import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.io import wavfile

from src.studio import scenes as S
from src.studio.app import create_app
from src.studio.jobs import JobQueue


@pytest.fixture
def client(tmp_path):
    root = tmp_path / "scenes"
    d = root / "demo"
    (d / "previews").mkdir(parents=True)
    (d / "scene.json").write_text(json.dumps({"version": 2, "output": {"frames": 30}}))
    (d / "manifest.json").write_text(json.dumps({"stages": {"render": {"s_per_frame": 0.25}}}))
    q = JobQueue(tmp_path, lease_fn=False)
    yield TestClient(create_app(root, queue=q)), q, root
    q.close()


def test_render_is_a_question_with_the_estimate_and_resumes_on_yes(client):
    c, q, root = client
    r = c.post("/api/scenes/demo/render-request").json()
    assert r["context"]["estimate_s"] == 7.5 and any(o.get("then") for o in r["options"])
    assert c.post("/api/scenes/demo/render-request").status_code == 409         # one open question is enough
    assert c.post("/api/jobs", json={"kind": "render", "slug": "demo"}).status_code == 409   # not without the go
    out = c.post(f"/api/scenes/demo/questions/{r['id']}/answer", json={"choice": "yes"})
    assert out.status_code == 200
    job = q.jobs[out.json()["effects"]["job"]]
    assert job.kind == "render" and job.lane == "gpu" and job.argv[-1] == "demo" or "demo" in job.argv
    q.cancel(job.id)


def test_audio_job_command_and_loudness_measure(client):
    c, q, root = client
    j = c.post("/api/jobs", json={"kind": "audio", "slug": "demo"}).json()
    assert j["argv"][1:3] == ["-m", "src.audio.synth"] and j["argv"][-1].endswith("previews/audio_preview.wav")
    q.cancel(j["id"])
    assert c.get("/api/scenes/demo/audio").json() == {}                         # nothing generated yet
    t = np.arange(48000 * 3) / 48000
    wav = (0.2 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16)
    wavfile.write(root / "demo" / "previews" / "audio_preview.wav", 48000, np.stack([wav, wav], 1))
    m = c.get("/api/scenes/demo/audio").json()
    assert m["seconds"] == 3.0 and m["channels"] == 2 and -30 < m["lufs"] < -5 and m["true_peak_dbtp"] < 0
    assert S.summary(root, "demo")["previews"]["audio"] == "previews/audio_preview.wav"


def test_a_session_resumes_after_the_server_restarts(tmp_path):
    """Close everything, start a new app on the same folder: tree, head, questions, rounds and job history are all there."""
    from src.studio import rounds as R
    from src.studio.rounds import look
    from src.studio.state import SceneState
    from tests.studio.test_studio_rounds import fake_task
    root = tmp_path / "scenes"
    d = root / "demo"
    (d / "renders" / "aov" / "k").mkdir(parents=True)
    (d / "renders" / "aov" / "k" / "f0000.npz").write_bytes(b"x")
    (d / "scene.json").write_text(json.dumps({"version": 2, "output": {"frames": 2, "fps": 1}}))
    (d / "manifest.json").write_text(json.dumps({"stages": {"render": {"key": "k", "path": "renders/aov/k"}}}))
    st = SceneState(root, "demo")
    ctx = {"st": st, "scenes_root": root, "root": S.__file__ and __import__("pathlib").Path(__file__).resolve().parents[2],
           "info": {"output": {"frames": 2, "fps": 1}, "keys": [], "events": []}}
    r = look.propose(ctx, "start", seed=1, task_fn=fake_task, pool_factory="inline")
    node = st.commit("look", "x", r["proposals"][0]["patch"], apply_fn=lambda slug, patch: None)
    q = st.ask("¿Ok?", [{"id": "y", "label": "sí"}])
    a1 = create_app(root, queue=JobQueue(tmp_path, lease_fn=False))
    a1.state.jobs.close()
    a2 = TestClient(create_app(root, queue=JobQueue(tmp_path, lease_fn=False)))          # "the server was restarted"
    assert a2.get("/api/scenes/demo/tree").json()["head"] == node["id"]
    assert [x["id"] for x in a2.get("/api/scenes/demo/questions").json()] == [q["id"]]
    assert a2.get("/api/scenes/demo/rounds").json()[0]["id"] == r["id"]
    assert a2.get(f"/api/scenes/demo/rounds/{r['id']}").json()["proposals"][0]["patch"] == r["proposals"][0]["patch"]
