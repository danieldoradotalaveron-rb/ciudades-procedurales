"""C10: descriptor, distance, catalog index, findings."""
import json

import numpy as np
from PIL import Image

from src.metrics import distinction as dn


def _scene_frames(seed, n=4, hw=(90, 160), warm=0.0):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        h, w = hw
        a = np.zeros((h, w, 3), np.float32)
        a[: h // 3] = rng.uniform(0.1, 0.5, 3)                    # sky
        a[h // 3:] = rng.uniform(0.02, 0.3, 3)
        for _ in range(6):
            y, x = rng.integers(h // 3, h - 10), rng.integers(0, w - 20)
            a[y:y + rng.integers(5, 20), x:x + rng.integers(5, 20)] = rng.uniform(0, 1, 3)
        a[..., 0] = np.clip(a[..., 0] + warm, 0, 1)
        out.append(a)
    return out


CFG = {"extends": ["looks/blue-night", "regions/x"], "layers": ["fires", "weather"],
       "timeline": [{"type": "flash", "t_s": 1.0}, {"type": "flare", "t_s": 4.0}],
       "landmarks": [{"preset": "spire_cluster"}], "planes": {"bg": "bg_dead_grove", "fg": "fg_street_after"}}


def test_vector_length_and_json_roundtrip():
    d = dn.descriptor(_scene_frames(1), CFG)
    assert len(d["vector"]) == dn.VECTOR_LEN
    assert json.loads(json.dumps(d)) == d
    assert d["config"]["looks"] == ["blue-night"] and "bg_dead_grove" in d["config"]["recipes"]
    assert d["config"]["density"]["bg"] > 0


def test_identity_symmetry_determinism():
    a, b = dn.descriptor(_scene_frames(1), CFG), dn.descriptor(_scene_frames(2), {**CFG, "layers": ["smoke"]})
    assert dn.distance(a, a) == 0.0
    assert dn.distance(a, b) == dn.distance(b, a) > 0
    assert dn.descriptor(_scene_frames(1), CFG) == a
    assert 0.0 <= dn.distance(a, b) <= 1.0


def test_regraded_is_closer_than_different_frames():
    base = _scene_frames(1)
    regraded = [np.clip(f * 0.95 + 0.01, 0, 1) for f in base]
    d0, d1, d2 = dn.descriptor(base), dn.descriptor(regraded), dn.descriptor(_scene_frames(7, warm=0.3))
    assert 0 < dn.distance(d0, d1) < dn.DEFAULT_THRESHOLD < dn.distance(d0, d2)


def test_frames_accept_paths_and_uint8(tmp_path):
    fr = _scene_frames(3, n=2)
    paths = []
    for i, f in enumerate(fr):
        p = tmp_path / f"f{i}.png"
        Image.fromarray((f * 255).astype(np.uint8)).save(p)
        paths.append(p)
    d_path = dn.descriptor(paths)
    d_u8 = dn.descriptor([(f * 255).astype(np.uint8) for f in fr])
    assert dn.distance(d_path, d_u8) < 0.01


def test_config_only_and_missing_parts():
    c = dn.descriptor(None, CFG)
    assert "frames" not in c and dn.distance(c, c) == 0.0
    other = dn.descriptor(None, {**CFG, "layers": ["rave"], "timeline": [], "extends": ["looks/dawn"], "planes": {}})
    assert dn.distance(c, other) > 0.3
    assert dn.distance(dn.descriptor(None, None), c) == 1.0           # nothing to compare


def test_pick_frames_includes_keys_and_is_bounded():
    p = dn.pick_frames(450, [10, 200, 400])
    assert {10, 200, 400} <= set(p) and len(p) <= dn.MAX_FRAMES and p == sorted(p)
    assert dn.pick_frames(1) == [0] and dn.pick_frames(0) == []


def _write_scene(root, name, frames, cfg):
    d = root / name
    (d / "previews" / "frames").mkdir(parents=True)
    for i, f in enumerate(frames):
        Image.fromarray((f * 255).astype(np.uint8)).save(d / "previews" / "frames" / f"f{i}.png")
    (d / "scene.json").write_text(json.dumps(cfg))
    return d


def test_catalog_index_cache_keying_and_nearest(tmp_path):
    scenes, cache = tmp_path / "scenes", tmp_path / "cache"
    _write_scene(scenes, "a", _scene_frames(1), CFG)
    _write_scene(scenes, "b", _scene_frames(7, warm=0.3), {**CFG, "layers": ["rave"], "extends": ["looks/dawn"]})
    (scenes / "c").mkdir()
    (scenes / "c" / "scene.json").write_text(json.dumps(CFG))                     # config only
    (scenes / "empty").mkdir()
    idx = dn.catalog_index(scenes, cache_dir=cache)
    assert [e["name"] for e in idx] == ["a", "b", "c"] and "frames" not in idx[2]["descriptor"]
    files = sorted(cache.glob("*.json"))
    assert len(files) == 3
    assert dn.catalog_index(scenes, cache_dir=cache) == idx and sorted(cache.glob("*.json")) == files   # cache hit
    cfg2 = json.loads((scenes / "a" / "scene.json").read_text()) | {"layers": ["smoke"]}
    (scenes / "a" / "scene.json").write_text(json.dumps(cfg2))                    # config change -> new key
    dn.catalog_index(scenes, cache_dir=cache)
    assert len(list(cache.glob("*.json"))) == 4
    Image.fromarray(np.zeros((90, 160, 3), np.uint8)).save(scenes / "a" / "previews" / "frames" / "f0.png")   # frame change
    dn.catalog_index(scenes, cache_dir=cache)
    assert len(list(cache.glob("*.json"))) == 5
    d = dn.descriptor(None, CFG)
    near = dn.nearest(d, idx, 2)
    assert near[0]["name"] == "a" and near[0]["distance"] == near[1]["distance"] == 0.0 and near[1]["name"] == "c"   # ties by name
    assert dn.nearest(d, idx, 3, exclude="c")[0]["name"] != "c"


def test_findings_only_below_threshold_and_with_alternative():
    base = dn.descriptor(_scene_frames(1), CFG)
    far = dn.descriptor(_scene_frames(7, warm=0.3), {**CFG, "layers": ["rave"], "extends": ["looks/dawn"], "timeline": [], "planes": {}})
    index = [{"name": "near", "descriptor": dn.descriptor(_scene_frames(1), CFG)}, {"name": "far", "descriptor": far}]
    f = dn.findings(base, index, 0.1)
    assert len(f) == 1 and f[0]["component"] == "distinction" and f[0]["time_range_s"] is None
    assert f[0]["severity"] == "media" and f[0]["evidence"]["nearest"] == "near"
    alt = f[0]["evidence"]["alternative"]
    assert alt["recipe"] and alt["look"] != "blue-night" and "plane recipe" in f[0]["suggestion_note"]
    assert dn.findings(base, index, 0.1) == f                                   # deterministic
    assert dn.findings(base, [index[1]], 0.1) == []                             # nearest is far: nothing
    assert dn.findings(base, index, 0.1, exclude="near") == []                  # excluded itself
    assert dn.findings(base, [], 0.1) == []
