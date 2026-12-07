"""``cli key-fit`` and the ``--fit`` step of ``cli run``: no GPU, no engine (a synthetic world stands in)."""
from __future__ import annotations

import argparse
import copy
import json

import pytest

pytest.importorskip("cv2")

from src.agent import runner
from src.agent.commands import discover, key_fit
from tests.keyfit.conftest import hero_stub  # noqa: F401  (fixture)
from tests.keyfit.fakes import SynthWorld, base_cfg, keys_from
from tests.keyfit.test_fit import START_CAM, TRUE_CAM


def loader(world=None, cam=START_CAM):
    world = world or SynthWorld()
    keys = keys_from(SynthWorld(), TRUE_CAM)

    def load(slug):
        cfg = base_cfg(copy.deepcopy(cam))
        return world, cfg, copy.deepcopy(cfg), keys, "a tower over a city"
    return load, world


def boom():
    raise AssertionError("the GPU must not be looked at")


def test_command_is_discovered_with_its_flags():
    mod = next(m for m in discover() if m.NAME == "key-fit")
    p = argparse.ArgumentParser()
    mod.add_arguments(p)
    a = p.parse_args([])
    assert (a.n, a.dry, a.write, a.json, a.evals, a.max_renders) == (1, False, False, False, 400, 600)
    a = p.parse_args(["--n", "3", "--json", "--dry", "--write"])
    assert a.n == 3 and a.json and a.dry and a.write
    assert mod.NEEDS_SCENE


def test_dry_needs_no_gpu_and_renders_nothing(hero_stub):
    load, world = loader()
    rep = key_fit.fit_scene("s", dry=True, world_loader=load, free_fn=boom)
    assert rep["dry"] and world.renders == 0 and rep["keys"][0]["assignments"] and "gpu_busy" not in rep


def test_a_busy_gpu_skips_the_run(hero_stub):
    load, world = loader()
    rep = key_fit.fit_scene("s", world_loader=load, free_fn=lambda: False)
    assert rep["gpu_busy"] and world.renders == 0 and rep["solutions"] == []


def test_real_run_with_the_injected_world(hero_stub):
    load, world = loader()
    rep = key_fit.fit_scene("s", evals=150, world_loader=load, free_fn=lambda: True)
    s = rep["solutions"][0]
    assert s["mean_iou_after"] > s["mean_iou_before"] and rep["seconds"] >= 0
    json.dumps(rep)


def test_write_is_refused_when_the_patch_lowers_the_score(monkeypatch):
    called = []
    monkeypatch.setattr("src.agent.patch.apply_patch", lambda *a, **k: called.append(a) or {"ok": True, "stages": []})
    rep = {"start": {"score": 0.6}, "solutions": [{"patch": {"camera": {"height_m": 50}}, "score_real": 0.5}]}
    code, msg = key_fit.apply_best("s", rep)
    assert code == 3 and "REFUSED" in msg and not called
    rep["solutions"][0]["score_real"] = 0.7
    code, msg = key_fit.apply_best("s", rep)
    assert code == 0 and called and "applied" in msg
    assert key_fit.apply_best("s", {"start": {"score": 0}, "solutions": [{"patch": {}, "score_real": 1}]})[0] == 0


def test_apply_reports_a_patch_that_does_not_validate(monkeypatch):
    monkeypatch.setattr("src.agent.patch.apply_patch", lambda *a, **k: {"ok": False, "errors": ["bad"], "stages": []})
    code, msg = key_fit.apply_best("s", {"start": {"score": 0}, "solutions": [{"patch": {"x": 1}, "score_real": 1}]})
    assert code == 1 and "bad" in msg


# ------------------------------------------------------------------------------------------------ run --fit
class Fake:
    def __init__(self, tmp_path, n=4):
        self.calls = []
        self.dir = tmp_path
        self.n = n

    def plan(self):
        return {"render": {"key": "r", "path": self.dir, "cached": 0, "of": self.n},
                "post": {"key": "p", "path": self.dir, "cached": 0, "of": self.n},
                "encode": {"key": "e", "path": None, "cached": 0, "of": 1}}

    def steps(self):
        return {s: (lambda ctx, s=s: self.calls.append(s) or {}) for s in runner.STAGES}


def test_fit_runs_once_between_fetch_and_the_clay_stages(tmp_path):
    f = Fake(tmp_path)
    seen = []
    rep = runner.run_chain("s", "playblast", f.steps(), f.plan, fit_fn=lambda ctx: seen.append(ctx.slug) or {"detail": "ok"})
    assert [s["stage"] for s in rep["stages"]] == ["validate", "fetch", "fit", "playblast"]
    assert f.calls == ["validate", "fetch", "playblast"] and seen == ["s"]
    assert rep["stages"][2]["status"] == "done" and rep["stages"][2]["detail"] == "ok"


