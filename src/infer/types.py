"""Shared value objects for delegated inference."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Budget:
    """Hard limits for one logical request, including its retries."""

    max_input_tokens: int = 4096
    max_output_tokens: int = 512
    max_total_tokens: int = 4608
    max_cost_eur: float = 0.0
    max_seconds: float = 30.0


@dataclass(frozen=True)
class ModelCandidate:
    """A model explicitly approved by a capability contract."""

    model: str
    backend: str = "ollama"
    remote: bool = False
    vision: bool = False
    # Sent as `reasoning_effort` on the OpenAI-compatible call when set (Ollama: none/low/medium/high, per model).
    reasoning_effort: str | None = None
    input_eur_per_million: float = 0.0
    output_eur_per_million: float = 0.0


@dataclass(frozen=True)
class BackendResponse:
    value: Any
    model: str
    backend: str
    input_tokens: int = 0
    output_tokens: int = 0
    finish_reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class InferenceResult:
    value: Any
    capability: str
    model: str
    backend: str
    attempts: int
    fallback: bool
    input_tokens: int
    output_tokens: int
    cost_eur: float
    latency_ms: float
    model_digest: str | None = None
    queue_ms: float = 0.0
    load_ms: float = 0.0
