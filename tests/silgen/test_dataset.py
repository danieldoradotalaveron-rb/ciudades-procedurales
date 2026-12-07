import hashlib
import json

import numpy as np

from src.silgen import dataset
from src.silgen.pack import v1_scenes


def _hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and p.suffix in (".json", ".jsonl")} | {
        str(p.relative_to(root)): hashlib.sha256(np.load(p)["classes"].tobytes() + np.load(p)["instances"].tobytes()).hexdigest()
        for p in sorted(root.rglob("*.npz"))}


def test_pair_format():
    for i in range(6):
        p = dataset.make_pair(i)
        a, m = p["arrays"], p["meta"]
        assert a["silhouette"].shape == (480, 270) == a["classes"].shape == a["instances"].shape
        assert set(np.unique(a["silhouette"]).tolist()) <= {0, 255}
        assert np.array_equal(a["silhouette"] == 0, a["classes"] > 0)
        assert np.array_equal(a["silhouette"] == 0, a["instances"] > 0)
        assert a["instances"].dtype == np.uint16 and a["classes"].dtype == np.uint8
        assert m["domain"] in dataset.DOMAINS and m["keyframe"] == i % 3 + 1
        assert {o["class"] for o in m["objects"]} == set(m["figure_classes"])
        json.dumps(m)


def test_three_keys_of_a_sequence_share_view_scene_and_ids():
    ps = [dataset.make_pair(i) for i in range(3)]
    assert len({p["meta"]["scene_id"] for p in ps}) == 1 and len({p["meta"]["domain"] for p in ps}) == 1
    assert len({p["meta"]["hero_id"] for p in ps}) == 1
    names = [{o["id"]: o["name"] for o in p["meta"]["objects"]} for p in ps]
    shared = set(names[0]) & set(names[2])
    assert shared and all(names[0][i] == names[2][i] for i in shared)


def test_never_uses_the_scenes_of_pack_v1():
    n_v1 = len(v1_scenes())
    assert all(dataset.sequence_of(i)[0] >= n_v1 for i in range(0, 300, 7))


def test_same_result_with_one_or_two_workers(tmp_path):
    dataset.generate(tmp_path / "a", 12, workers=1, log=lambda *_: None)
    dataset.generate(tmp_path / "b", 12, workers=2, log=lambda *_: None)
    assert _hashes(tmp_path / "a") == _hashes(tmp_path / "b")
    rows = [json.loads(l) for l in (tmp_path / "a" / "manifest.jsonl").read_text().splitlines()]
    assert [r["id"] for r in rows] == list(range(12))


def test_mix_and_splits():
    ds = [dataset.domain_of(n, (1.0, 1.0)) for n in range(2000)]
    assert 0.4 < ds.count(dataset.DOMAINS[0]) / len(ds) < 0.6
    assert {dataset.domain_of(n, (1.0, 0.0)) for n in range(200)} == {dataset.DOMAINS[0]}
    sp = [dataset.split_of(n) for n in range(4000)]
    assert 0.03 < sp.count("test") / len(sp) < 0.07 and 0.03 < sp.count("val") / len(sp) < 0.07


def test_resume_extends_the_manifest(tmp_path):
    dataset.generate(tmp_path, 6, log=lambda *_: None)
    dataset.generate(tmp_path, 6, start=6, log=lambda *_: None)
    assert len((tmp_path / "manifest.jsonl").read_text().splitlines()) == 12
