from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from src.infer.backend import BackendConfig, BackendError, OpenAICompatibleClient
from src.infer.capabilities import Capability, CapabilityRegistry
from src.infer.router import BudgetExceeded, InferenceError, Router
from src.infer.telemetry import Telemetry
from src.infer.types import BackendResponse, Budget, ModelCandidate


class _Handler(BaseHTTPRequestHandler):
    request_payload: dict[str, Any] | None = None

    def do_POST(self) -> None:
        length = int(self.headers["Content-Length"])
        type(self).request_payload = json.loads(self.rfile.read(length))
        response = {
            "model": "qwen-test", "choices": [{"message": {"content": json.dumps(
                json.loads(type(self).request_payload["messages"][1]["content"])
            )}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        }
        encoded = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: object) -> None:
        pass


class HTTPBackendTests(unittest.TestCase):
    def test_openai_compatible_request_against_simulated_server(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            client = OpenAICompatibleClient(BackendConfig(
                name="ollama", base_url=f"http://127.0.0.1:{port}/v1", keep_alive="3m"
            ))
            result = client.complete(
                model="qwen-test", system_prompt="echo", value={"message": "hi"},
                output_schema={"type": "object"}, max_output_tokens=50, timeout_s=2,
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.assertEqual(result.value, {"message": "hi"})
        self.assertEqual(result.input_tokens, 11)
        assert _Handler.request_payload is not None
        self.assertEqual(_Handler.request_payload["response_format"]["type"], "json_schema")
        self.assertEqual(_Handler.request_payload["keep_alive"], "3m")


class _Registry:
    def __init__(self, capability: Capability):
        self.capability = capability

    def get(self, name: str) -> Capability:
        if name != self.capability.name:
            raise KeyError(name)
        return self.capability


class _SequenceClient:
    def __init__(self, values: list[Any]):
        self.values = iter(values)
        self.calls = 0

    def complete(self, **kwargs: Any) -> BackendResponse:
        self.calls += 1
        value = next(self.values)
        if isinstance(value, Exception):
            raise value
        return BackendResponse(value=value, model=kwargs["model"], backend="local",
                               input_tokens=8, output_tokens=3)


def _capability(*, candidates: tuple[ModelCandidate, ...] | None = None,
                retries: int = 2, remote: bool = False, budget: Budget | None = None) -> Capability:
    return Capability(
        name="echo", description="", system_prompt="", input_schema={"type": "object"},
        output_schema={"type": "object", "required": ["ok"],
                       "properties": {"ok": {"type": "boolean"}},
                       "additionalProperties": False},
        candidates=candidates or (ModelCandidate("small", "local"),),
        budget=budget or Budget(max_cost_eur=1), max_retries=retries,
        allow_remote_fallback=remote,
    )


class RouterTests(unittest.TestCase):
    def test_retries_invalid_output_and_records_jsonl(self) -> None:
        client = _SequenceClient([{"wrong": True}, {"ok": True}])
        with tempfile.TemporaryDirectory() as directory:
            telemetry = Telemetry(Path(directory, "calls.jsonl"))
            router = Router(registry=_Registry(_capability()), clients={"local": client},
                            telemetry=telemetry)
            result = router.run("echo", {})
            events = list(telemetry.events())
        self.assertEqual(result.value, {"ok": True})
        self.assertEqual(result.attempts, 2)
        self.assertEqual([event["valid"] for event in events], [False, True])

    def test_never_uses_remote_without_capability_permission(self) -> None:
        local = _SequenceClient([BackendError("offline"), BackendError("offline"),
                                 BackendError("offline")])
        remote = _SequenceClient([{"ok": True}])
        candidates = (ModelCandidate("small", "local"),
                      ModelCandidate("expensive", "remote", remote=True))
        with tempfile.TemporaryDirectory() as directory:
            router = Router(registry=_Registry(_capability(candidates=candidates, remote=False)),
                            clients={"local": local, "remote": remote},
                            telemetry=Telemetry(Path(directory, "calls.jsonl")))
            with self.assertRaises(InferenceError):
                router.run("echo", {})
        self.assertEqual(local.calls, 3)
        self.assertEqual(remote.calls, 0)

    def test_explicit_remote_fallback_is_marked(self) -> None:
        local = _SequenceClient([BackendError("offline")])
        remote = _SequenceClient([{"ok": True}])
        candidates = (ModelCandidate("small", "local"),
                      ModelCandidate("approved-remote", "remote", remote=True))
        with tempfile.TemporaryDirectory() as directory:
            router = Router(registry=_Registry(_capability(candidates=candidates, remote=True)),
                            clients={"local": local, "remote": remote},
                            telemetry=Telemetry(Path(directory, "calls.jsonl")))
            result = router.run("echo", {})
        self.assertTrue(result.fallback)
        self.assertEqual(result.model, "approved-remote")

    def test_preflight_input_budget(self) -> None:
        capability = _capability(budget=Budget(max_input_tokens=1, max_output_tokens=10,
                                                max_total_tokens=11, max_cost_eur=1))
        client = _SequenceClient([{"ok": True}])
        with tempfile.TemporaryDirectory() as directory:
            router = Router(registry=_Registry(capability), clients={"local": client},
                            telemetry=Telemetry(Path(directory, "calls.jsonl")))
            with self.assertRaises(BudgetExceeded):
                router.run("echo", {"long": "value"})
        self.assertEqual(client.calls, 0)


if __name__ == "__main__":
    unittest.main()
