"""Pipeline hooks around GPU work: ``before/after_preview`` and ``before/after_render_all``.

The renderer knows nothing about models. These hooks are the only place where a render touches the inference layer:
a full render goes through ``before_render_all`` (drain inference, unload the model, wait for the VRAM) and runs with
nothing resident; a preview shares the GPU with a model only where the lock allows it.

    with render_all("render", workers=4):
        ...
    with preview("frame"):
        ...
"""

from __future__ import annotations

import contextlib
import sys
from typing import Iterator

from .gpu import acquire_gpu
from .resource_manager import ResourceLease, ResourceManager

FULL_RENDER_MIN_FRAMES = 31  # `cli run` refuses more than 30 frames without --allow-full: above that it is a full render
PREVIEW_VRAM_MB = 3000
_manager: ResourceManager | None = None


def set_manager(manager: ResourceManager | None) -> None:
    """Tests (and the benchmarks) inject a manager with a fake runtime; None restores the default."""

    global _manager
    _manager = manager


def is_full_render(n_frames: int) -> bool:
    return n_frames >= FULL_RENDER_MIN_FRAMES


def before_preview(kind: str, vram_mb: int = PREVIEW_VRAM_MB, timeout_s: float = 3600.0) -> ResourceLease | None:
    return _take("preview", kind, vram_mb, timeout_s)


def after_preview(lease: ResourceLease | None) -> None:
    if lease is not None:
        lease.release()


def before_render_all(kind: str, vram_mb: int, timeout_s: float = 3600.0) -> ResourceLease | None:
    return _take("render_all", kind, vram_mb, timeout_s)


def after_render_all(lease: ResourceLease | None) -> None:
    if lease is not None:
        lease.release()


@contextlib.contextmanager
def preview(kind: str, vram_mb: int = PREVIEW_VRAM_MB, timeout_s: float = 3600.0) -> Iterator[ResourceLease | None]:
    lease = before_preview(kind, vram_mb, timeout_s)
    try:
        yield lease
    finally:
        after_preview(lease)


@contextlib.contextmanager
def render_all(kind: str, vram_mb: int, timeout_s: float = 3600.0) -> Iterator[ResourceLease | None]:
    lease = before_render_all(kind, vram_mb, timeout_s)
    try:
        yield lease
    finally:
        after_render_all(lease)


@contextlib.contextmanager
def gpu_work(kind: str, n_frames: int, vram_mb: int, timeout_s: float = 3600.0) -> Iterator[ResourceLease | None]:
    """A render of *n_frames*: a full render above the threshold, a preview below it."""

    scope = render_all(kind, vram_mb, timeout_s) if is_full_render(n_frames) else preview(kind, vram_mb, timeout_s)
    with scope as lease:
        yield lease


def _take(phase: str, kind: str, vram_mb: int, timeout_s: float) -> ResourceLease | None:
    try:
        return acquire_gpu(kind, vram_mb, timeout_s=timeout_s, phase=phase, manager=_manager)
    except OSError as exc:  # the state directory is unusable: say so and keep the pipeline working, unguarded
        print(f"[infer] GPU coordination unavailable ({exc}); {phase} runs without it", file=sys.stderr)
        return None
