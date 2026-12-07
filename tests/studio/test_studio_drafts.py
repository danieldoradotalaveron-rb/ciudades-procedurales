import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.studio import drafts as D
from src.studio.app import create_app
from src.studio.jobs import JobQueue
from src.studio.rounds import draft_stages, engine
from src.studio.state import StudioError

REPO = Path(__file__).resolve().parents[2]


def png(shape=(60, 34)):
    img = np.zeros(shape, np.uint8)
    img[10:50, 12:22] = 255
    ok, buf = cv2.imencode(".png", img)
    return buf.tobytes()


@pytest.fixture
def client(tmp_path):
    root = tmp_path / "scenes"
    root.mkdir()
    q = JobQueue(tmp_path, lease_fn=False)
    c = TestClient(create_app(root, queue=q))
    yield c, root, q
    q.close()


def test_draft_lifecycle_keys_and_decisions(client):
    c, root, _ = client
    assert c.post("/api/drafts", json={"slug": "Bad Slug", "prompt": "x"}).status_code == 409
    d = c.post("/api/drafts", json={"slug": "sagrada-test", "prompt": "a ruined basilica at dusk"}).json()
    assert d["choices"] == {}
    assert c.post("/api/drafts", json={"slug": "sagrada-test", "prompt": "x"}).status_code == 409
    assert c.put("/api/drafts/sagrada-test/keys/1", content=b"not an image").status_code == 400
    assert c.put("/api/drafts/sagrada-test/keys/9", content=png()).status_code == 400
    for n in (1, 2, 3):
        assert c.put(f"/api/drafts/sagrada-test/keys/{n}", content=png()).status_code == 200
    assert c.post("/api/drafts/sagrada-test/create-scene").status_code == 409        # no place yet
    dr = D.Draft(root, "sagrada-test")
    node = dr.commit("place", "Basílica", {"choices": {"place": {"name": "Basílica", "lat": 41.4036, "lon": 2.1744}}})
    node2 = dr.commit("brief", "Dawn", {"choices": {"look": "dawn"}})
    assert dr.doc()["choices"]["look"] == "dawn" and node2["parent"] == node["id"]
    dr.checkout(node["id"])
    assert "look" not in dr.doc()["choices"]                                          # going back restores the choices
    args = dr.cli_new_args()
    assert args[:2] == ["new", "sagrada-test"] and "--latlon" in args and "41.4036,2.1744" in args
    assert args[args.index("--keys") + 1].count(",") == 2
    job = c.post("/api/drafts/sagrada-test/create-scene").json()
    assert job["kind"] == "new" and "src.cli" in job["argv"]
    assert [x["slug"] for x in c.get("/api/drafts").json()] == ["sagrada-test"]
    assert c.get("/api/scenes").json() == []                                           # a draft is not a scene


def test_place_round_with_an_offline_geocoder_and_choose(client):
    c, root, q = client
    c.post("/api/drafts", json={"slug": "place-test", "prompt": "Sagrada Familia"})
    dr = D.Draft(root, "place-test")
    hits = [{"name": f"Sagrada Familia {i}, Barcelona", "lat": 41.40 + i / 100, "lon": 2.17, "kind": "church", "country": "ES",
             "importance": 0.5} for i in range(5)]
    ctx = {"st": dr, "scenes_root": root, "root": REPO, "info": {}, "geocode": lambda q_, n: hits[:n]}
    r = engine.propose(ctx, draft_stages.place, "start", seed=1)
    assert len(r["proposals"]) == 5 and (dr.root / r["proposals"][0]["thumbs"][0]).exists()
    got = c.post(f"/api/drafts/place-test/rounds/{r['id']}/choose", json={"n": 2})
    assert got.status_code == 200 and got.json()["stage"] == "place"
    assert dr.doc()["choices"]["place"]["lat"] == r["proposals"][1]["patch"]["choices"]["place"]["lat"]


