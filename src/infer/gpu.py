"""Cross-process GPU lease API backed by an advisory file lock.

This module does not inspect, allocate or initialise a GPU.  It is the coordination
boundary that the renderer and inference workers can both use later.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, TYPE_CHECKING

from .errors import GPULeaseTimeout  # noqa: F401  (re-exported: callers import it from here)
from .telemetry import cache_dir

if TYPE_CHECKING:
    from .resource_manager import ResourceLease, ResourceManager



@dataclass
class GPULease:
    kind: str
    vram_mb: int
    path: Path
    _stream: IO[str] | None = field(default=None, repr=False)

    @property
    def acquired(self) -> bool:
        return self._stream is not None

    def release(self) -> None:
        if self._stream is None:
            return
        try:
            self._stream.seek(0)
            self._stream.truncate()
            self._stream.flush()
            fcntl.flock(self._stream.fileno(), fcntl.LOCK_UN)
        finally:
            self._stream.close()
            self._stream = None

    def __enter__(self) -> "GPULease":
        if not self.acquired:
            raise RuntimeError("GPU lease has already been released")
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.release()


def acquire_gpu(
    kind: str,
    vram_mb: int,
    *,
    lock_path: str | Path | None = None,
    timeout_s: float | None = None,
    poll_s: float = 0.05,
    phase: str | None = None,
    manager: "ResourceManager | None" = None,
) -> "GPULease | ResourceLease":
    """Acquire the single GPU lease, waiting until *timeout_s* when supplied.

    Without *phase* this is the plain cross-process lock every existing caller uses. With a phase the resource
    manager's state machine is involved: ``"render_all"`` (drain inference, unload the model, wait for the VRAM, then
    exclusive; also holds the plain lock so renders and studio jobs still serialise), ``"preview"`` (coexists with a
    model only when the lock allows it) and ``"llm"`` (*kind* is then the model tag; one inference at a time).
    """

    if phase is not None:
        return _acquire_phase(phase, kind, vram_mb, lock_path, timeout_s, poll_s, manager)

    if not isinstance(kind, str) or not kind.strip():
        raise ValueError("kind must be a non-empty string")
    if not isinstance(vram_mb, int) or isinstance(vram_mb, bool) or vram_mb <= 0:
        raise ValueError("vram_mb must be a positive integer")
    if timeout_s is not None and timeout_s < 0:
        raise ValueError("timeout_s cannot be negative")
    path = Path(lock_path) if lock_path else cache_dir() / "gpu.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+", encoding="utf-8")
    start = time.monotonic()
    try:
        while True:
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if timeout_s is not None and time.monotonic() - start >= timeout_s:
                    raise GPULeaseTimeout(
                        f"GPU lease unavailable after {timeout_s:.3f}s ({path})"
                    )
                time.sleep(max(0.001, poll_s))
        stream.seek(0)
        stream.truncate()
        json.dump({
            "pid": os.getpid(), "kind": kind, "vram_mb": vram_mb,
            "acquired_unix": time.time(),
        }, stream, sort_keys=True)
        stream.flush()
        return GPULease(kind=kind, vram_mb=vram_mb, path=path, _stream=stream)
    except BaseException:
        stream.close()
        raise


def _acquire_phase(phase: str, kind: str, vram_mb: int, lock_path: str | Path | None,
                   timeout_s: float | None, poll_s: float, manager: "ResourceManager | None") -> "ResourceLease":
    from .resource_manager import ResourceManager

    if phase not in ("llm", "preview", "render_all"):
        raise ValueError(f"unknown GPU phase {phase!r}")
    if manager is None:
        from .backends.ollama import OllamaLifecycle
        from .vram import NvidiaSmi
        manager = ResourceManager(backend=OllamaLifecycle(), vram=NvidiaSmi(), poll_s=poll_s)
    if phase == "llm":
        return manager.acquire_llm(kind, vram_mb=vram_mb, timeout_s=timeout_s)
    if phase == "preview":
        return manager.acquire_preview(kind, vram_mb, timeout_s=timeout_s)
    plain = acquire_gpu(kind, vram_mb, lock_path=lock_path, timeout_s=timeout_s, poll_s=poll_s)
    try:
        lease = manager.acquire_full_render(kind, vram_mb, timeout_s=timeout_s)
    except BaseException:
        plain.release()
        raise
    lease._on_release.append(plain.release)
    return lease
