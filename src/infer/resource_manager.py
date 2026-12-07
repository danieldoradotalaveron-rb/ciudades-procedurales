"""GPU resource manager: one state machine shared by every process that touches the GPU.

    IDLE -> LLM_SHARED -> PREVIEW_SHARED -> DRAINING -> RENDER_EXCLUSIVE -> IDLE

The state lives in a JSON file next to a short-lived `flock`, so the render CLI, the studio worker and the inference
router all see the same truth. Rules (deep-research-report, "Gestión dinámica de memoria y GPU"):

* one resident model and one inference at a time (concurrency 1, queue capped at ``max_queue``);
* a full render stops new inference and previews, waits for the active ones, unloads the model and waits for the VRAM
  to come back before it is granted; nothing is resident while it runs;
* a preview coexists with a model only if the lock says that model may (``preview_shared``) and the free VRAM still
  leaves the renderer its reserve; otherwise the model is evicted first.

It never touches CUDA. Memory is read through ``vram`` and models are evicted through a ``LifecycleBackend``.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from .backends.base import LifecycleBackend
from .errors import DrainError, InsufficientVRAM, QueueFull, ResourceBusy, ResourceTimeout
from .lock import ModelLock
from .telemetry import cache_dir

IDLE, LLM_SHARED, PREVIEW_SHARED = "IDLE", "LLM_SHARED", "PREVIEW_SHARED"
DRAINING, RENDER_EXCLUSIVE = "DRAINING", "RENDER_EXCLUSIVE"


@dataclass(frozen=True)
class Policy:
    max_queue: int = 8
    reserve_fraction: float = 0.20  # of total VRAM, the renderer's headroom beside a resident model
    preview_p99_mb: float | None = None  # measured by I8; R = max(fraction * total, 1.2 * p99 + 512)
    recover_slack_mb: float = 512.0
    recover_timeout_s: float = 15.0
    drain_timeout_s: float = 180.0


@dataclass
class ResourceLease:
    id: str
    role: str  # "llm" | "preview" | "render"
    kind: str
    vram_mb: int
    info: dict[str, Any] = field(default_factory=dict)  # queue_ms, vram_before_mb, recovery_ms, ...
    _manager: "ResourceManager | None" = field(default=None, repr=False)
    _on_release: list[Callable[[], None]] = field(default_factory=list, repr=False)

    @property
    def acquired(self) -> bool:
        return self._manager is not None

    def release(self) -> None:
        manager, self._manager = self._manager, None
        if manager is None:
            return
        try:
            manager._release(self)
        finally:
            for callback in self._on_release:
                callback()

    def __enter__(self) -> "ResourceLease":
        if not self.acquired:
            raise RuntimeError("GPU lease has already been released")
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()


class ResourceManager:
    def __init__(
        self,
        state_dir: str | Path | None = None,
        backend: LifecycleBackend | None = None,
        vram: Any | None = None,
        policy: Policy | None = None,
        lock: ModelLock | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        poll_s: float = 0.05,
    ):
        self.dir = Path(state_dir) if state_dir else cache_dir()
        self.backend = backend
        self.vram = vram
        self.policy = policy or Policy()
        self.lock = lock if lock is not None else ModelLock.load()
        self._clock, self._sleep, self._poll = clock, sleep, poll_s
        self.dir.mkdir(parents=True, exist_ok=True)

    # ---- persistent state -------------------------------------------------------------------------------------

    @contextlib.contextmanager
    def _txn(self) -> Iterator[dict[str, Any]]:
        with (self.dir / "resource.lock").open("a+") as guard:
            fcntl.flock(guard.fileno(), fcntl.LOCK_EX)
            try:
                path = self.dir / "resource_state.json"
                try:
                    state = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    state = {}
                state.setdefault("holders", {})
                waiters = state.setdefault("waiters", {})
                for key in [k for k, pid in waiters.items() if not _alive(pid)]:
                    del waiters[key]  # a crashed waiter must not hold a queue slot
                state["waiting"] = len(waiters)
                state.setdefault("baseline_vram_mb", None)
                state.setdefault("transitions", 0)
                for key in [k for k, h in state["holders"].items() if not _alive(h["pid"])]:
                    del state["holders"][key]  # crashed owner: its lease is gone
                before = state["state"] = self._derive(state)
                yield state
                state["state"] = self._derive(state)
                state["waiting"] = len(state["waiters"])
                state["transitions"] += int(state["state"] != before)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
                os.replace(tmp, path)
            finally:
                fcntl.flock(guard.fileno(), fcntl.LOCK_UN)

    def snapshot(self) -> dict[str, Any]:
        with self._txn() as state:
            return json.loads(json.dumps(state))

    @staticmethod
    def _derive(state: dict[str, Any]) -> str:
        holders = state["holders"].values()
        render = [h for h in holders if h["role"] == "render"]
        if render:
            return RENDER_EXCLUSIVE if render[0]["status"] == "exclusive" else DRAINING
        if any(h["role"] == "preview" for h in holders):
            return PREVIEW_SHARED
        if state.get("resident_model") or any(h["role"] == "llm" for h in holders):
            return LLM_SHARED
        return IDLE

    # ---- helpers ------------------------------------------------------------------------------------------------

    def _used_mb(self) -> float | None:
        return self.vram.used_mb() if self.vram else None

    def vram_used_mb(self) -> float | None:
        return self._used_mb()

    def _sync_resident(self, state: dict[str, Any]) -> None:
        """The runtime is the truth about what is resident (keep-alive expires on its own)."""

        if self.backend is not None:
            loaded = self.backend.loaded_models()
            state["resident_model"] = loaded[0] if loaded else None

    def _evict(self, state: dict[str, Any]) -> None:
        if self.backend is None:
            state["resident_model"] = None
            return
        for model in self.backend.loaded_models():
            self.backend.unload(model)
        state["resident_model"] = None

    def _reserve_mb(self) -> float | None:
        total = self.vram.total_mb() if self.vram else None
        if total is None:
            return None
        reserve = self.policy.reserve_fraction * total
        if self.policy.preview_p99_mb is not None:
            reserve = max(reserve, 1.2 * self.policy.preview_p99_mb + 512)
        return reserve

    def _free_mb(self) -> float | None:
        used, total = self._used_mb(), (self.vram.total_mb() if self.vram else None)
        return None if used is None or total is None else total - used

    def _preview_ok(self, model: str | None) -> bool:
        """May this resident model stay while a preview runs? Needs lock approval and the reserve free."""

        if model is None:
            return True
        entry = self.lock.get(model)
        if entry is None or not entry.preview_shared:
            return False
        reserve, free = self._reserve_mb(), self._free_mb()
        return reserve is None or free is None or free >= reserve

    def _wait(self, role: str, timeout_s: float | None, attempt: Callable[[dict[str, Any]], Any]) -> Any:
        start = self._clock()
        queued = False
        ticket = uuid.uuid4().hex
        try:
            while True:
                with self._txn() as state:
                    result = attempt(state)
                    if result is None and not queued:
                        if len(state["waiters"]) >= self.policy.max_queue:
                            raise QueueFull(f"{len(state['waiters'])} callers already wait for the GPU")
                        state["waiters"][ticket] = os.getpid()
                        queued = True
                if result is not None:
                    return result, (self._clock() - start) * 1000.0
                if timeout_s is not None and self._clock() - start >= timeout_s:
                    raise ResourceTimeout(f"{role} lease not granted after {timeout_s:.1f}s")
                self._sleep(self._poll)
        finally:
            if queued:
                with self._txn() as state:
                    state["waiters"].pop(ticket, None)

    def _add(self, state: dict[str, Any], role: str, kind: str, vram_mb: int, **extra: Any) -> ResourceLease:
        lease = ResourceLease(uuid.uuid4().hex, role, kind, vram_mb, _manager=self)
        state["holders"][lease.id] = {"pid": os.getpid(), "role": role, "kind": kind, "vram_mb": vram_mb,
                                      "since": time.time(), "status": "active", **extra}
        return lease

    def _release(self, lease: ResourceLease) -> None:
        with self._txn() as state:
            state["holders"].pop(lease.id, None)

    # ---- the four phases ----------------------------------------------------------------------------------------

    def acquire_llm(self, model: str, *, kind: str = "inference", vram_mb: int | None = None,
                    timeout_s: float | None = 30.0) -> ResourceLease:
        """One inference at a time. Refused at once while a render drains or runs (the caller falls back to Claude)."""

        peak = self.lock.get(model)
        vram_mb = vram_mb or int((peak.measured_peak_vram_mb if peak else None) or 1)

        def attempt(state: dict[str, Any]) -> ResourceLease | None:
            if any(h["role"] == "render" for h in state["holders"].values()):
                raise ResourceBusy("a full render is draining or running; inference is closed")
            if any(h["role"] == "llm" for h in state["holders"].values()):
                return None
            self._sync_resident(state)
            previews = any(h["role"] == "preview" for h in state["holders"].values())
            if previews and not (peak and peak.preview_shared):
                return None  # a heavy model waits for the previews to end
            if state["resident_model"] not in (None, model):
                self._evict(state)
            if state["resident_model"] is None and not state["holders"]:
                state["baseline_vram_mb"] = self._used_mb()
            before = self._used_mb()
            if previews:
                reserve, free = self._reserve_mb(), self._free_mb()
                need = (peak.measured_peak_vram_mb or 0) if peak and state["resident_model"] is None else 0
                if reserve is not None and free is not None and free < need + reserve:
                    raise InsufficientVRAM(f"{model}: {free:.0f} MiB free, needs {need:.0f} + {reserve:.0f} reserve")
            state["resident_model"] = model
            lease = self._add(state, "llm", kind, vram_mb, model=model)
            lease.info["vram_before_mb"] = before
            return lease

        lease, queue_ms = self._wait("llm", timeout_s, attempt)
        lease.info["queue_ms"] = round(queue_ms, 3)
        return lease

    def acquire_preview(self, kind: str, vram_mb: int, *, timeout_s: float | None = 3600.0) -> ResourceLease:
        """A preview shares the GPU with a model only when that is safe; it waits out a full render."""

        def attempt(state: dict[str, Any]) -> ResourceLease | None:
            if any(h["role"] == "render" for h in state["holders"].values()):
                return None
            self._sync_resident(state)
            if not self._preview_ok(state["resident_model"]):
                if any(h["role"] == "llm" for h in state["holders"].values()):
                    return None  # the active call finishes first
                self._evict(state)
            return self._add(state, "preview", kind, vram_mb)

        lease, queue_ms = self._wait("preview", timeout_s, attempt)
        lease.info["queue_ms"] = round(queue_ms, 3)
        return lease

    def acquire_full_render(self, kind: str, vram_mb: int, *, timeout_s: float | None = 3600.0,
                            drain_timeout_s: float | None = None,
                            recover_timeout_s: float | None = None) -> ResourceLease:
        """Stop accepting -> drain -> unload -> wait for the VRAM -> RENDER_EXCLUSIVE. Raises DrainError, leaving IDLE."""

        drain_timeout_s = self.policy.drain_timeout_s if drain_timeout_s is None else drain_timeout_s
        recover_timeout_s = self.policy.recover_timeout_s if recover_timeout_s is None else recover_timeout_s

        def claim(state: dict[str, Any]) -> ResourceLease | None:
            if any(h["role"] == "render" for h in state["holders"].values()):
                return None  # one render at a time
            return self._add(state, "render", kind, vram_mb, status="draining")

        lease, queue_ms = self._wait("render", timeout_s, claim)
        started = self._clock()
        try:
            def drained(state: dict[str, Any]) -> bool | None:
                busy = [h for h in state["holders"].values() if h["role"] in ("llm", "preview")]
                if busy:
                    return None
                self._sync_resident(state)
                self._evict(state)
                return True

            try:
                self._wait("drain", drain_timeout_s, drained)
            except ResourceBusy as exc:
                raise DrainError(f"inference did not drain in {drain_timeout_s:.0f}s: {exc}") from exc
            recovery_ms, used = self._wait_vram(recover_timeout_s)
            with self._txn() as state:
                state["holders"][lease.id]["status"] = "exclusive"
                state["resident_model"] = None
        except BaseException:
            lease.release()
            raise
        lease.info.update(queue_ms=round(queue_ms, 3), drain_ms=round((self._clock() - started) * 1000.0, 3),
                          recovery_ms=recovery_ms, vram_after_mb=used)
        return lease

    def _wait_vram(self, timeout_s: float) -> tuple[float, float | None]:
        """Models gone and VRAM back to baseline + slack. Without a baseline only 'nothing resident' can be proved."""

        start = self._clock()
        while True:
            models = self.backend.loaded_models() if self.backend is not None else []
            used = self._used_mb()
            with self._txn() as state:
                baseline = state["baseline_vram_mb"]
            if not models and (used is None or baseline is None or used <= baseline + self.policy.recover_slack_mb):
                return round((self._clock() - start) * 1000.0, 3), used
            if self._clock() - start >= timeout_s:
                raise DrainError(f"VRAM did not recover in {timeout_s:.0f}s (resident {models}, used {used}, "
                                 f"baseline {baseline})")
            self._sleep(self._poll)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
