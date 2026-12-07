"""Policy router with bounded retries, budgets and external validation."""

from __future__ import annotations

import contextlib
import json
import time
from typing import Any

from .backend import BackendError, OpenAICompatibleClient
from .backends.ollama import OllamaLifecycle
from .breaker import CircuitBreaker
from .capabilities import CapabilityRegistry
from .config import Timeouts, load_clients, load_timeouts
from .errors import (BudgetExceeded, InferenceError, InferenceUnavailable, InsufficientVRAM, QueueFull,  # noqa: F401
                     ResourceBusy, ResourceTimeout)
from .lock import ModelLock
from .resource_manager import ResourceManager
from .vram import NvidiaSmi, VramSampler
from .vision import IMAGE_TOKENS_ESTIMATE, ImageError, split_images
from .schema import SchemaError, SemanticError
from .telemetry import Telemetry
from .types import InferenceResult, ModelCandidate


class _Refused(Exception):
    """The GPU manager did not admit the call (not a model failure: no retry, no breaker)."""

    def __init__(self, reason: str, detail: str, retry_after_s: float | None = None):
        super().__init__(detail)
        self.reason, self.detail, self.retry_after_s = reason, detail, retry_after_s


class Router:
    def __init__(
        self,
        registry: CapabilityRegistry | None = None,
        clients: dict[str, OpenAICompatibleClient] | None = None,
        telemetry: Telemetry | None = None,
        clock: Any = time.monotonic,
        reasoning_effort: str | None = None,
        lock: ModelLock | None = None,
        manager: ResourceManager | None = None,
        breaker: CircuitBreaker | None = None,
        timeouts: Timeouts | None = None,
        coordinate: bool | None = None,
    ):
        # When set, overrides every candidate's own `reasoning_effort` (used by `infer eval --reasoning-effort`).
        self.reasoning_effort = reasoning_effort
        self.registry = registry or CapabilityRegistry()
        coordinate = clients is None if coordinate is None else coordinate
        self.simulated = clients is not None and not coordinate  # injected clients (tests): not a real model call
        self.clients = clients if clients is not None else load_clients()
        self.telemetry = telemetry or Telemetry()
        self._clock = clock
        # Pinned identities (digest, quantization, runtime version) recorded on every call.
        self.lock = lock if lock is not None else ModelLock.load()
        self.breaker = breaker or CircuitBreaker(clock=clock)
        self.timeouts = timeouts or (load_timeouts() if clients is None else Timeouts())
        # With a manager every local call takes the `llm` lease (one at a time, closed while a render drains or runs)
        # and loads the model under its own clock. Injected clients (unit tests) run uncoordinated.
        if manager is None and coordinate:
            manager = ResourceManager(backend=OllamaLifecycle(), vram=NvidiaSmi(), lock=self.lock)
        self.manager = manager

    def run(self, capability_name: str, value: Any, *, model: str | None = None,
            scene_revision: str | None = None) -> InferenceResult:
        capability = self.registry.get(capability_name)
        try:
            capability.validate_input(value)
        except SchemaError as exc:
            raise InferenceError(f"invalid input for {capability_name}: {exc}") from exc
        try:
            text_value, images = split_images(capability.images_key, value)
        except ImageError as exc:
            raise InferenceError(f"invalid input for {capability_name}: {exc}") from exc
        if images and not capability.requires_vision:
            raise InferenceError(f"{capability_name} does not declare requires_vision")
        estimated_input = _estimate_tokens(text_value) + IMAGE_TOKENS_ESTIMATE * len(images)
        if estimated_input > capability.budget.max_input_tokens:
            raise BudgetExceeded("estimated input token budget exceeded before dispatch")

        eligible = [candidate for candidate in capability.candidates
                    if not candidate.remote or capability.allow_remote_fallback]
        eligible = [candidate for candidate in eligible
                    if not capability.requires_vision or candidate.vision]
        if model is not None:
            eligible = [candidate for candidate in eligible if candidate.model == model]
            if not eligible:
                raise InferenceError(
                    f"model {model!r} is not an eligible declared candidate for {capability_name}"
                )
        if not eligible:
            raise InferenceError("capability policy has no eligible model")
        eligible = self._approved_first(capability_name, eligible)

        start = self._clock()
        waited = 0.0  # queue and load time: it does not count against the capability's generation budget
        total_input = total_output = 0
        total_cost = 0.0
        errors: list[str] = []
        kinds: list[str] = []
        reason, retry_after = "invalid_output", None
        max_attempts = 1 + min(2, capability.max_retries)
        for attempt in range(max_attempts):
            candidate = eligible[min(attempt, len(eligible) - 1)]
            fallback = candidate != eligible[0]
            remaining = capability.budget.max_seconds - ((self._clock() - start) - waited)
            if remaining <= 0:
                errors.append("seconds budget exhausted")
                reason = "budget"
                break
            if not self.breaker.allow(candidate.backend):
                reason, retry_after = "circuit_open", round(self.breaker.retry_after(candidate.backend), 1)
                errors.append(f"circuit open for {candidate.backend} (retry in {retry_after}s)")
                continue
            client = self.clients.get(candidate.backend)
            response = None
            lease = None
            extra: dict[str, Any] = {"scene_revision": scene_revision, "prompt_version": capability.prompt_version,
                                     "schema_version": capability.schema_version}
            if client is None:
                error: Exception = InferenceError(f"backend {candidate.backend!r} is not configured")
            else:
                attempt_start = self._clock()
                try:
                    lease, load_ms = self._admit(capability_name, candidate, client)
                    if lease is not None:
                        waited += (lease.info.get("queue_ms", 0.0) + load_ms) / 1000.0
                        extra.update(queue_ms=lease.info.get("queue_ms", 0.0), load_ms=load_ms,
                                     vram_before_mb=lease.info.get("vram_before_mb"))
                        remaining = capability.budget.max_seconds - ((self._clock() - start) - waited)
                        attempt_start = self._clock()
                    sampler = (VramSampler(self.manager.vram) if lease is not None and self.manager.vram
                               else contextlib.nullcontext())
                    with sampler:
                        response = client.complete(
                            model=candidate.model,
                            system_prompt=capability.system_prompt,
                            value=text_value,
                            output_schema=capability.output_schema,
                            max_output_tokens=capability.budget.max_output_tokens,
                            timeout_s=max(0.001, remaining),
                            connect_timeout_s=self.timeouts.connect_s,
                            **({"images": images} if images else {}),
                            **self._effort(candidate),
                        )
                    extra["vram_peak_mb"] = getattr(sampler, "peak_mb", None)
                    self.breaker.record_success(candidate.backend)
                    total_input += response.input_tokens
                    total_output += response.output_tokens
                    cost = _cost(candidate, response.input_tokens, response.output_tokens)
                    total_cost += cost
                    _check_post_budget(capability.budget, total_input, total_output, total_cost)
                    if (self._clock() - start) - waited > capability.budget.max_seconds:
                        raise BudgetExceeded("seconds budget exceeded")
                    capability.validate_output(value, response.value)
                    latency_ms = (self._clock() - attempt_start) * 1000.0
                    self._record(capability_name, response.model, candidate.backend, latency_ms,
                                 response.input_tokens, response.output_tokens, cost, True,
                                 fallback, attempt + 1, None, self._after(extra))
                    return InferenceResult(
                        value=response.value, capability=capability_name,
                        model=response.model, backend=candidate.backend,
                        attempts=attempt + 1, fallback=fallback,
                        input_tokens=total_input, output_tokens=total_output,
                        cost_eur=total_cost, latency_ms=(self._clock() - start) * 1000.0,
                        model_digest=self.lock.identity(candidate.model)["model_digest"],
                        queue_ms=extra.get("queue_ms", 0.0), load_ms=extra.get("load_ms", 0.0),
                    )
                except _Refused as exc:
                    reason, retry_after = exc.reason, exc.retry_after_s
                    kinds.append("busy")
                    errors.append(f"{exc.reason}: {exc.detail}")
                    self._record(capability_name, candidate.model, candidate.backend, 0.0, 0, 0, 0.0, False,
                                 fallback, attempt + 1, f"{exc.reason}: {exc.detail}", extra)
                    break  # busy is not a model failure: no retry, the caller does it itself
                except BackendError as exc:
                    error = exc
                    kinds.append("backend")
                    reason = self._on_backend_error(candidate, exc)
                except BudgetExceeded as exc:
                    error, reason = exc, "budget"
                    kinds.append("budget")
                except SchemaError as exc:
                    error, reason = exc, "invalid_output"
                    kinds.append("semantic" if isinstance(exc, SemanticError) else "schema")
                finally:
                    if lease is not None:
                        lease.release()
                latency_ms = (self._clock() - attempt_start) * 1000.0
                in_tokens = response.input_tokens if response else 0
                out_tokens = response.output_tokens if response else 0
                cost = _cost(candidate, in_tokens, out_tokens)
                self._record(capability_name, candidate.model, candidate.backend, latency_ms,
                             in_tokens, out_tokens, cost, False, fallback, attempt + 1, str(error),
                             self._after(extra))
                if reason == "oom":
                    errors.append(str(error))
                    break  # do not repeat immediately: the model was evicted and the backend marked unhealthy
            errors.append(str(error))
        detail = "; ".join(errors) or "no attempt was made"
        raise InferenceUnavailable(capability_name, reason,
                                   f"failed after {len(errors)} attempt(s): {detail}", retry_after, tuple(kinds))

    def _approved_first(self, capability: str, eligible: list[ModelCandidate]) -> list[ModelCandidate]:
        """Models the eval harness approved for this capability lead, smallest first; the rest keep the TOML order."""

        def approved(candidate: ModelCandidate) -> bool:
            known = self.lock.get(candidate.model)
            return bool(known and known.approved and capability in known.approved_for)

        size = lambda c: (self.lock.get(c.model).artifact_size_bytes or 0)  # noqa: E731
        lead = sorted((c for c in eligible if approved(c)), key=size)
        return lead + [c for c in eligible if c not in lead]

    def _admit(self, capability: str, candidate: ModelCandidate, client: Any) -> tuple[Any, float]:
        """Take the `llm` lease and make the model resident (own load clock). (None, 0) when uncoordinated."""

        if self.manager is None or candidate.remote:
            return None, 0.0
        try:
            lease = self.manager.acquire_llm(candidate.model, kind=capability, timeout_s=self.timeouts.queue_s)
        except QueueFull as exc:
            raise _Refused("queue_full", str(exc), 10.0) from exc
        except InsufficientVRAM as exc:
            raise _Refused("insufficient_vram", str(exc)) from exc
        except ResourceTimeout as exc:
            raise _Refused("gpu_busy", str(exc), 10.0) from exc
        except ResourceBusy as exc:
            raise _Refused("render_active", str(exc)) from exc
        load_ms = 0.0
        try:
            lifecycle = self.manager.backend
            if lifecycle is not None and candidate.model not in lifecycle.loaded_models():
                began = self._clock()
                keep_alive = getattr(getattr(client, "config", None), "keep_alive", None) or "60s"
                lifecycle.load(candidate.model, keep_alive=keep_alive, timeout_s=self.timeouts.load_for(candidate.model))
                load_ms = round((self._clock() - began) * 1000.0, 3)
        except BaseException:
            lease.release()
            raise
        return lease, load_ms

    def _on_backend_error(self, candidate: ModelCandidate, exc: BackendError) -> str:
        kind = getattr(exc, "kind", "http")
        if kind == "oom":
            self.breaker.trip(candidate.backend)
            if self.manager is not None and self.manager.backend is not None:
                for resident in self.manager.backend.loaded_models():
                    self.manager.backend.unload(resident)
            return "oom"
        if kind in ("timeout", "unreachable"):
            self.breaker.record_failure(candidate.backend)
            return "timeout" if kind == "timeout" else "backend_down"
        return "invalid_output" if kind == "invalid_completion" else "backend_down"

    def _after(self, extra: dict[str, Any]) -> dict[str, Any]:
        if self.manager is not None:
            extra = {**extra, "vram_after_mb": self.manager.vram_used_mb()}
        return extra

    def _effort(self, candidate: ModelCandidate) -> dict[str, str]:
        known = self.lock.get(candidate.model)
        effort = self.reasoning_effort or candidate.reasoning_effort or (known.default_reasoning_effort if known else None)
        return {"reasoning_effort": effort} if effort else {}

    def _record(self, capability: str, model: str, backend: str, latency_ms: float,
                input_tokens: int, output_tokens: int, cost_eur: float, valid: bool,
                fallback: bool, attempt: int, error: str | None, extra: dict[str, Any] | None = None) -> None:
        self.telemetry.record({
            "capability": capability, "model": model, "backend": backend,
            "latency_ms": round(latency_ms, 3), "input_tokens": input_tokens,
            "output_tokens": output_tokens, "cost_eur": round(cost_eur, 8),
            "valid": valid, "fallback": fallback, "attempt": attempt,
            "vram_peak_mb": None, "runtime": backend, "error": error,
            **self.lock.identity(model),
            **({"simulated": True} if self.simulated else {}),
            **(extra or {}),
        })


def _estimate_tokens(value: Any) -> int:
    return max(1, (len(json.dumps(value, ensure_ascii=False)) + 3) // 4)


def _cost(candidate: ModelCandidate, input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * candidate.input_eur_per_million
            + output_tokens * candidate.output_eur_per_million) / 1_000_000


def _check_post_budget(budget: Any, input_tokens: int, output_tokens: int, cost: float) -> None:
    if input_tokens > budget.max_input_tokens:
        raise BudgetExceeded("input token budget exceeded")
    if output_tokens > budget.max_output_tokens:
        raise BudgetExceeded("output token budget exceeded")
    if input_tokens + output_tokens > budget.max_total_tokens:
        raise BudgetExceeded("total token budget exceeded")
    if cost > budget.max_cost_eur:
        raise BudgetExceeded("cost budget exceeded")
