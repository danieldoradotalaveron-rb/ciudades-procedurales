"""Bounded, policy-driven delegated inference.

The package deliberately has no dependency on the renderer.  Its public surface is
small enough for the pipeline, the CLI and the MCP server to share the same core.
"""

from .capabilities import Capability, CapabilityRegistry
from .gpu import GPULease, acquire_gpu
from .errors import InferenceUnavailable
from .router import InferenceError, InferenceResult, Router

__all__ = [
    "Capability",
    "CapabilityRegistry",
    "GPULease",
    "InferenceError",
    "InferenceUnavailable",
    "InferenceResult",
    "Router",
    "acquire_gpu",
]
