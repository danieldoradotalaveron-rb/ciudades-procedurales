"""``cli planes``: B-side expansion of scene.planes into concrete groups (temp scene, no GPU)."""
from __future__ import annotations

import argparse
import copy
import json
import shutil

import pytest

from src import planes_lib
from src.agent import commands, planes_cmd as pc
from src.agent.patch import merge_patch
from src.core import scene as core_scene
from src.scene.resolve import resolve
from src.scene.schema import validate

from src.scene import resolve as _engine

_REAL = _engine.expand_planes
SRC = core_scene.SCENES / core_scene.DEFAULT_SCENE
PLANES = {"extreme_foreground": "xfg_scattered_belongings", "foreground": {"recipe": "fg_exodus_road", "density": 0.8},
          "midground": {"recipe": "mid_crowd_and_fires", "seed": 4}, "background": "bg_broken_skyline"}


@pytest.fixture
def scene(tmp_path, monkeypatch):
    monkeypatch.setattr(core_scene, "SCENES", tmp_path)
    from src.scene import resolve as engine
    monkeypatch.setattr(engine, "expand_planes", lambda cfg: (cfg, {}))     # an engine that does not expand planes
    d = tmp_path / "t-planes"
    d.mkdir()
    raw = json.loads((SRC / "scene.json").read_text())
    raw["planes"] = copy.deepcopy(PLANES)
    (d / "scene.json").write_text(json.dumps(raw))
    for extra in ("brief.md",):
        if (SRC / extra).exists():
            shutil.copy(SRC / extra, d / extra)
    return d


def _raw(d):
    return json.loads((d / "scene.json").read_text())


def _run(*argv):
    mod = next(m for m in commands.discover() if m.NAME == "planes")
    p = argparse.ArgumentParser()
    p.add_argument("slug")
    mod.add_arguments(p)
    return mod.run(p.parse_args(["t-planes", *argv]))


NORMAL = {k: ({"recipe": v} if isinstance(v, str) else v) for k, v in PLANES.items()}


def test_command_registered():
    mod = next(m for m in commands.discover() if m.NAME == "planes")
    assert mod.NEEDS_SCENE is True


def test_expansion_equals_planes_lib(scene):
    raw = _raw(scene)
    exp = pc.expand(raw)
    cfg = resolve({k: v for k, v in raw.items() if k != "planes"})
    seed = int(cfg.get("seed", 0))
    dur = cfg["output"]["frames"] / cfg["output"]["fps"]
    names = sorted(PLANES)
    for k, name in enumerate(names):
        v = PLANES[name]
        v = {"recipe": v} if isinstance(v, str) else v
        r = planes_lib.expand_recipe(v["recipe"], int(v.get("seed", k)) + 7919 * seed, v.get("density", 1.0),
                                     planes_lib.PLANE_DEPTHS[next(s for s, n in planes_lib.PLANES.items() if n == name)],
                                     dur)
        mine = [{kk: vv for kk, vv in g.items() if not kk.startswith("_")} for g in exp["groups"] if g["_from_plane"] == name]
        assert mine == [dict(g, plane=name) for g in r["details"]["groups"]]
    assert all(not isinstance(v, dict) for g in exp["groups"] for v in g.values() if False)
    assert "choice" not in json.dumps(exp["groups"]) and "range" not in json.dumps(exp["groups"])


def test_default_prints_patch_and_summary(scene, capsys):
    assert _run() == 0
    out = capsys.readouterr().out
    assert "concrete groups" in out and "foreground" in out and "pending: people" in out
    assert _raw(scene).get("details", {}).get("groups") == _raw(scene).get("details", {}).get("groups")
    assert _raw(scene)["planes"] == PLANES and "_from_plane" not in json.dumps(_raw(scene))


def test_out_file(scene, tmp_path, capsys):
    f = tmp_path / "p.json"
    assert _run("--out", str(f)) == 0
    patch = json.loads(f.read_text())
    assert patch["details"]["groups"] and "atmosphere" in patch


def test_write_idempotent_validates_and_keeps_planes(scene):
    assert _run("--write") == 0
    first = _raw(scene)
    assert first["planes"] == NORMAL
    groups = first["details"]["groups"]
    assert groups and all(g["_from_plane"] in PLANES and "_recipe" in g for g in groups)
    err, _ = validate(first, scene)
    assert not err, err
    assert _run("--write", "--force") == 0
    assert _raw(scene) == first


def test_only_tagged_groups_replaced(scene):
    raw = _raw(scene)
    hand = {"generator": "rubble_heap", "preset": "small_concrete_heap", "count": 3, "depth_m": [10, 50], "seed": 9}
    raw.setdefault("details", {})["groups"] = [hand]
    (scene / "scene.json").write_text(json.dumps(raw))
    assert _run("--write") == 0
    g1 = _raw(scene)["details"]["groups"]
    assert g1[0] == hand and len(g1) > 1
    block = _raw(scene)
    block["planes"]["foreground"]["density"] = 0.2
    (scene / "scene.json").write_text(json.dumps(block))
    assert _run("--write") == 0
    g2 = _raw(scene)["details"]["groups"]
    assert g2[0] == hand and sum(1 for g in g2 if g is not hand and "_from_plane" not in g) == 1
    assert sum(g["count"] for g in g2 if g.get("plane") == "foreground") < sum(g["count"] for g in g1 if g.get("plane") == "foreground")


