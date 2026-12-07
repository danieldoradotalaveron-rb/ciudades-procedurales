"""scene_patch capability: contract, committed eval cases and the semantic validator (no GPU, no Ollama)."""
from __future__ import annotations

import unittest
from pathlib import Path

from src.infer.capabilities import CapabilityRegistry
from src.infer.eval import leaf_paths, load_cases
from src.infer.schema import SchemaError

CASES = Path(__file__).resolve().parents[2] / "src/infer/evals/scene_patch/cases.jsonl"


class ScenePatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.capability = CapabilityRegistry().get("scene_patch")
        self.cases = load_cases(CASES)

    def test_contract_lists_the_three_candidates(self) -> None:
        self.assertEqual([c.model for c in self.capability.candidates],
                         ["qwen3.5:9b", "qwen3.5:4b", "gpt-oss:20b"])
        self.assertFalse(self.capability.allow_remote_fallback)

    def test_every_committed_case_is_valid_and_its_expected_patch_validates(self) -> None:
        self.assertGreaterEqual(len(self.cases), 8)
        for case in self.cases:
            with self.subTest(case.name):
                self.capability.validate_input(case.input)
                self.capability.validate_output(case.input, case.expected)

    def test_cases_cover_look_text_camera_and_timeline(self) -> None:
        names = " ".join(case.name for case in self.cases)
        for area in ("look-", "text-", "camera-", "timeline-"):
            self.assertIn(area, names)

    def test_validator_rejects_bad_patches(self) -> None:
        case = self.cases[0]
        for bad in ({"patch": {}}, {"patch": {"output": {"fps": "fast"}}},
                    {"patch": {"nonsense": 1}},
                    {"patch": {"camera": {"drama": {"kicks": [{"t_s": {"event": "missing"}}]}}}},
                    {"patch": {"grading": {"exposure": [0.8]}}}):
            with self.subTest(bad):
                with self.assertRaises(SchemaError):
                    self.capability.validate_output(case.input, bad)

    def test_input_cannot_point_outside_scenes(self) -> None:
        bad = dict(self.cases[0].input, scene="../../etc/passwd")
        with self.assertRaises(SchemaError):
            self.capability.validate_input(bad)

    def test_leaf_paths(self) -> None:
        self.assertEqual(leaf_paths({"a": {"b": 1, "c": [1, 2]}, "d": None}),
                         {"/a/b": 1, "/a/c": [1, 2], "/d": None})


if __name__ == "__main__":
    unittest.main()
