"""Evaluation harness of the prompt parser (G5): the same cases score the rules parser and any local model.

A case is ``{"name", "input": {"prompt"}, "expected": {"terms", "landmark", "props", "events", "behaviours", "water"?}}``.
The unit of comparison is an *item* (term:x, landmark:x, prop:kind:id, event:x, behaviour:x, water:x); precision, recall and
F1 are micro-averaged over all cases. ``dev`` cases may be used to tune the rules; ``held`` cases may not.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from .intent import Intent
from .lexicon import find_terms

CASES = Path(__file__).resolve().parents[2] / "tests" / "grammar" / "data" / "parse_cases.jsonl"


def load_cases(path: Path | str = CASES) -> list[dict]:
    return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]


def items_of_intent(it: Intent, with_water: bool) -> set[str]:
    out = {f"term:{h['id']}" for h in find_terms(" ".join(it.adjectives))}
    if it.world.landmark.family:
        out.add(f"landmark:{it.world.landmark.family}")
    out |= {f"prop:{p.kind}:{p.id}" for p in it.props}
    out |= {f"event:{e.recipe}" for e in it.events}
    out |= {f"behaviour:{b}" for b in it.motion.behaviours}
    if with_water:
        out.add(f"water:{it.world.water}")
    return out


def items_of_expected(exp: dict) -> set[str]:
    out = {f"term:{t}" for t in exp["terms"]}
    if exp.get("landmark"):
        out.add(f"landmark:{exp['landmark']}")
    out |= {f"prop:{p}" for p in exp["props"]}
    out |= {f"event:{e}" for e in exp["events"]}
    out |= {f"behaviour:{b}" for b in exp["behaviours"]}
    if "water" in exp:
        out.add(f"water:{exp['water']}")
    return out


def score(parser: Callable[[str], Intent], cases: list[dict]) -> dict:
    tp = fp = fn = 0
    exact = 0
    rows = []
    for c in cases:
        exp = items_of_expected(c["expected"])
        try:
            got = items_of_intent(parser(c["input"]["prompt"]), "water" in c["expected"])
            error = None
        except Exception as e:             # a failing parse is a miss, never a crash of the harness
            got, error = set(), str(e)
        t, f_p, f_n = len(exp & got), len(got - exp), len(exp - got)
        tp, fp, fn = tp + t, fp + f_p, fn + f_n
        exact += exp == got
        rows.append({"name": c["name"], "missing": sorted(exp - got), "extra": sorted(got - exp), **({"error": error} if error else {})})
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    return {"cases": len(cases), "precision": round(p, 4), "recall": round(r, 4), "f1": round(2 * p * r / (p + r), 4) if p + r else 0.0,
            "exact": exact, "rows": rows}


def score_split(parser: Callable[[str], Intent], cases: list[dict] | None = None) -> dict:
    cases = cases or load_cases()
    return {"dev": score(parser, [c for c in cases if c["name"].startswith("dev")]),
            "held": score(parser, [c for c in cases if c["name"].startswith("held")]),
            "all": score(parser, cases)}
