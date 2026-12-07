from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from src.infer.cli import main
from src.infer.eval import EvalCase, load_cases
from src.infer.gpu import GPULeaseTimeout, acquire_gpu
from src.infer.mcp import MCPServer, serve
from src.infer.telemetry import Telemetry


class GPULeaseTests(unittest.TestCase):
    def test_lease_is_exclusive_and_releasable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "gpu.lock")
            first = acquire_gpu("render", 8000, lock_path=path)
            metadata = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(metadata["kind"], "render")
            with self.assertRaises(GPULeaseTimeout):
                acquire_gpu("inference", 3000, lock_path=path, timeout_s=0)
            first.release()
            with acquire_gpu("inference", 3000, lock_path=path, timeout_s=0) as second:
                self.assertTrue(second.acquired)
            self.assertFalse(second.acquired)

    def test_rejects_invalid_requests(self) -> None:
        with self.assertRaises(ValueError):
            acquire_gpu("", 1)
        with self.assertRaises(ValueError):
            acquire_gpu("render", 0)


class MCPTests(unittest.TestCase):
    def test_lists_three_tools(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            from src.infer.router import Router
            server = MCPServer(Router(telemetry=Telemetry(Path(directory, "calls.jsonl"))))
            response = server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert response is not None
        self.assertEqual([item["name"] for item in response["result"]["tools"]],
                         ["infer_capabilities", "infer_run", "infer_report"])

    def test_stdio_protocol_and_capability_tool(self) -> None:
        request = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                   "params": {"name": "infer_capabilities", "arguments": {}}}
        source = io.StringIO(json.dumps(request) + "\n")
        target = io.StringIO()
        with tempfile.TemporaryDirectory() as directory:
            from src.infer.router import Router
            server = MCPServer(Router(telemetry=Telemetry(Path(directory, "calls.jsonl"))))
            serve(source, target, server)
        response = json.loads(target.getvalue())
        self.assertEqual(response["id"], 7)
        self.assertEqual(response["result"]["structuredContent"]["result"][0]["name"],
                         "echo_structured")


class EvalAndCLITests(unittest.TestCase):
    def test_load_cases_and_validate_only_cli(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cases_path = Path(directory, "cases.jsonl")
            cases_path.write_text(json.dumps({
                "name": "basic", "input": {"message": "hi"},
                "expected": {"message": "hi"},
            }) + "\n", encoding="utf-8")
            cases = load_cases(cases_path)
            self.assertEqual(cases, [EvalCase(input={"message": "hi"},
                                              expected={"message": "hi"}, name="basic")])
            status = main(["--telemetry", str(Path(directory, "calls.jsonl")),
                           "eval", "echo_structured", "--cases", str(cases_path),
                           "--validate-only"])
        self.assertEqual(status, 0)


if __name__ == "__main__":
    unittest.main()
