from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.infer.lock import DEFAULT_LOCK, ModelLock
from src.infer.router import Router
from src.infer.telemetry import Telemetry
from src.infer.types import ModelCandidate

from tests.infer.test_backend_router import _Registry, _SequenceClient, _capability

DATA = {
    "runtime": {"name": "ollama", "version": "9.9.9"},
    "models": {"tiny": {"model": "tiny:1b", "digest": "sha256:abc", "quantization": "Q4_K_M"}},
}


class ModelLockTests(unittest.TestCase):
    def test_repository_lock_is_unapproved_and_complete(self) -> None:
        data = json.loads(DEFAULT_LOCK.read_text(encoding="utf-8"))
        self.assertEqual(data["runtime"]["name"], "ollama")
        self.assertTrue(data["runtime"]["version"])
        for alias, item in data["models"].items():
            self.assertTrue(item["digest"].startswith("sha256:"), alias)
            self.assertGreater(item["artifact_size_bytes"], 0, alias)
            self.assertIs(item["approved"], False, alias)  # promotion belongs to the I7 harness

    def test_missing_lock_is_unknown_not_an_error(self) -> None:
        lock = ModelLock.load("/nonexistent/models.lock.json")
        self.assertIsNone(lock.identity("anything")["model_digest"])

    def test_every_call_records_the_pinned_digest(self) -> None:
        candidates = (ModelCandidate("tiny:1b", "local"),)
        with tempfile.TemporaryDirectory() as directory:
            telemetry = Telemetry(Path(directory, "calls.jsonl"))
            router = Router(registry=_Registry(_capability(candidates=candidates)),
                            clients={"local": _SequenceClient([{"ok": True}])},
                            telemetry=telemetry, lock=ModelLock(DATA))
            result = router.run("echo", {})
            event = list(telemetry.events())[0]
        self.assertEqual(result.model_digest, "sha256:abc")
        self.assertEqual((event["model_alias"], event["model_digest"], event["runtime_version"]),
                         ("tiny", "sha256:abc", "9.9.9"))


if __name__ == "__main__":
    unittest.main()
