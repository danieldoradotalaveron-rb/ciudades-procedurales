"""Ollama model lifecycle over its native API (`/api/ps`, `/api/generate` with `keep_alive`)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class OllamaLifecycle:
    def __init__(self, host: str = "http://127.0.0.1:11434", timeout_s: float = 10.0):
        self.host = host.rstrip("/")
        self.timeout_s = timeout_s

    def _call(self, path: str, body: dict | None = None, timeout_s: float | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.host + path, data=data, method="GET" if data is None else "POST",
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout_s or self.timeout_s) as response:
            raw = response.read()
        return json.loads(raw) if raw.strip() else {}

    def loaded_models(self) -> list[str]:
        try:
            return [item["name"] for item in self._call("/api/ps").get("models", [])]
        except (OSError, ValueError, KeyError):
            return []  # runtime down or unreadable: nothing we can see is resident

    def load(self, model: str, keep_alive: str | int = "60s", timeout_s: float = 60.0) -> None:
        """Load the model without generating (an empty /api/generate); raises BackendError on failure."""

        from ..backend import BackendError, _http_kind
        try:
            self._call("/api/generate", {"model": model, "keep_alive": keep_alive}, timeout_s=timeout_s)
        except urllib.error.HTTPError as exc:
            raise BackendError(f"ollama load of {model} failed: HTTP {exc.code}", _http_kind(exc.read().decode("utf-8", "replace"))) from exc
        except TimeoutError as exc:
            raise BackendError(f"ollama load of {model} timed out after {timeout_s:.0f}s", "timeout") from exc
        except (OSError, ValueError) as exc:
            raise BackendError(f"ollama load of {model} failed: {exc}", "unreachable") from exc

    def unload(self, model: str) -> None:
        try:
            self._call("/api/generate", {"model": model, "keep_alive": 0}, timeout_s=30)
        except (OSError, ValueError):
            pass  # the caller re-checks loaded_models() and VRAM; a dead runtime holds no model

    def health(self) -> bool:
        try:
            self._call("/api/version")
            return True
        except (OSError, ValueError):
            return False
