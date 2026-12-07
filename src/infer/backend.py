"""OpenAI-compatible HTTP backend (Ollama is the default endpoint)."""

from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from .types import BackendResponse


class BackendError(RuntimeError):
    """``kind``: timeout | unreachable | oom | http | invalid_completion. Only the first three trip the breaker."""

    def __init__(self, message: str, kind: str = "http"):
        super().__init__(message)
        self.kind = kind


OpenURL = Callable[..., Any]


@dataclass(frozen=True)
class BackendConfig:
    name: str
    base_url: str = "http://127.0.0.1:11434/v1"
    api_key: str | None = None
    keep_alive: str | int | None = "60s"


class OpenAICompatibleClient:
    """Minimal client shared by Ollama, llama-server, vLLM and remote APIs."""

    def __init__(self, config: BackendConfig, open_url: OpenURL | None = None):
        self.config = config
        self._open_url = open_url or urllib.request.urlopen

    def complete(
        self,
        *,
        model: str,
        system_prompt: str,
        value: Any,
        output_schema: dict[str, Any],
        max_output_tokens: int,
        timeout_s: float,
        reasoning_effort: str | None = None,
        connect_timeout_s: float | None = None,
        images: list[str] | None = None,
    ) -> BackendResponse:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": _user_content(value, images)},
            ],
            "temperature": 0,
            "max_tokens": max_output_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "delegated_inference_result",
                    "strict": True,
                    "schema": output_schema,
                },
            },
        }
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        # Ollama accepts this OpenAI-compatible extension; other servers ignore it
        # only when their backend config leaves it unset.
        if self.config.keep_alive is not None:
            payload["keep_alive"] = self.config.keep_alive
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        try:
            decoded = self._post(url, body, headers, timeout_s, connect_timeout_s)
        except BackendError:
            raise
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")[:300] if hasattr(exc, "read") else str(exc)
            raise BackendError(f"{self.config.name} HTTP {exc.code}: {text}", _http_kind(text)) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise BackendError(f"{self.config.name} timed out: {exc}", "timeout") from exc
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            raise BackendError(f"{self.config.name} request failed: {exc}", "unreachable") from exc
        except json.JSONDecodeError as exc:
            raise BackendError(f"{self.config.name} request failed: {exc}", "invalid_completion") from exc
        try:
            choice = decoded["choices"][0]
            content = choice["message"]["content"]
            parsed = content if isinstance(content, (dict, list)) else json.loads(content)
            usage = decoded.get("usage", {})
            return BackendResponse(
                value=parsed,
                model=decoded.get("model", model),
                backend=self.config.name,
                input_tokens=int(usage.get("prompt_tokens", 0)),
                output_tokens=int(usage.get("completion_tokens", 0)),
                finish_reason=choice.get("finish_reason"),
                raw=decoded,
            )
        except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise BackendError(f"{self.config.name} returned an invalid completion: {exc}", "invalid_completion") from exc

    def _post(self, url: str, body: bytes, headers: dict[str, str], read_s: float,
              connect_s: float | None) -> Any:
        """POST with a connect clock apart from the read (generation) clock."""

        if self._open_url is not urllib.request.urlopen or connect_s is None:  # injected opener: single clock
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with self._open_url(request, timeout=max(0.001, read_s)) as response:
                return json.loads(response.read().decode("utf-8"))
        parts = urllib.parse.urlsplit(url)
        factory = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        connection = factory(parts.hostname, parts.port, timeout=max(0.001, connect_s))
        try:
            connection.connect()
            connection.sock.settimeout(max(0.001, read_s))
            connection.request("POST", parts.path + (f"?{parts.query}" if parts.query else ""), body, headers)
            response = connection.getresponse()
            raw = response.read()
        finally:
            connection.close()
        if response.status >= 400:
            text = raw.decode("utf-8", "replace")[:300]
            raise BackendError(f"{self.config.name} HTTP {response.status}: {text}", _http_kind(text))
        return json.loads(raw.decode("utf-8"))


def _http_kind(text: str) -> str:
    low = text.lower()
    return "oom" if any(mark in low for mark in ("out of memory", "cudamalloc", "more system memory")) else "http"


def _user_content(value: Any, images: list[str] | None) -> Any:
    text = json.dumps(value, ensure_ascii=False)
    if not images:
        return text
    return [{"type": "text", "text": text}] + [{"type": "image_url", "image_url": {"url": uri}} for uri in images]