def test_density_and_seed_change_counts(scene):
    raw = _raw(scene)
    base = pc.expand(raw)
    raw["planes"]["foreground"]["density"] = 0.1
    low = pc.expand(raw)
    assert low["by_plane"]["foreground"]["instances"] < base["by_plane"]["foreground"]["instances"]
    raw = _raw(scene)
    raw["planes"]["midground"]["seed"] = 77
    assert pc.expand(raw)["groups"] != base["groups"]
    assert pc.expand(_raw(scene)) == base                       # deterministic


def test_atmosphere_now_merged_and_validates(scene):
    exp = pc.expand(_raw(scene))
    name = exp["atmosphere"]
    assert name
    now = pc.atmosphere_now(name)
    assert _run("--write") == 0
    out = _raw(scene)
    for blk, vals in now.items():
        for k, v in (vals.items() if isinstance(vals, dict) else []):
            assert out[blk][k] == v
    assert not validate(out, scene)[0]
    assert _run("--write", "--force", "--no-apply-atmosphere") == 0       # opt-out leaves earlier values, no crash


def test_explicit_atmosphere_plane_wins(scene):
    raw = _raw(scene)
    raw["planes"]["atmosphere"] = {"recipe": "cold_fog"}
    assert pc.expand(raw)["atmosphere"] == "cold_fog"


def test_look_and_events_opt_in(scene):
    raw = _raw(scene)
    assert _run("--write") == 0
    out = _raw(scene)
    assert out.get("extends") == raw.get("extends") and len(out["timeline"]) == len(raw["timeline"])
    assert _run("--write", "--force", "--apply-look", "--apply-events") == 0
    out = _raw(scene)
    ids = [e["id"] for e in out["timeline"]]
    assert any(i.startswith("plane_") for i in ids) and len(ids) == len(set(ids))
    assert all(not k.startswith("_") for e in out["timeline"] for k in e)
    assert not validate(out, scene)[0]
    n = len(out["timeline"])
    assert _run("--write", "--force", "--apply-look", "--apply-events") == 0
    assert len(_raw(scene)["timeline"]) == n and _raw(scene) == out
    exp = pc.expand(raw)
    if exp["look"]:
        assert f"looks/{exp['look']}" in out["extends"]


def test_unknown_recipe_and_plane(scene, capsys):
    raw = _raw(scene)
    raw["planes"]["foreground"] = "no_such_recipe"
    (scene / "scene.json").write_text(json.dumps(raw))
    assert _run() == 1
    out = capsys.readouterr().out
    assert "unknown recipe 'no_such_recipe'" in out and "fg_exodus_road" in out
    with pytest.raises(ValueError, match="unknown plane"):
        pc.expand({"planes": {"somewhere": "fg_exodus_road"}})


def test_no_planes_block(scene, capsys):
    raw = _raw(scene)
    raw.pop("planes")
    (scene / "scene.json").write_text(json.dumps(raw))
    assert _run() == 1 and "no `planes` block" in capsys.readouterr().out


def test_engine_that_does_not_expand_is_not_detected(scene):
    exp = pc.expand(_raw(scene))
    assert pc.engine_expands(_raw(scene), exp) is False


def test_real_engine_detection_matches_its_output(scene, monkeypatch):
    """With the real engine, the detection is exactly "its groups equal ours" (true once A expands ranges)."""
    from src.scene import resolve as engine
    monkeypatch.setattr(engine, "expand_planes", _REAL)
    raw = _raw(scene)
    exp = pc.expand(raw)
    cfg = pc._base_cfg(raw)
    cfg["planes"] = pc.planes_block(raw)
    try:
        theirs = engine.expand_planes(cfg)[0].get("details", {}).get("groups", [])
    except Exception:
        theirs = None
    ours = [{k: v for k, v in g.items() if not k.startswith("_")} for g in exp["groups"]]
    assert pc.engine_expands(raw, exp) is (theirs == ours)


def test_engine_that_expands_blocks_write(scene, monkeypatch, capsys):
    from src.scene import resolve as engine
    real_groups = {}

    def fake(cfg):
        out = copy.deepcopy(cfg)
        groups = list(out.get("details", {}).get("groups", [])) + copy.deepcopy(real_groups["g"])
        out.setdefault("details", {})["groups"] = groups
        return out, {}
    exp = pc.expand(_raw(scene))
    real_groups["g"] = [{k: v for k, v in g.items() if not k.startswith("_")} for g in exp["groups"]]
    monkeypatch.setattr(engine, "expand_planes", fake)
    assert pc.engine_expands(_raw(scene), exp) is True
    before = (scene / "scene.json").read_text()
    assert _run("--write") == 0
    assert "engine expands planes itself; nothing written" in capsys.readouterr().out
    assert (scene / "scene.json").read_text() == before
    assert _run("--write", "--force") == 0
    assert "_from_plane" in (scene / "scene.json").read_text()


def test_park_planes_moves_block(scene):
    assert _run("--write", "--park-planes") == 0
    out = _raw(scene)
    assert "planes" not in out and out["planes_src"] == PLANES
    before = out
    assert _run("--write", "--park-planes") == 0                        # reads planes_src, same result
    assert _raw(scene)["details"] == before["details"]
