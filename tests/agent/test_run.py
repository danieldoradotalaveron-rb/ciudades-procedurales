from __future__ import annotations

import json

import pytest

from src.agent import runner
from src.agent.commands import fetch as fetchmod


class World:
    """A fake scene on disk: plan entries point at tmp dirs; steps record what they were asked to do."""

    def __init__(self, tmp_path, n=40):
        self.n = n
        self.dirs = {"render": tmp_path / "aov", "post": tmp_path / "post"}
        for d in self.dirs.values():
            d.mkdir()
        self.calls = []
        self.encode_cached = 0
        self.findings = []

    def plan(self):
        out = {}
        for st, ext in (("render", ".npz"), ("post", ".png")):
            have = sum((self.dirs[st] / f"f{i:04d}{ext}").exists() for i in range(self.n))
            out[st] = {"key": f"k{st}", "path": self.dirs[st], "cached": have, "of": self.n}
        out["encode"] = {"key": "ke", "path": None, "cached": self.encode_cached, "of": 1}
        return out

    def steps(self):
        def mk(name, **ret):
            def fn(ctx):
                self.calls.append((name, list(ctx.todo)))
                if name == "render":
                    for f in ctx.todo:
                        (self.dirs["render"] / f"f{f:04d}.npz").write_text("x")
                if name == "post":
                    for f in ctx.todo:
                        (self.dirs["post"] / f"f{f:04d}.png").write_text("x")
                if name == "evaluate":
                    return {"findings": self.findings}
                return dict(ret)
            return fn
        return {s: mk(s) for s in runner.STAGES}

    def run(self, until, **kw):
        return runner.run_chain("s", until, self.steps(), self.plan, **kw)


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


def names(w):
    return [c[0] for c in w.calls]


def test_order_and_until(w):
    rep = w.run("playblast")
    assert names(w) == ["validate", "fetch", "playblast"] and rep["ok"] and rep["exit"] == 0
    assert [s["stage"] for s in rep["stages"]] == ["validate", "fetch", "playblast"]
    assert all("seconds" in s for s in rep["stages"])


def test_unknown_stage(w):
    with pytest.raises(ValueError):
        w.run("bogus")


def test_full_render_refused_without_allow_full(w):
    rep = w.run("render")
    assert rep["exit"] == 2 and rep["stopped_at"] == "render" and "--allow-full" in rep["explanation"]
    assert "render" not in names(w)


def test_allow_full_and_cache_skip(w):
    rep = w.run("post", allow_full=True)
    assert rep["ok"] and ("render", list(range(40))) in w.calls
    w.calls.clear()
    rep = w.run("post", allow_full=True)
    assert [s["status"] for s in rep["stages"][-2:]] == ["cached", "cached"]
    assert "render" not in names(w) and "post" not in names(w)


def test_partial_frames_within_cap_and_resume(w):
    rep = w.run("post", frames=[0, 1, 2])
    assert rep["ok"] and ("render", [0, 1, 2]) in w.calls and ("post", [0, 1, 2]) in w.calls
    w.calls.clear()
    w.run("post", frames=[1, 2, 3])
    assert ("render", [3]) in w.calls


def test_explicit_frames_over_cap_refused(w):
    rep = w.run("render", frames=list(range(31)))
    assert rep["exit"] == 2


def test_stop_at_gate_with_explanation_and_plan_change(w):
    w.findings = [{"severity": "alta", "component": "camera", "finding": "landmark out of frame",
                   "requires": ["render:0,10", "post"], "suggestion": {"camera": {"from": {"distance_m": 1200}}}},
                  {"severity": "baja", "component": "grading", "finding": "dull"}]
    asked = []
    rep = w.run("deliver", allow_full=True, plan_change_fn=lambda slug, patch: asked.append(patch) or
                {"stages": ["render", "post"], "frames": 40, "seconds": 90.0})
    assert rep["exit"] == 1 and rep["stopped_at"] == "evaluate" and "landmark out of frame" in rep["explanation"]
    assert "deliver" not in names(w)
    assert rep["suggested_change"]["patch"] == {"camera": {"from": {"distance_m": 1200}}} and asked
    text = runner.format_report(rep)
    assert "suggested plan-change" in text and '"stage": "evaluate"' in text


