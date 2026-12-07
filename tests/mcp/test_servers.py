import io
import json
import sys

from src.mcp.catalog import CatalogServer
from src.mcp.base import serve
from src.mcp.pipeline import PipelineServer

PIPELINE = ["status", "validate", "new", "fetch", "layout", "key_fit", "camera_fit", "mood", "planes", "frame",
            "playblast", "render", "post", "evaluate", "plan_change", "apply", "run", "deliver", "version", "versions"]


def fake(code=0, out="", err=""):
    calls = []

    def runner(argv, timeout=None):
        calls.append(argv)
        return code, out, err
    runner.calls = calls
    return runner


def call(server, name, args=None):
    r = server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": name, "arguments": args or {}}})
    return r["result"]["structuredContent"]["result"], r["result"]["isError"]


def test_tool_lists():
    s = PipelineServer(fake())
    names = [t["name"] for t in s.dispatch({"id": 1, "method": "tools/list"})["result"]["tools"]]
    assert names == PIPELINE
    desc = {t["name"]: t["description"] for t in s.TOOLS}
    for n in ("frame", "playblast", "render", "run"):
        assert "Uses the GPU" in desc[n]
    assert "30 frames" in desc["run"] and "allow_full" in desc["run"]
    for n in ("layout", "fetch", "new", "evaluate", "plan_change", "apply", "mood", "planes", "versions"):
        assert "Uses the GPU" not in desc[n]
    assert "Uses the GPU" in desc["key_fit"] and "unless dry" in desc["key_fit"]
    assert "No GPU unless render" in desc["camera_fit"] and "Uses the GPU" in desc["run"]
    assert "Uses the GPU" not in desc["status"]
    c = [t["name"] for t in CatalogServer(fake()).TOOLS]
    assert c == ["search", "get"]


def test_argv_mapping():
    r = fake(out="ok\n")
    s = PipelineServer(r)
    call(s, "frame", {"slug": "x", "frames": "0,5", "stage": "blocking", "no_text": True})
    assert r.calls[-1][1:] == ["-m", "src.cli", "frame", "x", "--frames", "0,5", "--stage", "blocking", "--no-text"]
    call(s, "plan_change", {"slug": "x", "patch": "p.json", "args": ["--extra"]})
    assert r.calls[-1][3:] == ["plan-change", "x", "p.json", "--extra"]
    call(s, "apply", {"slug": "x", "patch": "p.json"})
    assert r.calls[-1][3:] == ["apply", "x", "p.json"]
    call(s, "version", {"notes": "n"})
    assert r.calls[-1][-2:] == ["--notes", "n"]


def test_new_flags():
    r = fake()
    call(PipelineServer(r), "new", {"slug": "s", "keys": "a.png,b.png,c.png", "times": "2.5,8.6,12.4",
                                    "place": "Somewhere", "latlon": "1.5,2.5", "brief": "txt", "region": "r",
                                    "look": "l"})
    assert r.calls[-1][3:] == ["new", "s", "--keys", "a.png,b.png,c.png", "--times", "2.5,8.6,12.4", "--place",
                               "Somewhere", "--latlon", "1.5,2.5", "--brief", "txt", "--region", "r", "--look", "l"]


def test_layout_fetch_run_flags():
    r = fake()
    s = PipelineServer(r)
    call(s, "layout", {"slug": "s"})
    assert r.calls[-1][3:] == ["layout", "s"]
    call(s, "layout", {"slug": "s", "write": True, "out": "p.json", "proportions": "pr.json"})
    assert r.calls[-1][3:] == ["layout", "s", "--out", "p.json", "--proportions", "pr.json", "--write"]
    call(s, "fetch", {"slug": "s", "force": True, "json": True})
    assert r.calls[-1][3:] == ["fetch", "s", "--force", "--json"]
    call(s, "run", {"slug": "s", "until": "render", "frames": "0,10,20-24", "allow_full": True})
    assert r.calls[-1][3:] == ["run", "s", "--until", "render", "--allow-full", "--frames", "0,10,20-24"]
    call(s, "evaluate", {"slug": "s", "ui": "", "no_sheets": True, "json": True, "thresholds": "{}"})
    assert r.calls[-1][3:] == ["evaluate", "s", "--ui", "", "--thresholds", "{}", "--no-sheets", "--json"]


