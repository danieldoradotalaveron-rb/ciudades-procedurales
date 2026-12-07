"""'No model resident during a full render', proven through the real pipeline entry points (no GPU)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.infer import hooks
from src.infer.errors import ResourceBusy
from src.infer.resource_manager import RENDER_EXCLUSIVE, ResourceManager

from tests.infer.test_resource_manager import LOCK, FakeRuntime


class HookTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.rt = FakeRuntime()
        self.manager = ResourceManager(self._tmp.name, backend=self.rt, vram=self.rt, lock=LOCK, poll_s=0.001)
        hooks.set_manager(self.manager)
        self.addCleanup(hooks.set_manager, None)

    def test_render_all_hooks_unload_and_close_inference(self) -> None:
        self.rt.load("small:4b")
        lease = hooks.before_render_all("render", 12000)
        self.assertEqual(self.rt.loaded_models(), [])
        self.assertEqual(self.manager.snapshot()["state"], RENDER_EXCLUSIVE)
        with self.assertRaises(ResourceBusy):
            self.manager.acquire_llm("small:4b")
        hooks.after_render_all(lease)
        self.assertEqual(self.manager.snapshot()["holders"], {})

    def test_threshold_between_preview_and_full_render(self) -> None:
        self.assertFalse(hooks.is_full_render(30))
        self.assertTrue(hooks.is_full_render(31))
        self.rt.load("big:20b")
        with hooks.gpu_work("render", 5, 3000):  # a 5-frame render is a preview: the heavy model still leaves
            self.assertEqual(self.manager.snapshot()["state"], "PREVIEW_SHARED")
        self.rt.load("small:4b")
        with hooks.gpu_work("render", 450, 12000):
            self.assertEqual(self.manager.snapshot()["state"], RENDER_EXCLUSIVE)
            self.assertEqual(self.rt.loaded_models(), [])

    def test_run_render_has_no_resident_model_while_workers_run(self) -> None:
        """src.pipeline.run.render with the real hook and a simulated worker pool."""

        from src.pipeline import run
        self.rt.load("small:4b")
        seen: dict[str, object] = {}

        def fake_pool(fn, jobs):
            seen["resident"] = self.rt.loaded_models()
            seen["state"] = self.manager.snapshot()["state"]
            return []

        out = Path(self._tmp.name, "render")
        fake_paths = mock.Mock(slug="s")
        with mock.patch.object(run, "paths", return_value=fake_paths), \
                mock.patch.object(run, "load_config", return_value={"output": {"frames": 450}}), \
                mock.patch.object(run, "stage_keys", return_value={"render": "k"}), \
                mock.patch.object(run, "stage_dirs", return_value={"render": out}), \
                mock.patch.object(run, "read_manifest", return_value={"stages": {}}), \
                mock.patch.object(run, "record"), mock.patch.object(run, "_record_relief"), \
                mock.patch.object(run, "_pool_map", fake_pool):
            run.render(frames=None, workers=4)
        self.assertEqual(seen, {"resident": [], "state": RENDER_EXCLUSIVE})
        self.assertEqual(self.manager.snapshot()["holders"], {})


if __name__ == "__main__":
    unittest.main()
