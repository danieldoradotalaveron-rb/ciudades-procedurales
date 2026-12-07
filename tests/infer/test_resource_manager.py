from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from src.infer.errors import DrainError, InsufficientVRAM, QueueFull, ResourceBusy, ResourceTimeout
from src.infer.gpu import acquire_gpu
from src.infer.lock import ModelLock
from src.infer.resource_manager import (DRAINING, IDLE, LLM_SHARED, PREVIEW_SHARED, RENDER_EXCLUSIVE, Policy,
                                        ResourceManager)

LOCK = ModelLock({"models": {
    "small": {"model": "small:4b", "measured_peak_vram_mb": 5000, "preview_shared": True},
    "big": {"model": "big:20b", "measured_peak_vram_mb": 13600, "preview_shared": False},
}})
BASE, TOTAL = 900.0, 16000.0


class FakeRuntime:
    """Backend and VRAM probe in one: resident models take memory, unloading gives it back (optionally late)."""

    def __init__(self, sizes: dict[str, float] | None = None, leak_mb: float = 0.0, slow_polls: int = 0):
        self.sizes = sizes or {"small:4b": 5000.0, "big:20b": 13600.0}
        self.resident: list[str] = []
        self.unloaded: list[str] = []
        self.preview_mb = 0.0
        self.leak_mb, self.slow_polls, self._pending = leak_mb, slow_polls, 0

    def load(self, model: str) -> None:
        self.resident = [model]

    def loaded_models(self) -> list[str]:
        return list(self.resident)

    def unload(self, model: str) -> None:
        self.unloaded.append(model)
        self._pending = self.slow_polls
        self.resident = [m for m in self.resident if m != model]

    def health(self) -> bool:
        return True

    def used_mb(self) -> float:
        extra = self.leak_mb if not self.resident and self.unloaded else 0.0
        if self._pending > 0:
            self._pending -= 1
            extra += 2000.0
        return BASE + sum(self.sizes[m] for m in self.resident) + self.preview_mb + extra

    def total_mb(self) -> float:
        return TOTAL


class ResourceManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.rt = FakeRuntime()

    def manager(self, runtime: FakeRuntime | None = None, **policy: float) -> ResourceManager:
        rt = runtime or self.rt
        return ResourceManager(self._tmp.name, backend=rt, vram=rt, lock=LOCK, poll_s=0.001,
                               policy=Policy(**policy) if policy else None)

    def test_states_follow_the_report(self) -> None:
        manager = self.manager()
        self.assertEqual(manager.snapshot()["state"], IDLE)
        with manager.acquire_llm("small:4b") as llm:
            self.rt.load("small:4b")
            self.assertEqual(manager.snapshot()["state"], LLM_SHARED)
            self.assertEqual(llm.info["vram_before_mb"], BASE)
        self.assertEqual(manager.snapshot()["state"], LLM_SHARED)  # model stays resident until keep-alive/evict
        with manager.acquire_preview("frame", 3000):
            self.assertEqual(manager.snapshot()["state"], PREVIEW_SHARED)
            self.assertEqual(self.rt.resident, ["small:4b"])  # the 4B may coexist with a preview
        with manager.acquire_full_render("render", 12000) as render:
            self.assertEqual(manager.snapshot()["state"], RENDER_EXCLUSIVE)
            self.assertEqual(self.rt.resident, [])
            self.assertIn("recovery_ms", render.info)
        self.rt.resident = []
        self.assertEqual(manager.snapshot()["state"], IDLE)

    def test_full_render_never_starts_with_a_model_loaded(self) -> None:
        for model in ("small:4b", "big:20b"):
            self.rt.load(model)
            with self.manager().acquire_full_render("render", 12000):
                self.assertEqual(self.rt.loaded_models(), [], model)

    def test_heavy_model_is_evicted_before_a_preview(self) -> None:
        manager = self.manager()
        self.rt.load("big:20b")
        with manager.acquire_preview("frame", 3000):
            self.assertEqual(self.rt.resident, [])
            self.assertEqual(self.rt.unloaded, ["big:20b"])

    def test_preview_evicts_the_small_model_when_the_reserve_is_gone(self) -> None:
        manager = self.manager()
        self.rt.load("small:4b")
        self.rt.preview_mb = 9000.0  # free = 16000-900-5000-9000 = 1100 < 20 % of 16000
        with manager.acquire_preview("frame", 3000):
            self.assertEqual(self.rt.resident, [])

    def test_inference_is_refused_while_a_render_runs(self) -> None:
        manager = self.manager()
        with manager.acquire_full_render("render", 12000):
            with self.assertRaises(ResourceBusy):
                manager.acquire_llm("small:4b")

    def test_inference_is_refused_while_draining(self) -> None:
        manager = self.manager(drain_timeout_s=0.3)
        llm = manager.acquire_llm("small:4b")
        result: dict[str, object] = {}

        def render() -> None:
            try:
                result["lease"] = manager.acquire_full_render("render", 12000, drain_timeout_s=5)
            except Exception as exc:  # pragma: no cover - reported through the assertion below
                result["error"] = exc

        thread = threading.Thread(target=render)
        thread.start()
        for _ in range(500):
            if manager.snapshot()["state"] == DRAINING:
                break
            threading.Event().wait(0.002)
        self.assertEqual(manager.snapshot()["state"], DRAINING)
        with self.assertRaises(ResourceBusy):
            manager.acquire_llm("small:4b")
        llm.release()  # the active call ends -> the render may proceed
        thread.join(timeout=5)
        self.assertNotIn("error", result)
        result["lease"].release()  # type: ignore[union-attr]

    def test_drain_timeout_leaves_the_machine_idle(self) -> None:
        manager = self.manager()
        manager.acquire_llm("small:4b")
        with self.assertRaises(DrainError):
            manager.acquire_full_render("render", 12000, drain_timeout_s=0.05)
        holders = manager.snapshot()["holders"].values()
        self.assertEqual([h["role"] for h in holders], ["llm"])  # the failed render left nothing behind

    def test_vram_must_recover_to_baseline(self) -> None:
        manager = self.manager()
        with manager.acquire_llm("small:4b"):  # records the baseline while nothing was loaded
            self.rt.load("small:4b")
        leaky = self.manager(runtime=self._leaky())
        with self.assertRaises(DrainError):
            leaky.acquire_full_render("render", 12000, recover_timeout_s=0.05)

    def _leaky(self) -> FakeRuntime:
        rt = FakeRuntime(leak_mb=3000.0)
        rt.load("small:4b")
        return rt

    def test_slow_recovery_is_waited_for(self) -> None:
        rt = FakeRuntime(slow_polls=5)
        manager = self.manager(rt)
        with manager.acquire_llm("small:4b"):
            rt.load("small:4b")
        with manager.acquire_full_render("render", 12000) as render:
            self.assertEqual(rt.resident, [])
            self.assertLessEqual(render.info["vram_after_mb"], BASE + 512)

    def test_concurrency_one_and_backpressure(self) -> None:
        manager = self.manager(max_queue=2)
        first = manager.acquire_llm("small:4b")
        with self.assertRaises(ResourceTimeout):
            manager.acquire_llm("small:4b", timeout_s=0.02)
        self.assertEqual(manager.snapshot()["waiting"], 0)  # the timed-out waiter left the queue
        with manager._txn() as state:
            state["waiters"] = {f"w{i}": __import__("os").getpid() for i in range(2)}
        with self.assertRaises(QueueFull):
            manager.acquire_llm("small:4b", timeout_s=0.02)
        first.release()

    def test_one_resident_model(self) -> None:
        manager = self.manager()
        with manager.acquire_llm("small:4b"):
            self.rt.load("small:4b")
        with manager.acquire_llm("big:20b"):
            self.assertEqual(self.rt.resident, [])  # the 4B was evicted before the 20B was admitted
        self.assertEqual(self.rt.unloaded, ["small:4b"])

    def test_insufficient_vram_with_a_preview_running(self) -> None:
        manager = self.manager()
        self.rt.preview_mb = 8000.0
        with manager.acquire_preview("frame", 3000):
            with self.assertRaises(InsufficientVRAM):
                manager.acquire_llm("small:4b")

    def test_heavy_model_waits_for_previews(self) -> None:
        manager = self.manager()
        with manager.acquire_preview("frame", 3000):
            with self.assertRaises(ResourceTimeout):
                manager.acquire_llm("big:20b", timeout_s=0.02)

    def test_a_dead_process_does_not_hold_the_gpu(self) -> None:
        manager = self.manager()
        with manager._txn() as state:
            state["holders"]["ghost"] = {"pid": 2 ** 22 + 7, "role": "render", "status": "exclusive",
                                         "kind": "render", "vram_mb": 1, "since": 0}
        self.assertEqual(manager.snapshot()["state"], IDLE)
        manager.acquire_llm("small:4b").release()

    def test_state_is_persisted_across_manager_instances(self) -> None:
        with self.manager().acquire_full_render("render", 12000):
            other = self.manager()
            self.assertEqual(other.snapshot()["state"], RENDER_EXCLUSIVE)
            with self.assertRaises(ResourceTimeout):
                other.acquire_full_render("render", 12000, timeout_s=0.02)
        self.assertTrue(Path(self._tmp.name, "resource_state.json").exists())
        json.loads(Path(self._tmp.name, "resource_state.json").read_text())


class AcquireGpuCompatibilityTests(unittest.TestCase):
    def test_legacy_call_is_unchanged_and_phase_render_all_adds_the_state_machine(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            lock_path = Path(directory, "gpu.lock")
            with acquire_gpu("render", 3000, lock_path=lock_path, timeout_s=1) as lease:
                self.assertEqual(lease.kind, "render")
            rt = FakeRuntime()
            rt.load("small:4b")
            manager = ResourceManager(directory, backend=rt, vram=rt, lock=LOCK, poll_s=0.001)
            with acquire_gpu("render", 3000, lock_path=lock_path, timeout_s=1, phase="render_all", manager=manager):
                self.assertEqual(rt.resident, [])
                with self.assertRaises(Exception):  # the plain lock is held too: studio jobs and evals serialise
                    acquire_gpu("studio-render", 3000, lock_path=lock_path, timeout_s=0.02)
            acquire_gpu("studio-render", 3000, lock_path=lock_path, timeout_s=0.5).release()
            self.assertEqual(manager.snapshot()["state"], IDLE)


if __name__ == "__main__":
    unittest.main()


class CrashedWaiterTests(ResourceManagerTests):
    def test_a_crashed_waiter_does_not_keep_its_queue_slot(self) -> None:
        manager = self.manager()
        with manager._txn() as state:
            state["waiters"] = {"ghost": 2 ** 22 + 9}
        self.assertEqual(manager.snapshot()["waiting"], 0)
