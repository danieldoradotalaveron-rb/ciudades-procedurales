"""scene.json validation and the three-silhouette contract (GPU-free)."""
from __future__ import annotations

import copy
import json

import numpy as np

from src.core.scene import paths
from src.scene.keys import check_key_image, scene_keys_errors
from src.scene.schema import validate


def _paris():
    p = paths("paris-after-collapse")
    return json.loads(p.scene_json.read_text()), p.root


def _key(path, w=540, h=960, grey=False, colour=False):
    import cv2
    im = np.full((h, w), 255, np.uint8)
    im[h // 4: 3 * h // 4, w // 3: 2 * w // 3] = 0
    if grey:
        im[: h // 10] = 128
    if colour:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR); im[0, 0] = (0, 0, 255)
    cv2.imwrite(str(path), im)
    return path


def test_paris_validates_with_a_keys_warning():
    raw, root = _paris()
    err, warn = validate(raw, root)
    assert err == [] and any("keys" in w for w in warn)


def test_schema_reports_readable_errors():
    raw, root = _paris()
    bad = copy.deepcopy(raw)
    bad["timeline"][0]["dur_s"] = -1
    bad["camera"]["drama"]["dolly"] = 3                      # typo of dolly_m
    err, _ = validate(bad, root)
    assert any("timeline.0" in e and "dur_s" in e for e in err)
    bad = copy.deepcopy(raw)
    bad["camera"]["drama"]["dolly"] = 3
    err, _ = validate(bad, root)
    assert any(e.startswith("camera.rig.dolly") for e in err)


def test_key_image_contract(tmp_path):
    a = 1080 / 1920
    assert check_key_image(_key(tmp_path / "ok.png"), a) == []
    assert any("grey" in e for e in check_key_image(_key(tmp_path / "g.png", grey=True), a))
    assert any("colour" in e for e in check_key_image(_key(tmp_path / "c.png", colour=True), a))
    assert any("aspect" in e for e in check_key_image(_key(tmp_path / "w.png", w=960, h=540), a))


def test_version_2_scene_needs_three_spaced_keys(tmp_path):
    raw, _ = _paris()
    (tmp_path / "keys").mkdir()
    for i in (1, 2, 3):
        _key(tmp_path / "keys" / f"k{i}.png")
    v2 = copy.deepcopy(raw)
    v2["version"] = 2
    v2["keys"] = [{"id": f"k{i}", "t_s": t, "image": f"keys/k{i}.png"} for i, t in ((1, 2.5), (2, 8.6), (3, 12.4))]
    err, warn = validate(v2, tmp_path)
    assert err == [] and warn == []
    v2["keys"] = v2["keys"][:2]
    err, _ = validate(v2, tmp_path)
    assert any("exactly 3" in e for e in err)
    v2["keys"] = [{"id": "k1", "t_s": 0.5, "image": "keys/k1.png"}, {"id": "k2", "t_s": 1.5, "image": "keys/k2.png"},
                  {"id": "k3", "t_s": 9.0, "image": "keys/k3.png"}]
    errs = scene_keys_errors(v2, tmp_path)
    assert any("seam" in e for e in errs) and any("closer" in e for e in errs)


def test_extends_layers_presets_under_the_scene():
    from src.scene.resolve import resolve
    raw, _ = _paris()
    look = {k: v for k, v in raw.items() if k not in ("grading", "pixel_art")}
    look["extends"] = ["looks/collapse-noir-pixel", "regions/barcelona", "deliver/ig_story_reel"]
    c = resolve(look)
    assert c["grading"] == raw["grading"] and c["pixel_art"] == raw["pixel_art"]
    assert "architecture" in c["region"] and c["deliver"]["video"]["width"] == 1080
    assert not any(k.startswith("_") for k in c["region"])
    look["grading"] = {"saturation": 2.0}                       # the scene wins, key by key
    c = resolve(look)
    assert c["grading"]["saturation"] == 2.0 and c["grading"]["tonemap"] == raw["grading"]["tonemap"]


def test_planes_expand_into_details_layers_and_atmosphere():
    from src.scene.resolve import resolve
    raw, _ = _paris()
    assert "details" not in resolve(raw)                                # no planes: nothing changes
    raw["planes"] = {"midground": {"recipe": "_engine_test_rubble", "density": 0.5, "seed": 2},
                     "atmosphere": {"recipe": "_engine_test_haze"}}
    c = resolve(raw)
    g = c["details"]["groups"][0]
    assert g["depth_m"] == [250.0, 900.0] and 40 <= g["count"] <= 60 and g["plane"] == "midground"
    assert c["dust_motes"]["count"] == 300                              # the recipe switched a layer on
    assert c["atmosphere"]["low_fog_test"] == 0.3                       # the recipe adds what the scene lacks
    assert c["atmosphere"]["haze_density"] == raw["atmosphere"]["haze_density"]   # the scene's own value wins


def test_planes_use_the_library_recipes_and_their_pairings():
    from src.scene.resolve import resolve
    raw, _ = _paris()
    raw["planes"] = {"foreground": {"recipe": "fg_street_after", "density": 0.8, "seed": 3}}
    c = resolve(raw)
    assert any(g.get("plane") == "foreground" and g["generator"] for g in c["details"]["groups"])
    assert c["grading"] == raw["grading"]                    # the scene's own look wins over the recipe's pair_look
    assert resolve(raw)["details"] == c["details"]             # deterministic