def test_geocode_candidates_cache_and_user_agent(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    seen = []

    class R:
        def __init__(self, data):
            self.data = data
        def read(self):
            return json.dumps(self.data).encode()
        def __enter__(self):
            return self
        def __exit__(self, *a):
            pass

    def opener(req, timeout):
        seen.append(req)
        return R([{"display_name": "A, B", "lat": "1.5", "lon": "2.5", "type": "city", "importance": 0.7,
                   "address": {"country_code": "es"}}])
    a = D.geocode_candidates("Place", 3, cache_dir=tmp_path, opener=opener)
    b = D.geocode_candidates("place", 3, cache_dir=tmp_path, opener=opener)
    assert a == b and len(seen) == 1 and "paris-after-collapse-studio" in seen[0].headers["User-agent"]
    assert a[0]["lat"] == 1.5 and a[0]["country"] == "ES"


@pytest.fixture(scope="module")
def small_catalog(tmp_path_factory):
    """The real catalog with silhouette thumbnails for six landmarks only (all of them takes minutes)."""
    from src import catalog
    from src.catalog.thumbs import thumbnail
    out = tmp_path_factory.mktemp("cat")
    items = catalog.entries(REPO, out, thumbnails=False)
    lms = [e for e in items if e["kind"] == "landmark"][:6]
    for e in lms:
        gen, pid = e["id"].split("/")
        doc = json.loads((REPO / e["path"]).read_text())
        if thumbnail(gen, doc, out / "thumbs" / gen / f"{pid}.png") is None:
            e["thumbnail"] = f"thumbs/{gen}/{pid}.png"
    return items, out


def test_brief_and_subject_rounds_use_the_real_catalog(client, small_catalog):
    c, root, _ = client
    c.post("/api/drafts", json={"slug": "cat-test", "prompt": "a dark spire cluster cathedral at night, cold blue"})
    for n in (1, 2, 3):
        c.put(f"/api/drafts/cat-test/keys/{n}", content=png())
    dr = D.Draft(root, "cat-test")
    ctx = {"st": dr, "scenes_root": root, "root": REPO, "info": {}, "catalog": small_catalog[0], "catalog_dir": small_catalog[1]}
    b = engine.propose(ctx, draft_stages.brief, "start", seed=1)
    assert len(b["proposals"]) == 5 and len({p["id"] for p in b["proposals"]}) == 5
    s = engine.propose(ctx, draft_stages.subject, "start", seed=1)
    assert len(s["proposals"]) == 5 and all("landmark" in p["patch"]["choices"] for p in s["proposals"])
    assert any(p["metrics"]["shape_iou"] is not None for p in s["proposals"])          # the key was compared with silhouettes


def test_keys_round_offers_sets_and_only_the_chosen_one_becomes_the_drafts_keys(client):
    c, root, _ = client
    c.post("/api/drafts", json={"slug": "keys-test", "prompt": "una catedral entre humo"})
    assert c.post("/api/drafts/keys-test/set", json={"tone": "loud"}).status_code == 400
    assert c.post("/api/drafts/keys-test/set", json={"tone": "melancholic", "progression": "approach"}).status_code == 200
    dr = D.Draft(root, "keys-test")
    ctx = {"st": dr, "scenes_root": root, "root": REPO, "info": {}}
    r = engine.propose(ctx, draft_stages.keys, "start", seed=1)
    assert 1 <= len(r["proposals"]) <= 5 and all(len(p["thumbs"]) == 3 for p in r["proposals"])
    assert dr.key_files() == []                                                       # suggestions write nothing into the draft
    p = r["proposals"][0]
    assert p["patch"]["times"] == [2.5, 8.6, 12.4] and "gaps" in p["patch"]["choices"]["keys"]
    assert c.post(f"/api/drafts/keys-test/rounds/{r['id']}/choose", json={"n": 1}).status_code == 200
    assert [k.name for k in dr.key_files()] == ["k1.png", "k2.png", "k3.png"]
    assert dr.doc()["times"] == [2.5, 8.6, 12.4]
    from src.scene.keys import check_key_image
    assert all(check_key_image(k, 1080 / 1920) == [] for k in dr.key_files())          # the chosen set passes the key contract
    more = engine.propose(ctx, draft_stages.keys, "more_like", of=r["id"], n=1, seed=7)
    assert all(q["patch"]["choices"]["keys"]["family"] == p["patch"]["choices"]["keys"]["family"] for q in more["proposals"])
