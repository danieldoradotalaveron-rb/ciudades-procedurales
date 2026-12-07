"""Versions and A/B inside the loop: auto notes, version on deliver, comparison, `cli versions`. No GPU, no scene on disk."""
from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image

from src.agent import runner, versions
from src.core.scene import ScenePaths


def ev(post, alta=0, media=0, iou=(0.5,), motion=0.01, hook=0.01, extra_types=()):
    findings = [{"severity": "alta", "component": "camera", "evidence": {"metric": "iou", "frames": [0, 1]}}] * alta
    findings += [{"severity": "media", "component": t, "evidence": {"metric": "m", "frames": [0, 1]}} for t in extra_types]
    findings += [{"severity": "media", "component": "text", "evidence": {"metric": "ui", "frames": [0, 1]}}] * media
    return {"post_key": post, "fps": 30.0, "frames": 12,
            "summary": {"findings": len(findings), "by_severity": {"alta": alta, "media": len(findings) - alta, "baja": 0}},
            "findings": findings, "curves": {"motion_energy": [motion] * 12}, "hook": {"motion": hook, "contrast": 0.1},
            "keys": [{"id": f"k{i}", "t_s": 0.1 * (i + 1), "iou": v} for i, v in enumerate(iou)]}


def FULL(post):
    return {"render": "r" + post, "post": post, "loops": "l", "audio": "a", "encode": "e"}


def png_dir(d, n=12, value=100):
    d.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        Image.fromarray(np.full((16, 9, 3), value + i, np.uint8)).save(d / f"f{i:04d}.png")


def make_version(p, name, post, evaluation=None, frames=True, notes="", created="2026-10-01T10:00:00"):
    d = p.root / "versions" / name
    d.mkdir(parents=True)
    keys = {"render": "r" + post, "post": post, "loops": "l", "audio": "a", "encode": "e"}
    (d / "version.json").write_text(json.dumps({"version": name, "git": "abcdef123456", "keys": keys, "created": created}))
    (d / "notes.md").write_text(notes)
    if evaluation:
        (p.root / "evaluations").mkdir(exist_ok=True)
        (p.root / "evaluations" / f"{post}.json").write_text(json.dumps(evaluation))
    if frames:
        png_dir(p.renders / "post" / post, value=40 if name == "v001" else 90)
    return d


@pytest.fixture
def p(tmp_path):
    return ScenePaths("fake", tmp_path / "fake")


def test_compare_evals_improvements_and_regressions():
    c = versions.compare_evals(ev("a", alta=2, iou=(0.4, 0.8)), ev("b", alta=0, media=1, iou=(0.7, 0.6), motion=0.02))
    assert c["severity"]["alta"]["delta"] == -2
    assert c["finding_types"]["camera/iou"] == {"a": 2, "b": 0, "delta": -2}
    assert c["keys"]["k0"]["delta"] == 0.3 and c["keys"]["k1"]["delta"] == -0.2
    assert any("k0" in s for s in c["improved"]) and any("k1" in s for s in c["regressed"])
    assert c["motion"]["delta"] > 0


def test_format_compare_at_most_12_lines():
    many = ev("a", iou=tuple([0.1] * 9), extra_types=[f"c{i}" for i in range(9)])
    c = versions.compare_evals(many, ev("b", iou=tuple([0.9] * 9)))
    text = versions.format_compare(c, notes=["n1", "n2", "n3"], sheet="evaluations/x.png")
    assert len(text.splitlines()) <= 12


def test_sheet_frames_keys_plus_three_even():
    fr = versions.sheet_frames_for([{"t_s": 0.1}, {"t_s": 0.2}], 30.0, 12)
    assert fr == sorted(set(fr)) and {3, 6}.issubset(fr) and len(fr) == 4 and max(fr) < 12


def test_compare_versions_writes_json_and_sheet(p):
    make_version(p, "v001", "pa", ev("pa", alta=1))
    make_version(p, "v002", "pb", ev("pb", alta=0))
    res = versions.compare_versions(p, "v001", "v002")
    assert (p.root / res["path"]).name == "compare_v001_v002.json"
    assert res["sheet"] and (p.root / res["sheet"]).exists() and res["compare"]["severity"]["alta"]["delta"] == -1
    assert "v001 -> v002" in versions.summary_of(res)


