from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.infer.backend import BackendError
from src.infer.breaker import CircuitBreaker
from src.infer.errors import InferenceUnavailable
from src.infer.lock import ModelLock
from src.infer.resource_manager import ResourceManager
from src.infer.router import Router
from src.infer.telemetry import Telemetry
from src.infer.types import ModelCandidate

from tests.infer.test_backend_router import _Registry, _SequenceClient, _capability
from tests.infer.test_resource_manager import LOCK, FakeRuntime

CAND = (ModelCandidate("small:4b", "local"),)


class _LoadingRuntime(FakeRuntime):
    def load(self, model: str, keep_alive: str = "60s", timeout_s: float = 60.0) -> None:
        self.loads = getattr(self, "loads", 0) + 1
        super().load(model)


class BreakerTests(unittest.TestCase):
    def test_opens_after_three_failures_then_half_open(self) -> None:
        now = [0.0]
        b = CircuitBreaker(clock=lambda: now[0])
        for _ in range(3):
            b.record_failure("ollama")
        self.assertFalse(b.allow("ollama"))
        now[0] = 61
        self.assertTrue(b.allow("ollama"))   # one trial
        self.assertFalse(b.allow("ollama"))  # ...only one
        b.record_failure("ollama")           # trial failed: open again
        self.assertEqual(b.state("ollama"), "open")
        now[0] = 125
        self.assertTrue(b.allow("ollama"))
        b.record_success("ollama")
        self.assertEqual(b.state("ollama"), "closed")

    def test_old_failures_leave_the_window(self) -> None:
        now = [0.0]
        b = CircuitBreaker(clock=lambda: now[0])
        b.record_failure("k"); b.record_failure("k")
        now[0] = 400
        b.record_failure("k")
        self.assertTrue(b.allow("k"))


class RouterRobustTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.rt = _LoadingRuntime()
        self.manager = ResourceManager(self._tmp.name, backend=self.rt, vram=self.rt, lock=LOCK, poll_s=0.001)
        self.telemetry = Telemetry(Path(self._tmp.name, "calls.jsonl"))

    def router(self, client: _SequenceClient, **kw) -> Router:
        return Router(registry=_Registry(_capability(candidates=CAND)), clients={"local": client},
                      telemetry=self.telemetry, lock=LOCK, manager=self.manager, **kw)

    def test_cold_call_loads_under_its_own_clock_and_releases_the_lease(self) -> None:
        result = self.router(_SequenceClient([{"ok": True}])).run("echo", {})
        self.assertEqual(self.rt.loads, 1)
        self.assertGreaterEqual(result.load_ms, 0)
        self.assertEqual(self.manager.snapshot()["holders"], {})
        event = list(self.telemetry.events())[0]
        self.assertIn("queue_ms", event); self.assertIn("vram_after_mb", event)

    def test_render_active_is_unavailable_without_calling_the_model(self) -> None:
        client = _SequenceClient([{"ok": True}])
        with self.manager.acquire_full_render("render", 12000):
            with self.assertRaises(InferenceUnavailable) as ctx:
                self.router(client).run("echo", {})
        self.assertEqual(ctx.exception.reason, "render_active")
        self.assertEqual(client.calls, 0)
        self.assertTrue(ctx.exception.as_dict()["unavailable"])

    def test_breaker_opens_after_three_unreachable_calls(self) -> None:
        client = _SequenceClient([BackendError("down", "unreachable")] * 3)
        router = self.router(client)
        with self.assertRaises(InferenceUnavailable) as first:
            router.run("echo", {})
        self.assertEqual(first.exception.reason, "backend_down")
        with self.assertRaises(InferenceUnavailable) as second:
            router.run("echo", {})
        self.assertEqual(second.exception.reason, "circuit_open")
        self.assertEqual(client.calls, 3)  # the second request never reached the backend

    def test_oom_unloads_and_does_not_retry(self) -> None:
        client = _SequenceClient([BackendError("cuda out of memory", "oom"), {"ok": True}])
        with self.assertRaises(InferenceUnavailable) as ctx:
            self.router(client).run("echo", {})
        self.assertEqual((ctx.exception.reason, client.calls, self.rt.loaded_models()), ("oom", 1, []))

    def test_queue_full_is_backpressure(self) -> None:
        with self.manager._txn() as state:
            state["waiters"] = {f"w{i}": __import__("os").getpid() for i in range(8)}
        held = self.manager.acquire_llm("small:4b")
        try:
            with self.assertRaises(InferenceUnavailable) as ctx:
                self.router(_SequenceClient([{"ok": True}])).run("echo", {})
        finally:
            held.release()
        self.assertEqual(ctx.exception.reason, "queue_full")


if __name__ == "__main__":
    unittest.main()


class TelemetryFieldsTests(RouterRobustTests):
    def test_full_event(self) -> None:
        self.rt.preview_mb = 0
        self.router(_SequenceClient([{"ok": True}])).run("echo", {}, scene_revision="sha256:xyz")
        event = list(self.telemetry.events())[0]
        for key in ("model_alias", "model_digest", "runtime_version", "prompt_version", "schema_version",
                    "scene_revision", "queue_ms", "load_ms", "vram_before_mb", "vram_peak_mb", "vram_after_mb", "runtime"):
            self.assertIn(key, event, key)
        self.assertEqual(event["scene_revision"], "sha256:xyz")
        self.assertGreaterEqual(event["vram_peak_mb"], event["vram_before_mb"])
        self.assertEqual(len(event["prompt_version"]), 8)


class SimulatedTests(unittest.TestCase):
    def test_injected_clients_are_marked_and_left_out_of_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            telemetry = Telemetry(Path(tmp, "c.jsonl"))
            Router(registry=_Registry(_capability()), clients={"local": _SequenceClient([{"ok": True}])},
                   telemetry=telemetry).run("echo", {})
            self.assertTrue(list(telemetry.events())[0]["simulated"])
            self.assertEqual(telemetry.report()["events"], 0)
            self.assertEqual(telemetry.report(include_simulated=True)["events"], 1)
