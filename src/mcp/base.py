"""Shared pieces: stdio framing (reused from src.infer), the CLI runner and JSON results."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from src.infer.mcp import _error, serve  # noqa: F401  (serve = the shared newline-delimited stdio loop)

ROOT = Path(__file__).resolve().parents[2]
MAX_TEXT = 1500

# runner(argv, timeout_s) -> (returncode, stdout, stderr)
Runner = Callable[[list[str], float | None], tuple[int, str, str]]


def subprocess_runner(argv: list[str], timeout: float | None = None) -> tuple[int, str, str]:
    try:
        p = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"
    except OSError as exc:
        return 127, "", str(exc)
    return p.returncode, p.stdout, p.stderr


def cli_argv(*args: str) -> list[str]:
    return [sys.executable, "-m", "src.cli", *args]


def _tail(text: str, n: int = MAX_TEXT) -> str:
    text = text.strip()
    return text if len(text) <= n else "..." + text[-n:]


def run_cli(runner: Runner, args: list[str], timeout: float | None = None) -> dict[str, Any]:
    """Run one CLI invocation and fold the outcome into a short JSON-able dict."""
    code, out, err = runner(cli_argv(*args), timeout)
    if code != 0 and ("invalid choice" in err or "unrecognized arguments" in err and not out.strip()):
        return {"ok": False, "error": "unknown subcommand or argument for this checkout",
                "argv": args, "detail": _tail(err, 400)}
    res: dict[str, Any] = {"ok": code == 0, "code": code}
    out = out.strip()
    if out:
        try:
            res["data"] = json.loads(out)
        except json.JSONDecodeError:
            res["stdout"] = _tail(out)
    if code != 0 or not out:
        if err.strip():
            res["stderr"] = _tail(err, 600)
    return res


class BaseServer:
    NAME = "base"
    TOOLS: list[dict[str, Any]] = []

    def call(self, name: str, arguments: dict[str, Any]) -> Any:  # pragma: no cover
        raise NotImplementedError

    def dispatch(self, request: dict[str, Any]) -> dict[str, Any] | None:
        rid = request.get("id")
        method = request.get("method")
        if method == "notifications/initialized":
            return None
        try:
            if method == "initialize":
                result = {"protocolVersion": request.get("params", {}).get("protocolVersion", "2024-11-05"),
                          "capabilities": {"tools": {"listChanged": False}},
                          "serverInfo": {"name": self.NAME, "version": "0.1.0"}}
            elif method == "tools/list":
                result = {"tools": self.TOOLS}
            elif method == "tools/call":
                p = request.get("params", {})
                if p.get("name") not in {t["name"] for t in self.TOOLS}:
                    raise ValueError(f"unknown tool {p.get('name')!r}")
                value = self.call(p["name"], p.get("arguments") or {})
                result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
                          "structuredContent": {"result": value},
                          "isError": isinstance(value, dict) and value.get("ok") is False}
            elif method == "ping":
                result = {}
            else:
                return _error(rid, -32601, f"method not found: {method}")
            return {"jsonrpc": "2.0", "id": rid, "result": result}
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            return _error(rid, -32602, str(exc))


def schema(props: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    s: dict[str, Any] = {"type": "object", "properties": props or {}, "additionalProperties": False}
    if required:
        s["required"] = required
    return s
