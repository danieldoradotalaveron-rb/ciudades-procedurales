from __future__ import annotations

import sys
import types

from src.agent import commands


def test_discover_skips_helpers_and_modules_without_name():
    names = [m.NAME for m in commands.discover()]
    assert names == sorted(names)


def test_cli_dispatches_discovered_command(monkeypatch, capsys):
    mod = types.ModuleType("src.agent.commands.zz_probe")
    mod.NAME, mod.HELP, mod.NEEDS_SCENE = "zz-probe", "probe", False
    mod.add_arguments = lambda p: p.add_argument("--x", default="1")
    mod.run = lambda a: print("ran", a.x) or 7
    monkeypatch.setattr(commands, "discover", lambda: [mod])
    from src.cli import main
    assert main(["zz-probe", "--x", "5"]) == 7
    assert "ran 5" in capsys.readouterr().out
