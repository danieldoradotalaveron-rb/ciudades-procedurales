"""CLAUDE.md and the skills: valid frontmatter, and every cited src/ path exists."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ["new-scene", "place-and-camera", "layout-layers", "look-dev", "timeline-and-text", "soundtrack",
          "deliver", "new-layer"]
DOCS = [ROOT / "CLAUDE.md"] + [ROOT / ".claude/skills" / s / "SKILL.md" for s in SKILLS]


def _frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "missing frontmatter"
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)


@pytest.mark.parametrize("name", SKILLS)
def test_skill_frontmatter(name):
    fm = _frontmatter((ROOT / ".claude/skills" / name / "SKILL.md").read_text())
    assert fm["name"] == name
    assert len(fm["description"]) > 40


def test_all_skill_dirs_listed():
    found = sorted(p.parent.name for p in (ROOT / ".claude/skills").glob("*/SKILL.md"))
    assert found == sorted(SKILLS)


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.parent.name if p.name == "SKILL.md" else p.name)
def test_cited_paths_exist(doc):
    text = doc.read_text()
    paths = set(re.findall(r"(?<![\w.])((?:src|presets|docs|scenes|tests|assets)/[\w./-]*[\w])", text))
    paths = {p for p in paths if "<" not in p}
    missing = sorted(p for p in paths if not (ROOT / p).exists())
    assert not missing, f"{doc.name}: cited paths do not exist: {missing}"


_CMD = re.compile(r"`(?:python -m src\.cli|cli) ([a-z][\w-]*)([^`]*)`")
_HELP: dict = {}


def _help(sub):
    if sub not in _HELP:
        import subprocess
        import sys
        p = subprocess.run([sys.executable, "-m", "src.cli", sub, "--help"], cwd=ROOT, capture_output=True, text=True)
        _HELP[sub] = (p.returncode, p.stdout)
    return _HELP[sub]


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.parent.name if p.name == "SKILL.md" else p.name)
def test_cited_cli_commands_and_flags_exist(doc):
    """Every `python -m src.cli <sub> ... --flag` (or `cli <sub>`) cited in the docs is a real subcommand and flag."""
    bad = []
    for sub, rest in _CMD.findall(doc.read_text()):
        code, out = _help(sub)
        if code != 0:
            bad.append(f"unknown subcommand {sub!r}")
            continue
        bad += [f"{sub} {f}" for f in re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", rest) if f not in out]
    assert not bad, f"{doc.name}: {sorted(set(bad))}"


def test_run_cap_and_layout_order_are_documented():
    from src.agent.runner import MAX_COORD_FRAMES
    text = (ROOT / ".claude/skills/layout-layers/SKILL.md").read_text()
    assert text.index("cli layout") < text.index("plan-change") and "Nunca escribas coordenadas a mano" in text
    for doc in (ROOT / "CLAUDE.md", ROOT / ".claude/skills/deliver/SKILL.md"):
        t = doc.read_text()
        assert f"{MAX_COORD_FRAMES} frames" in t and "--allow-full" in t