def test_new_flags_mood_landmark_layout():
    r = fake()
    s = PipelineServer(r)
    call(s, "new", {"slug": "s", "keys": "a,b,c", "mood": "grey_vigil", "landmark": "dome/onion_bulbous", "layout": False})
    assert r.calls[-1][3:] == ["new", "s", "--keys", "a,b,c", "--mood", "grey_vigil", "--landmark",
                               "dome/onion_bulbous", "--no-layout"]
    call(s, "new", {"slug": "s", "keys": "a,b,c", "layout": True})
    assert r.calls[-1][-1] == "--layout"
    call(s, "new", {"slug": "s", "keys": "a,b,c"})
    assert "--layout" not in r.calls[-1] and "--no-layout" not in r.calls[-1]


def test_key_fit_camera_fit_mood_planes_versions_flags():
    r = fake()
    s = PipelineServer(r)
    call(s, "key_fit", {"slug": "s", "n": 3, "json": True, "dry": True, "evals": 200, "max_renders": 300, "seed": 7,
                        "out": "p.json", "write": True})
    assert r.calls[-1][3:] == ["key-fit", "s", "--n", "3", "--out", "p.json", "--evals", "200", "--max-renders", "300",
                               "--seed", "7", "--json", "--dry", "--write"]
    call(s, "camera_fit", {"slug": "s", "budget": 100, "n": 2, "render": True, "json": True})
    assert r.calls[-1][3:] == ["camera-fit", "s", "--budget", "100", "--n", "2", "--render", "--json"]
    call(s, "mood", {"slug": "s", "name": "grey_vigil", "seed": 4, "density": 0.5, "write": True})
    assert r.calls[-1][3:] == ["mood", "s", "grey_vigil", "--seed", "4", "--density", "0.5", "--write"]
    call(s, "mood", {"list": True})
    assert r.calls[-1][3:] == ["mood", "--list"]
    call(s, "planes", {"slug": "s", "apply_atmosphere": False, "apply_look": True, "park_planes": True, "write": True})
    assert r.calls[-1][3:] == ["planes", "s", "--write", "--park-planes", "--no-apply-atmosphere", "--apply-look"]
    call(s, "versions", {"slug": "s", "compare": ["v001", "v002"], "no_sheets": True})
    assert r.calls[-1][3:] == ["versions", "s", "--no-sheets", "--compare", "v001", "v002"]
    call(s, "run", {"slug": "s", "fit": "camera", "key_gate": "warn", "no_version": True, "verify_suggestions": True})
    assert r.calls[-1][3:] == ["run", "s", "--fit", "camera", "--key-gate", "warn", "--no-version",
                               "--verify-suggestions"]
    call(s, "evaluate", {"slug": "s", "keys_only": True, "playblast": True, "distinction": False})
    assert r.calls[-1][3:] == ["evaluate", "s", "--keys-only", "--playblast", "--no-distinction"]