def test_gate_without_suggestion_has_no_patch(w):
    w.findings = [{"severity": "alta", "component": "keys", "finding": "iou low", "requires": ["render:0,0"]}]
    rep = w.run("evaluate", allow_full=True)
    assert rep["exit"] == 1 and rep["suggested_change"]["patch"] is None


def test_validate_failure_stops_first(w):
    steps = w.steps()
    steps["validate"] = lambda ctx: {"ok": False, "detail": "bad scene"}
    rep = runner.run_chain("s", "deliver", steps, w.plan)
    assert rep["stopped_at"] == "validate" and rep["explanation"] == "bad scene" and len(rep["stages"]) == 1


def test_deliver_refused_on_partial_sequence(w):
    rep = w.run("deliver", frames=[0, 1])
    assert rep["stopped_at"] == "deliver" and "partial" in rep["explanation"]


def test_parse_frames():
    assert runner.parse_frames("0,3-5") == [0, 3, 4, 5] and runner.parse_frames(None) is None


# ----------------------------------------------------------------------------- fetch
@pytest.fixture
def scene(tmp_path, monkeypatch):
    from src.core import scene as sc
    root = tmp_path / "sc"
    (root / "data").mkdir(parents=True)
    spec = {"place": {"relief": {"type": "dem", "sources": ["copernicus-glo-30"]}}}
    (root / "scene.json").write_text(json.dumps(spec))
    p = type("P", (), {"slug": "sc", "scene_json": root / "scene.json", "features": root / "data" / "features_local.json"})()
    monkeypatch.setattr(sc, "paths", lambda slug=None: p)
    monkeypatch.setattr(fetchmod, "_relief_spec", lambda p: spec["place"]["relief"])
    return p


def test_fetch_idempotent(scene):
    osm, dem = [], []

    def osm_fn(slug, force):
        osm.append(slug)
        scene.features.write_text(json.dumps({"buildings": [1, 2], "land": [1]}))

    state = {"have": False}

    def dem_fn(slug):
        dem.append(slug)
        was, state["have"] = state["have"], True
        return {"status": "cached" if was else "fetched", "source": "X", "license": "L"}

    r1 = fetchmod.fetch_scene("sc", osm_fn=osm_fn, dem_fn=dem_fn)
    assert r1["osm"]["status"] == "fetched" and r1["osm"]["features"] == {"buildings": 2, "land": 1}
    assert r1["dem"]["status"] == "fetched" and not fetchmod.all_cached(r1)
    r2 = fetchmod.fetch_scene("sc", osm_fn=osm_fn, dem_fn=dem_fn)
    assert r2["osm"]["status"] == "cached" and r2["dem"]["status"] == "cached" and fetchmod.all_cached(r2)
    assert osm == ["sc"]                                  # the second pass did not query OSM again
    fetchmod.fetch_scene("sc", force=True, osm_fn=osm_fn, dem_fn=dem_fn)
    assert osm == ["sc", "sc"]


def test_fetch_analytic_relief_has_no_dem(scene, monkeypatch):
    monkeypatch.setattr(fetchmod, "_relief_spec", lambda p: {"type": "analytic"})
    scene.features.write_text("{}")
    r = fetchmod.fetch_scene("sc", osm_fn=lambda *a: 1 / 0, dem_fn=lambda s: 1 / 0)
    assert r["dem"]["status"] == "analytic" and fetchmod.all_cached(r)


def test_playblast_findings_gate_before_render(w):
    steps = w.steps()
    steps["playblast"] = lambda ctx: {"findings": [{"severity": "alta", "component": "keys", "finding": "k1 does not read",
                                                    "requires": ["playblast", "render:75"],
                                                    "suggestion": {"camera": {"vfov_deg": 30}}}]}
    rep = runner.run_chain("s", "deliver", steps, w.plan, allow_full=True)
    assert rep["exit"] == 1 and rep["stopped_at"] == "playblast" and "before paying for the render" in rep["explanation"]
    assert rep["suggested_change"]["patch"] == {"camera": {"vfov_deg": 30}}
    assert "render" not in names(w)
    steps["playblast"] = lambda ctx: {"findings": [{"severity": "media", "component": "timeline", "finding": "dead", "requires": []}]}
    assert runner.run_chain("s", "playblast", steps, w.plan)["ok"]


