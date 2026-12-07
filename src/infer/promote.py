"""Promotion: the smallest model that passes dev AND holdout becomes ``approved`` for the capability in the lock."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

from . import scoring
from .lock import DEFAULT_LOCK

PROMOTIONS_DIR = Path(__file__).with_name("evals") / "promotions"


def decide(capability: Any, dev: dict[str, Any], holdout: dict[str, Any], sizes: dict[str, int]) -> dict[str, Any]:
    """Pure decision: per-model verdicts on both splits, scores on the holdout, and the winner (or None)."""

    budget_s = capability.budget.max_seconds
    by = lambda result: {row["model"]: row for row in result["models"]}  # noqa: E731
    dev_rows, hold_rows = by(dev), by(holdout)
    verdicts: dict[str, Any] = {}
    passing: dict[str, dict[str, Any]] = {}
    for model, hold in hold_rows.items():
        reasons = [f"holdout: {r}" for r in scoring.filters(hold, affects_scene=capability.affects_scene)]
        if model in dev_rows:
            reasons += [f"dev: {r}" for r in scoring.filters(dev_rows[model], affects_scene=capability.affects_scene)]
        else:
            reasons.append("dev: not evaluated")
        verdicts[model] = {"passes": not reasons, "reasons": reasons, "holdout_score": scoring.score(hold, budget_s=budget_s),
                           "components": scoring.components(hold, budget_s=budget_s)}
        if not reasons:
            passing[model] = hold
    winner = scoring.pick(passing, sizes, affects_scene=capability.affects_scene)
    return {"capability": capability.name, "winner": winner, "verdicts": verdicts,
            "dataset_version": {"dev": dev.get("dataset_version"), "holdout": holdout.get("dataset_version")},
            "affects_scene": capability.affects_scene, "threshold": scoring.threshold(capability.affects_scene)}


def apply(decision: dict[str, Any], lock_path: str | Path | None = None, today: str | None = None) -> Path:
    """Write the decision into the lock (only the winner is approved for the capability) and keep the evidence."""

    path = Path(lock_path or DEFAULT_LOCK)
    data = json.loads(path.read_text(encoding="utf-8"))
    cap = decision["capability"]
    for entry in data["models"].values():
        entry["approved_for"] = [c for c in entry.get("approved_for", []) if c != cap]
        if entry["model"] == decision["winner"]:
            entry["approved_for"].append(cap)
            entry["approved_for"].sort()
        entry["approved"] = bool(entry["approved_for"])
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    PROMOTIONS_DIR.mkdir(parents=True, exist_ok=True)
    record = PROMOTIONS_DIR / f"{cap}.json"
    record.write_text(json.dumps({**decision, "date": today or datetime.date.today().isoformat()},
                                 indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return record