def test_schemas_match_cli_flags():
    """Every flag the schemas map to must exist in the real argparse of the subcommand."""
    from src.agent.commands import (apply, camera_fit, evaluate, fetch, key_fit, layout, mood, new, plan_change, planes,
                                    run, versions)
    from src.mcp.pipeline import _FLAG, _TRI, _VALUE
    mods = {"new": new, "fetch": fetch, "layout": layout, "evaluate": evaluate, "run": run,
            "plan_change": plan_change, "apply": apply, "key_fit": key_fit, "camera_fit": camera_fit, "mood": mood,
            "planes": planes, "versions": versions}
    for name in mods:
        pairs = _VALUE.get(name, []) + _FLAG.get(name, [])
        p = _argparse(mods[name])
        have = {o for a in p._actions for o in a.option_strings}
        for _, flag in pairs:
            assert flag in have, (name, flag)
        for _, on, off in _TRI.get(name, []):
            assert on in have and off in have, (name, on, off)
    # --compare takes two values and the mood name is positional
    assert "--compare" in {o for a in _argparse(versions)._actions for o in a.option_strings}
    assert any(a.dest == "name" and not a.option_strings for a in _argparse(mood)._actions)
    fit = next(a for a in _argparse(run)._actions if a.dest == "fit").choices
    gate = next(a for a in _argparse(run)._actions if a.dest == "key_gate").choices
    t = next(t for t in PipelineServer(fake()).TOOLS if t["name"] == "run")["inputSchema"]["properties"]
    assert list(fit) == t["fit"]["enum"] and list(gate) == t["key_gate"]["enum"]
    # every property of every tool is mapped to an argument (or is a positional / pass-through)
    from src.mcp.pipeline import TOOLS
    positional = {"slug", "patch", "name", "args", "frames", "stage", "no_text", "workers", "notes", "compare"}
    for tool in TOOLS:
        n = tool["name"]
        mapped = {k for k, _ in _VALUE.get(n, []) + _FLAG.get(n, [])} | {k for k, _, _ in _TRI.get(n, [])}
        loose = set(tool["inputSchema"]["properties"]) - mapped - positional
        assert not loose, (n, loose)
    assert run.MAX_COORD_FRAMES == 30
    stages = next(a for a in _argparse(run)._actions if a.dest == "until").choices
    t = next(t for t in PipelineServer(fake()).TOOLS if t["name"] == "run")
    assert list(stages) == t["inputSchema"]["properties"]["until"]["enum"]


def _argparse(mod):
    import argparse
    p = argparse.ArgumentParser()
    mod.add_arguments(p)
    return p


def test_json_output_and_failure():
    v, err = call(PipelineServer(fake(out='{"a": 1}')), "status")
    assert v == {"ok": True, "code": 0, "data": {"a": 1}} and not err
    v, err = call(PipelineServer(fake(1, "", "boom")), "render")
    assert v["ok"] is False and v["stderr"] == "boom" and err


def test_unknown_subcommand_is_clear_error():
    r = fake(2, "", "usage: x\nerror: argument cmd: invalid choice: 'evaluate'")
    v, err = call(PipelineServer(r), "evaluate")
    assert v["ok"] is False and "unknown subcommand" in v["error"] and err


def test_long_output_truncated():
    v, _ = call(PipelineServer(fake(out="x" * 10000)), "status")
    assert len(v["stdout"]) < 2000


def test_unknown_tool_and_method():
    s = PipelineServer(fake())
    assert "error" in s.dispatch({"id": 1, "method": "tools/call", "params": {"name": "nope"}})
    assert s.dispatch({"id": 2, "method": "zzz"})["error"]["code"] == -32601
    assert s.dispatch({"method": "notifications/initialized"}) is None


def test_stdio_framing():
    i = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\nnot json\n")
    o = io.StringIO()
    serve(i, o, PipelineServer(fake()))
    lines = [json.loads(x) for x in o.getvalue().splitlines()]
    assert lines[0]["result"]["serverInfo"]["name"] == "pipeline"
    assert lines[1]["error"]["code"] == -32700


def test_catalog_search_and_get(tmp_path):
    r = fake(out='[{"id": "fire"}]')
    s = CatalogServer(r, tmp_path / "catalog")
    v, _ = call(s, "search", {"query": "smoke"})
    assert r.calls[-1][3:] == ["catalog", "--for", "smoke"] and v["data"] == [{"id": "fire"}]
    v, err = call(s, "get", {"id": "fire"})
    assert v["ok"] is False and err
    d = tmp_path / "catalog"
    d.mkdir()
    (d / "layers.json").write_text(json.dumps({"entries": [{"id": "fire", "x": 1}]}))
    (d / "one.json").write_text(json.dumps({"id": "one"}))
    assert call(s, "get", {"id": "fire"})[0]["entry"]["x"] == 1
    assert call(s, "get", {"id": "one"})[0]["entry"] == {"id": "one"}
    assert call(s, "get", {"id": "../etc"})[0]["ok"] is False


def test_mcp_json_registered():
    from src.mcp.base import ROOT
    cfg = json.loads((ROOT / ".mcp.json").read_text())["mcpServers"]
    assert set(cfg) == {"pipeline", "catalog"}
    assert cfg["pipeline"]["args"][-1] == "pipeline"