def test_fit_is_not_run_before_the_clay_stages(tmp_path):
    f = Fake(tmp_path)
    called = []
    rep = runner.run_chain("s", "fetch", f.steps(), f.plan, fit_fn=lambda ctx: called.append(1) or {})
    assert not called and [s["stage"] for s in rep["stages"]] == ["validate", "fetch"]


def test_a_fit_that_fails_or_skips_never_stops_the_run(tmp_path):
    f = Fake(tmp_path)

    def bad(ctx):
        raise RuntimeError("no GPU today")
    rep = runner.run_chain("s", "playblast", f.steps(), f.plan, fit_fn=bad)
    fit = next(s for s in rep["stages"] if s["stage"] == "fit")
    assert rep["ok"] and fit["status"] == "skipped" and "no GPU today" in fit["detail"]
    rep = runner.run_chain("s", "playblast", f.steps(), f.plan, fit_fn=lambda c: {"skipped": True, "detail": "GPU busy"})
    assert next(s for s in rep["stages"] if s["stage"] == "fit")["status"] == "skipped" and rep["ok"]
    rep = runner.run_chain("s", "playblast", f.steps(), f.plan, fit_fn=lambda c: {"cached": True})
    assert next(s for s in rep["stages"] if s["stage"] == "fit")["status"] == "cached"


def test_without_fit_the_stages_are_exactly_the_old_ones(tmp_path):
    f = Fake(tmp_path)
    rep = runner.run_chain("s", "playblast", f.steps(), f.plan)
    assert [s["stage"] for s in rep["stages"]] == ["validate", "fetch", "playblast"]


def test_fit_modes_and_the_run_flag():
    assert runner.FIT_MODES == ("key", "camera", "none")
    assert runner.default_fit("none") is None and callable(runner.default_fit("key")) and callable(runner.default_fit("camera"))
    with pytest.raises(ValueError):
        runner.default_fit("sideways")
    mod = next(m for m in discover() if m.NAME == "run")
    p = argparse.ArgumentParser()
    mod.add_arguments(p)
    assert p.parse_args([]).fit == "key" and p.parse_args(["--fit", "camera"]).fit == "camera"
    with pytest.raises(SystemExit):
        p.parse_args(["--fit", "x"])


class _Paths:
    def __init__(self, root, keys):
        self.root = root
        self.scene_json = root / "scene.json"
        self.cache = root / "cache"
        self.scene_json.write_text(json.dumps({"keys": keys}))


def test_default_fit_skips_a_scene_without_keys_and_caches_by_inputs(tmp_path, monkeypatch):
    import src.core.scene as scene
    monkeypatch.setattr(scene, "paths", lambda slug=None: _Paths(tmp_path, []))
    out = runner.default_fit("key")(runner.Ctx("s"))
    assert out["skipped"] and "no keys" in out["detail"]
    pa = _Paths(tmp_path, [{"id": "k1", "image": "keys/k1.png", "t_s": 1}])
    monkeypatch.setattr(scene, "paths", lambda slug=None: pa)
    runs = []
    monkeypatch.setattr(key_fit, "fit_scene", lambda slug, **k: runs.append(slug) or {"solutions": [{"patch": {}, "mean_iou_before": .5,
                        "mean_iou_after": .5, "score_real": 0}], "start": {"score": 0}, "evaluations": 3})
    step = runner.default_fit("key")
    first = step(runner.Ctx("s"))
    assert not first.get("skipped") and runs == ["s"] and "key-fit" in first["detail"]
    assert step(runner.Ctx("s")).get("cached") and runs == ["s"]                 # same inputs: not fitted again
    pa.scene_json.write_text(json.dumps({"keys": [{"id": "k1", "image": "keys/k1.png", "t_s": 2}]}))
    assert not step(runner.Ctx("s")).get("cached") and runs == ["s", "s"]        # the scene changed: fitted again


def test_default_fit_skips_when_the_gpu_is_busy(tmp_path, monkeypatch):
    import src.core.scene as scene
    pa = _Paths(tmp_path, [{"id": "k1", "image": "keys/k1.png", "t_s": 1}])
    monkeypatch.setattr(scene, "paths", lambda slug=None: pa)
    monkeypatch.setattr(key_fit, "fit_scene", lambda slug, **k: {"gpu_busy": True, "note": "GPU busy"})
    out = runner.default_fit("key")(runner.Ctx("s"))
    assert out["skipped"] and "GPU busy" in out["detail"] and not (pa.cache / "fit.json").exists()
