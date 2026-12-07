"""Exceptions shared by the GPU resource manager, the router and their callers."""

from __future__ import annotations


class GPULeaseTimeout(TimeoutError):
    """The lease was not available within the caller's timeout."""


class ResourceBusy(RuntimeError):
    """The GPU is not available for this request right now (a render is draining or running)."""


class QueueFull(ResourceBusy):
    """Backpressure: too many callers are already waiting for the GPU."""


class InsufficientVRAM(ResourceBusy):
    """Loading the model would leave the renderer less than its reserved headroom."""


class DrainError(RuntimeError):
    """A full render could not get the GPU alone (inference did not drain, or VRAM did not come back)."""


class ResourceTimeout(ResourceBusy, GPULeaseTimeout):
    """A phase lease was not granted before its timeout."""


class InferenceError(RuntimeError):
    pass


class BudgetExceeded(InferenceError):
    pass


class InferenceUnavailable(InferenceError):
    """The local layer cannot answer *right now*. The caller (Claude) does the operation itself; nothing is broken.

    ``reason`` is one of: render_active, queue_full, gpu_busy, insufficient_vram, circuit_open, backend_down,
    timeout, oom, invalid_output, budget. ``retry_after_s`` is set when waiting helps (breaker open, queue full).
    """

    def __init__(self, capability: str, reason: str, detail: str = "", retry_after_s: float | None = None,
                 kinds: tuple[str, ...] = ()):
        self.kinds = kinds  # per failed attempt: schema | semantic | busy | backend | budget
        self.capability, self.reason, self.detail, self.retry_after_s = capability, reason, detail, retry_after_s
        super().__init__(f"{capability} unavailable ({reason}): {detail}" if detail else f"{capability} unavailable ({reason})")

    def as_dict(self) -> dict[str, object]:
        return {"unavailable": True, "capability": self.capability, "reason": self.reason, "detail": self.detail,
                "retry_after_s": self.retry_after_s, "next": "do the operation yourself; do not retry in a loop"}