def test_previous_version_without_frames_says_so(p):
    make_version(p, "v001", "pa", ev("pa"), frames=False)
    res = versions.compare_versions(p, "v001", None, current_eval=ev("pb"), current_keys=FULL("pb"))
    assert res["sheet"] is None and any("no frames" in n for n in res["notes"]) and res["compare"] is not None
    assert res["b"] == "current"


def test_missing_evaluation_does_not_fail(p):
    make_version(p, "v001", "pa", None, frames=False)
    make_version(p, "v002", "pb", None, frames=False)
    res = versions.compare_versions(p, "v001", "v002")
    assert res["compare"] is None and any("no evaluation" in n for n in res["notes"])


def test_evaluation_inside_version_folder_wins(p):
    d = make_version(p, "v001", "pa", ev("pa", alta=5), frames=False)
    (d / "evaluation.json").write_text(json.dumps(ev("pa", alta=1)))
    assert versions.load_evaluation(p, versions.load_version(p, "v001"))["summary"]["by_severity"]["alta"] == 1


def test_previous_version_skips_same_post_key(p):
    make_version(p, "v001", "pa")
    make_version(p, "v002", "pb")
    assert versions.previous_version(p, "pb") == "v001" and versions.previous_version(p, "pc") == "v002"
    assert versions.previous_version(p, "pa") == "v002"


def test_unknown_version_raises_keyerror(p):
    make_version(p, "v001", "pa")
    with pytest.raises(KeyError):
        versions.compare_versions(p, "v001", "v009")


def test_list_versions_and_format(p):
    make_version(p, "v001", "pa", ev("pa", alta=1), notes="first cut\nmore")
    make_version(p, "v002", "pb", None)
    rows = versions.list_versions(p)
    assert [r["version"] for r in rows] == ["v001", "v002"] and rows[0]["findings"]["alta"] == 1 and rows[1]["findings"] is None
    text = versions.format_list("fake", rows)
    assert "v001" in text and "first cut" in text and "not evaluated" in text
    assert "no versions yet" in versions.format_list("fake", [])


def test_auto_notes(p):
    make_version(p, "v001", "pa")
    (p.root / "brief.md").write_text('# Brief\n\n## Changes\n\n### Change 2026-10-02 10:00\n\nStages redone: post, loops.\n\n'
                                     '```json\n{"grading": {"exposure": 1}}\n```\n')
    keys = {"render": "rpa", "post": "pz", "loops": "l", "audio": "a", "encode": "e"}
    text = versions.auto_notes(p, keys, [{"severity": "alta"}, {"severity": "baja"}], "v001")
    assert "post" in text.split("changed since v001:")[1].splitlines()[0] and "Findings: 2 (alta 1, media 0, baja 1)" in text
    assert "grading" in text and "post, loops" in text
    assert "First version." in versions.auto_notes(p, keys, None, None) and "not evaluated" in versions.auto_notes(p, keys, None, None)


def test_create_version_calls_pipeline_and_never_overwrites(p, monkeypatch):
    make_version(p, "v001", "pa", ev("pa"))
    monkeypatch.setattr(versions, "_current_keys", lambda _p: {"render": "r", "post": "pb", "loops": "l", "audio": "a", "encode": "e"})
    seen = {}

    def fake_version(notes):
        d = p.root / "versions" / f"v{len(versions.version_names(p)) + 1:03d}"
        d.mkdir()
        seen["notes"] = notes
        return d
    before = (p.root / "versions" / "v001" / "version.json").read_text()
    d = versions.create_version(p, [], version_fn=fake_version, evaluation=ev("pb"))
    assert d.name == "v002" and "Stage keys changed since v001" in seen["notes"] and (d / "evaluation.json").exists()
    assert (p.root / "versions" / "v001" / "version.json").read_text() == before
    assert not (p.root / "versions" / "v001" / "evaluation.json").exists()


