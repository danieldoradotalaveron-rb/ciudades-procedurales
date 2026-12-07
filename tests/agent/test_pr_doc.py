"""docs/PR_GENERATOR.md only cites paths that exist in the repository."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "PR_GENERATOR.md"
PATH_RE = re.compile(r"`((?:src|presets|docs|scenes)/[^`\s]*)`")


def _cited():
    out = set()
    for raw in PATH_RE.findall(DOC.read_text(encoding="utf-8")):
        p = raw.rstrip(".,;:")
        if any(c in p for c in "<>*{}") or "..." in p:
            continue
        out.add(p)
    return sorted(out)


def test_doc_exists_and_cites_paths():
    assert DOC.is_file()
    assert len(_cited()) > 20


def test_every_cited_path_exists():
    missing = [p for p in _cited() if not (ROOT / p).exists()]
    assert not missing, missing
