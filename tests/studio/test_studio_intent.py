import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.studio.app import create_app
from src.studio.jobs import JobQueue
from src.studio.rounds import intent as I

REPO = Path(__file__).resolve().parents[2]
PROMPT = "Una catedral gótica en ruinas al amanecer, niebla fría, drones inspeccionando, la cámara desciende lentamente"


@pytest.fixture
def client(tmp_path, monkeypatch):
    root = tmp_path / "scenes"
    (root / "demo").mkdir(parents=True)
    shutil.copy(REPO / "scenes" / "barcelona-sagrada" / "scene.json", root / "demo" / "scene.json")
    q = JobQueue(tmp_path, lease_fn=False)
    c = TestClient(create_app(root, queue=q))
    import src.agent.patch as P
    monkeypatch.setattr(P, "apply_patch", lambda slug, patch: (
        (root / slug / "scene.json").write_text(json.dumps(P.merge_patch(json.loads((root / slug / "scene.json").read_text()), patch))),
        {"ok": True})[1])
    import src.studio.scenes as S
    monkeypatch.setattr(S, "use_scene", lambda slug: False)
    yield c, root, q
    q.close()


def test_parse_shows_what_was_understood(client):
    c, _, _ = client
    r = c.post("/api/scenes/demo/intent/parse", json={"text": PROMPT, "model": "never"}).json()
    assert r["intent"]["world"]["landmark"]["family"] == "cathedral"
    assert any(e["kind"] == "landmark" and e["text"] == "catedral" for e in r["evidence"])     # «this word → this piece»
    assert r["info"]["rules"] is True and r["info"]["model"] is None and "report" in r
    assert c.post("/api/scenes/demo/intent/parse", json={"text": "x"}).status_code == 400


def test_compose_explains_every_piece_and_prices_the_patch(client):
    c, _, _ = client
    it = c.post("/api/scenes/demo/intent/parse", json={"text": PROMPT, "model": "never"}).json()["intent"]
    r = c.post("/api/scenes/demo/intent/compose", json={"intent": it}).json()
    assert r["patch"] and {e["status"] for e in r["explanation"]} <= {"ok", "approximate", "missing", "info"}
    assert "Qué se entendió" in r["markdown"] and "cost" in r
    assert c.post("/api/scenes/demo/intent/compose", json={"intent": {"prompt": "x"}}).status_code == 422


def test_apply_writes_intent_json_and_a_decision_and_respects_locks(client):
    c, root, _ = client
    it = c.post("/api/scenes/demo/intent/parse", json={"text": PROMPT, "model": "never"}).json()["intent"]
    it["locks"] = [{"path": "world.landmark.family", "reason": "the user fixed it"}]
    r = c.post("/api/scenes/demo/intent/apply", json={"intent": it, "confirm": True})
    assert r.status_code == 200, r.text
    assert (root / "demo" / "intent.json").exists()
    assert c.get("/api/scenes/demo/tree").json()["nodes"][0]["stage"] == "intent"
    again = json.loads(json.dumps(it))
    again["world"]["landmark"]["family"] = "dome"                                  # the lock forbids this
    bad = c.post("/api/scenes/demo/intent/apply", json={"intent": again, "confirm": True})
    assert bad.status_code == 409 and "world.landmark.family" in bad.json()["detail"]["locked"][0]
    assert c.get("/api/scenes/demo/intent").json()["intent"]["locks"][0]["path"] == "world.landmark.family"


def test_apply_asks_before_a_render_change(client):
    c, _, _ = client
    it = c.post("/api/scenes/demo/intent/parse", json={"text": PROMPT, "model": "never"}).json()["intent"]
    r = c.post("/api/scenes/demo/intent/apply", json={"intent": it})
    assert r.status_code in (200, 409)                                              # 409 only when the cost says "render"
    if r.status_code == 409:
        assert r.json()["detail"].get("needs_confirm") or "cost" in json.dumps(r.json())


def test_variation_changes_only_its_axis_and_never_a_locked_path():
    from src.grammar.catalogue import catalogue
    from src.grammar.parse import parse
    base = parse(PROMPT).intent
    cat = catalogue()
    for axis, owns in (("aesthetic", {"style"}), ("structural", {"world"}), ("narrative", {"events", "motion"})):
        it, changed = I.vary(base, axis, np.random.default_rng(3), cat)
        assert changed and {p.split(".")[0] for p in changed} <= owns
    from src.grammar.intent import Lock
    locked = base.model_copy(deep=True)
    locked.locks = [Lock(path="style.look"), Lock(path="style.atmosphere")]
    it, changed = I.vary(locked, "aesthetic", np.random.default_rng(3), cat)
    assert changed == [] and it.style.look == locked.style.look
    a = I.vary(base, "structural", np.random.default_rng(5), cat)[0].canonical()
    b = I.vary(base, "structural", np.random.default_rng(5), cat)[0].canonical()
    assert a == b                                                                     # deterministic in the seed


def test_intent_round_proposals_carry_intent_explanation_and_features(client, monkeypatch):
    c, root, _ = client
    from src.studio.rounds import clay, engine
    from src.studio.state import SceneState
    st = SceneState(root, "demo")
    (root / "demo" / "intent.json").write_text(__import__("src.grammar.parse", fromlist=["parse"]).parse(PROMPT).intent.model_dump_json())
    monkeypatch.setattr(clay, "clay_previews", lambda ctx, cands, emit, prefix="in": [c_.update(thumbs=[]) for c_ in cands])
    ctx = {"st": st, "scenes_root": root, "root": REPO, "info": {"output": {"frames": 450, "fps": 30}, "keys": [], "events": []}}
    r = engine.propose(ctx, I, "start", seed=2, axis="narrative")
    assert r["axis"] == "narrative" and 1 <= len(r["proposals"]) <= 5
    p = r["proposals"][0]
    assert p["intent"]["prompt"] and p["explanation"] and p["features"] and p["patch"]
    assert all(f.split(":")[0] in {"event", "pace", "move", "behaviour", "term", "render", "look", "landmark", "prop", "param",
                                   "framing", "light", "atmosphere", "water", "damage", "structure", "plane", "kit"} for f in p["features"])