# ----------------------------------------------------------------------------- run
def test_run_creates_version_only_on_successful_deliver():
    from tests.agent.test_run import World
    import pathlib, tempfile
    with tempfile.TemporaryDirectory() as t:
        w = World(pathlib.Path(t))
        got = []
        rep = w.run("deliver", allow_full=True, version_fn=lambda slug, f: got.append((slug, f)) or "v001")
        assert rep["version"] == "v001" and got == [("s", [])]
        assert "version v001 created" in runner.format_report(rep)
        rep = w.run("evaluate", allow_full=True, version_fn=lambda *a: got.append("no") or "v002")
        assert rep["version"] is None and got == [("s", [])]
        w.findings = [{"severity": "alta", "component": "x", "finding": "f", "requires": []}]
        rep = w.run("deliver", allow_full=True, version_fn=lambda *a: got.append("no") or "v003")
        assert rep["version"] is None and rep["exit"] == 1
        rep = w.run("deliver", allow_full=True)
        assert rep["version"] is None


def test_version_failure_does_not_fail_delivery(tmp_path):
    from tests.agent.test_run import World
    w = World(tmp_path)

    def boom(*a):
        raise RuntimeError("disk full")
    rep = w.run("deliver", allow_full=True, version_fn=boom)
    assert rep["ok"] and rep["exit"] == 0 and "disk full" in rep["version_error"]
    assert "no version was made" in runner.format_report(rep)


def test_run_command_no_version_flag(monkeypatch, capsys):
    from src.agent.commands import run as runcmd
    from src.cli import main
    seen = {}
    monkeypatch.setattr(runner, "run_chain", lambda *a, **k: seen.update(k) or
                        {"scene": "s", "until": "deliver", "stages": [], "ok": True, "stopped_at": None, "exit": 0,
                         "explanation": None, "suggested_change": None, "version": None})
    monkeypatch.setattr("src.pipeline.run.plan", lambda slug: {})
    monkeypatch.setattr("src.core.scene.set_scene", lambda slug: None)
    assert main(["run", "fake", "--until", "deliver", "--no-version"]) == 0 and seen["version_fn"] is None
    assert main(["run", "fake", "--until", "deliver"]) == 0 and seen["version_fn"] is runner.default_version


# ----------------------------------------------------------------------------- cli versions
def test_cli_versions_list_and_compare(p, monkeypatch, capsys):
    make_version(p, "v001", "pa", ev("pa", alta=1))
    make_version(p, "v002", "pb", ev("pb"))
    monkeypatch.setattr("src.agent.commands.versions.paths", lambda slug=None: p, raising=False)
    monkeypatch.setattr("src.core.scene.paths", lambda slug=None: p)
    from src.agent.commands import versions as cmd

    class A:
        slug = "fake"
        compare = None
        no_sheets = False
        json = False
    assert cmd.run(A) == 0 and "v002" in capsys.readouterr().out
    A.compare = ["v001", "v002"]
    assert cmd.run(A) == 0 and "improved" in capsys.readouterr().out
    A.compare = ["v001", "v077"]
    assert cmd.run(A) == 1


def test_evaluate_compare_hook_uses_previous_version(p):
    from src.agent.evaluate import _compare_with_previous, format_summary
    make_version(p, "v001", "pa", ev("pa", alta=1))
    cur = ev("pb")
    png_dir(p.renders / "post" / "pb")
    out = _compare_with_previous(p, cur, FULL("pb"), True)
    assert out["compare"]["against"] == "v001" and out["ab_against"] == "v001" and "ab" in out["sheets"]
    assert len(out["compare"]["summary"].splitlines()) <= 12
    assert _compare_with_previous(p, cur, FULL("pa"), True) == {}


def test_auto_notes_reads_compact_brief_entry(p):
    make_version(p, "v001", "pa")
    (p.root / "brief.md").write_text("# Brief\n\n## Changes\n\n### Change 2026-10-02 10:00\n\nStages redone: render, post.\n\n"
                                     "- Command: layout\n- Touched: 5 key(s) in 2 block(s): layers (3 keys: fire, smoke); camera (2 keys: from)\n"
                                     "- Full patch: `patches/x-layout.json`\n")
    keys = {"render": "r", "post": "pz", "loops": "l", "audio": "a", "encode": "e"}
    text = versions.auto_notes(p, keys, None, "v001")
    assert "patch on layers, camera" in text and "render, post" in text
