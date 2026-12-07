"""docs/GUIA_USUARIO.md: every concrete src/, scenes/, docs/ and presets/ path it cites exists."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "GUIA_USUARIO.md"
PREFIXES = ("src/", "scenes/", "docs/", "presets/")


def _cited():
    text = GUIDE.read_text()
    out = set()
    for tok in re.findall(r"`([^`\n]+)`", text):
        for m in re.findall(r"(?:src|scenes|docs|presets)/[\w./-]+", tok):
            out.add(m.rstrip("."))
    for tgt in re.findall(r"\]\(([^)]+)\)", text):  # markdown links, relative to docs/
        if not tgt.startswith("http"):
            out.add(str((GUIDE.parent / tgt).relative_to(ROOT)))
    return sorted(out)


def test_guide_exists_and_cites_paths():
    assert GUIDE.exists()
    assert len(_cited()) >= 8


def test_every_cited_path_exists():
    missing = []
    for rel in _cited():
        if "<" in rel or "NNN" in rel:  # templated paths (scenes/<slug>/...) are not concrete
            continue
        if not (ROOT / rel).exists():
            missing.append(rel)
    assert not missing, f"paths cited in the guide that do not exist: {missing}"


def test_cited_cli_commands_exist():
    from src.agent.commands import discover
    names = {m.NAME for m in discover()} | {"status", "validate", "catalogue", "frame", "playblast", "render", "post",
                                            "deliver", "version", "clean"}
    text = GUIDE.read_text()
    used = set(re.findall(r"python -m src\.cli ([a-z-]+)", text))
    soon = {"layout"} - names  # still to come; drops out of the set once it exists
    assert not (used - names - soon), used - names - soon
    assert not (used & soon), "commands marked 'próximamente' must not be used as if they existed"
