from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.infer import promote, scoring
from src.infer.eval import EvalCase, dataset_version, select_split, split_of
from src.infer.lock import ModelLock
from src.infer.router import Router
from src.infer.schema import SemanticError
from src.infer.telemetry import Telemetry
from src.infer.types import Budget, ModelCandidate

from tests.infer.test_backend_router import _Registry, _SequenceClient, _capability


def row(model: str, valid=1.0, schema=1.0, exact=1.0, p95=1000.0, vram=5000.0, oom=0, attempts=1.0) -> dict:
    return {"model": model, "cases": 30, "valid_rate": valid, "schema_valid_rate": schema, "exact_rate": exact,
            "expected_cases": 30, "latency_p95_ms": p95, "vram_peak_mb": vram, "oom": oom, "timeouts": 0,
            "attempts_per_valid": attempts}


def result(*rows: dict) -> dict:
    return {"models": list(rows), "dataset_version": "abc"}


class _Cap:
    name, affects_scene = "cap", True
    budget = Budget(max_seconds=30.0)


class SplitTests(unittest.TestCase):
    def cases(self, n=100):
        return [EvalCase(input={}, name=f"case-{i}") for i in range(n)]

    def test_split_is_stable_and_about_30_percent(self) -> None:
        cases = self.cases()
        hold = [c for c in cases if split_of(c) == "holdout"]
        self.assertTrue(20 <= len(hold) <= 40)
        self.assertEqual([c.name for c in hold], [c.name for c in select_split(cases, "holdout")])
        self.assertEqual(len(select_split(cases, "dev")) + len(hold), 100)

    def test_explicit_split_wins_and_version_tracks_content(self) -> None:
        self.assertEqual(split_of(EvalCase(input={}, name="x", split="holdout")), "holdout")
        a = self.cases(10)
        self.assertEqual(dataset_version(a), dataset_version(list(reversed(a))))
        b = self.cases(10); b[0] = EvalCase(input={"changed": 1}, name="case-0")
        self.assertNotEqual(dataset_version(a), dataset_version(b))


class ScoringTests(unittest.TestCase):
    def test_filters(self) -> None:
        self.assertEqual(scoring.filters(row("m"), affects_scene=True), [])
        self.assertTrue(scoring.filters(row("m", valid=0.96), affects_scene=True))
        self.assertEqual(scoring.filters(row("m", valid=0.96), affects_scene=False), [])
        self.assertTrue(scoring.filters(row("m", schema=0.99), affects_scene=False))
        self.assertTrue(scoring.filters(row("m", oom=1), affects_scene=False))

    def test_score_is_the_weighted_sum(self) -> None:
        r = row("m", exact=0.8, p95=15000.0, vram=8151.5)
        # quality .8, latency .5, vram .5, stability 1
        self.assertAlmostEqual(scoring.score(r, budget_s=30.0), .55 * .8 + .2 * .5 + .15 * .5 + .1 * 1, places=3)

    def test_smallest_passing_model_wins_even_if_a_bigger_one_scores_more(self) -> None:
        rows = {"small": row("small", exact=0.9), "big": row("big", exact=1.0)}
        self.assertEqual(scoring.pick(rows, {"small": 3, "big": 6}, affects_scene=True), "small")
        rows["small"] = row("small", valid=0.9)
        self.assertEqual(scoring.pick(rows, {"small": 3, "big": 6}, affects_scene=True), "big")
        self.assertIsNone(scoring.pick({"small": row("small", valid=0.5)}, {"small": 3}, affects_scene=True))


class PromoteTests(unittest.TestCase):
    def test_needs_both_splits_and_writes_only_the_winner(self) -> None:
        dev = result(row("small:4b"), row("big:9b"))
        hold = result(row("small:4b", valid=0.9), row("big:9b"))  # the small one fails the holdout
        decision = promote.decide(_Cap(), dev, hold, {"small:4b": 3, "big:9b": 6})
        self.assertEqual(decision["winner"], "big:9b")
        self.assertIn("holdout", decision["verdicts"]["small:4b"]["reasons"][0])
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp, "models.lock.json")
            lock.write_text(json.dumps({"models": {
                "a": {"model": "small:4b", "approved": False, "approved_for": ["cap"]},  # stale approval is revoked
                "b": {"model": "big:9b", "approved": False, "approved_for": []}}}))
            promote.PROMOTIONS_DIR, saved = Path(tmp, "promotions"), promote.PROMOTIONS_DIR
            try:
                record = promote.apply(decision, lock, today="2026-10-25")
            finally:
                promote.PROMOTIONS_DIR = saved
            data = json.loads(lock.read_text())["models"]
            self.assertEqual((data["a"]["approved"], data["b"]["approved_for"]), (False, ["cap"]))
            self.assertTrue(json.loads(record.read_text())["winner"] == "big:9b")


class RoutingTests(unittest.TestCase):
    def test_approved_model_leads_and_semantic_errors_are_labelled(self) -> None:
        lock = ModelLock({"models": {
            "a": {"model": "first", "artifact_size_bytes": 9, "approved": False},
            "b": {"model": "second", "artifact_size_bytes": 3, "approved": True, "approved_for": ["echo"]}}})
        cands = (ModelCandidate("first", "local"), ModelCandidate("second", "local"))
        client = _SequenceClient([{"ok": True}])
        with tempfile.TemporaryDirectory() as tmp:
            router = Router(registry=_Registry(_capability(candidates=cands)), clients={"local": client},
                            telemetry=Telemetry(Path(tmp, "c.jsonl")), lock=lock)
            self.assertEqual(router.run("echo", {}).model, "second")
        self.assertTrue(issubclass(SemanticError, ValueError))


if __name__ == "__main__":
    unittest.main()
