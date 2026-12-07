"""docs/VARIEDAD.md stays true: cited paths exist and its matrices match a recompute from the stored descriptors."""
import itertools
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "VARIEDAD.md"
DESC = ROOT / "docs" / "variedad_descriptores.json"
PATH_RE = re.compile(r"`((?:src|presets|docs|scenes|tests)/[^`\s]*)`")


def _data():
    return json.loads(DESC.read_text())


def test_cited_paths_exist():
    text = DOC.read_text()
    paths = PATH_RE.findall(text)
    assert paths
    for p in paths:
        if any(c in p for c in "*<>") or "..." in p:
            continue
        assert (ROOT / p.split("::")[0]).exists(), p


def test_sheets_exist_and_are_small():
    for n in ("variedad_misma_ciudad.png", "variedad_otras_ciudades.png"):
        f = ROOT / "docs" / n
        assert f.is_file() and f.stat().st_size <= 3_000_000
        assert n in DOC.read_text()


def test_stored_matrices_match_recompute():
    from src.metrics import distinction as D
    d = _data()
    assert d["threshold"] == D.DEFAULT_THRESHOLD
    for name, g in d["groups"].items():
        descs = g["descriptors"]
        assert len(descs) == len(g["labels"]) == len(g["matrix"])
        for i, j in itertools.combinations(range(len(descs)), 2):
            assert abs(D.distance(descs[i], descs[j]) - g["matrix"][i][j]) < 1e-4, (name, i, j)
            assert abs(g["matrix"][i][j] - g["matrix"][j][i]) < 1e-9


def test_doc_matrices_match_descriptors():
    d = _data()
    text = DOC.read_text()
    for name in ("A", "B", "B_round1_baseline"):
        g = d["groups"][name]
        for i, j in itertools.combinations(range(len(g["matrix"])), 2):
            assert f"{g['matrix'][i][j]:.3f}" in text, (name, i, j)
    # summary table: mean distance per group
    for name, g in d["groups"].items():
        m = g["matrix"]
        vals = [m[i][j] for i, j in itertools.combinations(range(len(m)), 2)]
        assert f"{sum(vals) / len(vals):.3f}" in text, name
        assert sum(v < d["threshold"] for v in vals) == int(re.search(
            rf"\| [^|\n]*\| {sum(vals) / len(vals):.3f} \| [^|\n]* \| (\d+) \|", text).group(1)), name
