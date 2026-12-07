"""What the resource manager needs from a model runtime: who is resident, and how to evict it."""

from __future__ import annotations

from typing import Protocol


class LifecycleBackend(Protocol):
    def loaded_models(self) -> list[str]:
        """Tags of the models resident in memory right now; empty when none or when the runtime is down."""

    def load(self, model: str, keep_alive: str | int = "60s", timeout_s: float = 60.0) -> None:
        """Make the model resident without generating; BackendError when it cannot."""

    def unload(self, model: str) -> None:
        """Drop the model from memory now (no keep-alive grace)."""

    def health(self) -> bool:
        """Whether the runtime answers."""
