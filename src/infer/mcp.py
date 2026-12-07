"""Dependency-free stdio MCP server exposing delegated inference."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from typing import Any, TextIO

from .capabilities import CapabilityRegistry
from .errors import InferenceUnavailable
from .router import Router
from .telemetry import Telemetry


def infer_capabilities(registry: CapabilityRegistry | None = None) -> list[dict[str, Any]]:
    return (registry or CapabilityRegistry()).list()


def infer_run(capability: str, input: Any, router: Router | None = None) -> dict[str, Any]:
    """An unavailable local layer is an answer, not a failure: ``{"unavailable": true, "reason": ..., "next": ...}``."""

    try:
        return asdict((router or Router()).run(capability, input))
    except InferenceUnavailable as exc:
        return exc.as_dict()


def infer_report(telemetry: Telemetry | None = None,
                 claude_cost_eur: float | None = None) -> dict[str, Any]:
    return (telemetry or Telemetry()).report(claude_cost_eur=claude_cost_eur)


TOOLS = [
    {
        "name": "infer_capabilities",
        "description": "List bounded delegated-inference capabilities and their contracts.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "infer_run",
        "description": "Run one declared capability under its retry and budget policy.",
        "inputSchema": {
            "type": "object", "required": ["capability", "input"],
            "properties": {"capability": {"type": "string"}, "input": {}},
            "additionalProperties": False,
        },
    },
    {
        "name": "infer_report",
        "description": "Summarise inference validity, latency, tokens, fallbacks and cost.",
        "inputSchema": {
            "type": "object",
            "properties": {"claude_cost_eur": {"type": "number", "minimum": 0}},
            "additionalProperties": False,
        },
    },
]


class MCPServer:
    def __init__(self, router: Router | None = None):
        self.router = router or Router()

    def dispatch(self, request: dict[str, Any]) -> dict[str, Any] | None:
        request_id = request.get("id")
        method = request.get("method")
        if method == "notifications/initialized":
            return None
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": request.get("params", {}).get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "infer", "version": "0.1.0"},
                }
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = self._call(request.get("params", {}))
            elif method == "ping":
                result = {}
            else:
                return _error(request_id, -32601, f"method not found: {method}")
            return {"jsonrpc": "2.0", "id": request_id, "result": result}
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            return _error(request_id, -32602, str(exc))

    def _call(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params["name"]
        arguments = params.get("arguments", {})
        if name == "infer_capabilities":
            value = infer_capabilities(self.router.registry)
        elif name == "infer_run":
            value = infer_run(arguments["capability"], arguments["input"], self.router)
        elif name == "infer_report":
            value = infer_report(self.router.telemetry, arguments.get("claude_cost_eur"))
        else:
            raise ValueError(f"unknown tool {name!r}")
        return {
            "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
            "structuredContent": {"result": value},
            "isError": False,
        }


def serve(input_stream: TextIO = sys.stdin, output_stream: TextIO = sys.stdout,
          server: MCPServer | None = None) -> None:
    instance = server or MCPServer()
    for line in input_stream:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            response = instance.dispatch(request)
        except (json.JSONDecodeError, TypeError) as exc:
            response = _error(None, -32700, f"parse error: {exc}")
        if response is not None:
            output_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
            output_stream.flush()


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


if __name__ == "__main__":
    serve()