def test_fetch_passes_the_slug_to_fetch_osm_with_scene_flag(monkeypatch):
    # fetch_osm only accepts `--scene <slug>`; a positional slug fails with "unrecognized arguments"
    from src.agent.commands import fetch
    seen = {}
    monkeypatch.setattr(fetch.subprocess, "run", lambda cmd, **kw: seen.setdefault("cmd", cmd))
    fetch._osm_subprocess("some-scene", force=True)
    cmd = seen["cmd"]
    assert cmd[cmd.index("src.geography.fetch_osm") + 1:] == ["--scene", "some-scene", "--force"]


def test_gate_never_applies_an_unvalidated_camera_patch(w):
    from src.agent import runner
    f = {"component": "keys", "finding": "x", "severity": "alta", "requires": ["render"], "validated": False,
         "suggestion": {"camera": {"look_at": {"z_m": 129.8}}}}
    assert runner._suggestion([f]) == (None, None)
    ok = {**f, "validated": True}
    assert runner._suggestion([ok])[0] == f["suggestion"]


# ----------------------------------------------------------------------------------------------- findings of the blind test
def _gate_findings(component="camera"):
    return [{"severity": "alta", "component": component, "finding": "x", "requires": ["playblast"],
             "suggestion": {"camera": {"from": {"distance_m": 5}}}}]


def _with_findings(w, findings):
    steps = w.steps()
    steps["playblast"] = lambda ctx: {"findings": findings}
    return steps


def test_failing_plan_change_is_reported_not_raised(w):
    def boom(slug, patch):
        raise ValueError("placement {...}: no candidate ground in view")
    rep = runner.run_chain("s", "playblast", _with_findings(w, _gate_findings()), w.plan, plan_change_fn=boom)
    assert rep["exit"] == 1 and rep["stopped_at"] == "playblast"
    assert "suggested fix could not be planned: placement" in rep["suggested_change"]["plan"]["error"]
    assert "suggested fix could not be planned" in runner.format_report(rep)


def test_key_gate_modes(w):
    f = _gate_findings("keys")
    rep = runner.run_chain("s", "playblast", _with_findings(w, f), w.plan)
    assert rep["exit"] == 1
    rep = runner.run_chain("s", "playblast", _with_findings(w, f), w.plan, key_gate="warn")
    assert rep["ok"] and rep["stages"][-1]["key_warnings"] == ["x"]
    assert "warning (key gate = warn" in runner.format_report(rep)
    rep = runner.run_chain("s", "playblast", _with_findings(w, f), w.plan, key_gate="off")
    assert rep["ok"] and "key_warnings" not in rep["stages"][-1]
    # other blocking findings still stop in warn mode
    rep = runner.run_chain("s", "playblast", _with_findings(w, _gate_findings("camera") + f), w.plan, key_gate="warn")
    assert rep["exit"] == 1
    with pytest.raises(ValueError):
        runner.run_chain("s", "playblast", w.steps(), w.plan, key_gate="nope")


@pytest.mark.parametrize("text,expected", [("keys: PROVISIONAL", True), ("(provisional keys)", True),
                                           ("Llaves provisionales", True), ("real silhouettes", False), ("", False)])
def test_provisional_marker(text, expected):
    assert runner.brief_marks_provisional(text) is expected


def test_run_command_picks_warn_for_provisional_brief(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace
    from src.agent.commands import run as cmd
    import src.core.scene as core
    (tmp_path / "brief.md").write_text("Blind test (provisional keys)\n")
    monkeypatch.setattr(core, "paths", lambda slug: SimpleNamespace(root=tmp_path))
    assert cmd._key_gate(SimpleNamespace(slug="s", key_gate=None)) == "warn"
    assert cmd._key_gate(SimpleNamespace(slug="s", key_gate="error")) == "error"
    (tmp_path / "brief.md").write_text("Real keys\n")
    assert cmd._key_gate(SimpleNamespace(slug="s", key_gate=None)) == "error"
