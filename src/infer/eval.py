"""Evaluation harness skeleton for model x capability comparisons."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from .router import InferenceError, Router


@dataclass(frozen=True)
class EvalCase:
    input: Any
    expected: Any | None = None
    name: str = ""
    split: str | None = None  # "dev" | "holdout"; None = assigned by a stable hash of the name (30 % holdout)
    tags: tuple[str, ...] = ()


def load_cases(path: str | Path) -> list[EvalCase]:
    cases = []
    with Path(path).open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                cases.append(EvalCase(input=item["input"], expected=item.get("expected"),
                                      name=item.get("name", f"case-{number}"),
                                      split=item.get("split"), tags=tuple(item.get("tags", ()))))
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError(f"invalid evaluation case at line {number}: {exc}") from exc
    if not cases:
        raise ValueError("evaluation set is empty")
    return cases


def split_of(case: EvalCase) -> str:
    if case.split in ("dev", "holdout"):
        return case.split
    return "holdout" if int(hashlib.sha256(case.name.encode("utf-8")).hexdigest(), 16) % 10 < 3 else "dev"


def select_split(cases: Iterable[EvalCase], split: str) -> list[EvalCase]:
    """'dev' (70 %, the only one to look at while tuning), 'holdout' (30 %, for promotion) or 'all'."""

    chosen = [case for case in cases if split == "all" or split_of(case) == split]
    if not chosen:
        raise ValueError(f"no cases in split {split!r}")
    return chosen


def dataset_version(cases: Iterable[EvalCase]) -> str:
    """Short hash of the frozen set (inputs, expectations, splits): a changed case is a new version."""

    rows = sorted(json.dumps([c.name, c.input, c.expected, split_of(c)], sort_keys=True, ensure_ascii=False)
                  for c in cases)
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()[:12]


def leaf_paths(value: Any, prefix: str = "") -> dict[str, Any]:
    """{"a/b": leaf} for nested dicts; lists and scalars are leaves (a merge patch replaces them whole)."""

    if isinstance(value, dict) and value:
        out: dict[str, Any] = {}
        for key, item in value.items():
            out.update(leaf_paths(item, f"{prefix}/{key}"))
        return out
    return {prefix or "/": value}


def evaluate(
    router: Router,
    capability_name: str,
    cases: Iterable[EvalCase],
    *,
    models: Iterable[str] | None = None,
    vram_probe: Callable[[], float | None] | None = None,
    unload: Callable[[Any], None] | None = None,
) -> dict[str, Any]:
    """Run every declared eligible model under the production router policy.

    Besides validity and whole-value ``exact``, a dict answer is compared to the expected one by leaf paths:
    ``paths`` (same set of paths touched) and ``values`` (same paths and same values; equals ``exact`` up to
    key order). ``vram_probe`` is sampled after every call (MiB, the model is loaded then) and ``unload`` runs
    after each model so the next one is measured alone.
    """

    capability = router.registry.get(capability_name)
    wanted = set(models) if models else None

    capability = router.registry.get(capability_name)
    rows = []
    materialized = list(cases)
    for candidate in capability.candidates:
        if candidate.remote and not capability.allow_remote_fallback:
            continue
        if wanted is not None and candidate.model not in wanted:
            continue
        valid = exact = paths_ok = schema_ok = oom = timeouts = busy = 0
        vram_peak: float | None = None
        attempts = 0
        latencies: list[float] = []
        tokens = 0
        cost = 0.0
        failures = []
        for case in materialized:
            try:
                result = router.run(capability_name, case.input, model=candidate.model)
                valid += 1
                schema_ok += 1
                attempts += result.attempts
                exact += int(case.expected is not None and result.value == case.expected)
                if isinstance(case.expected, dict) and isinstance(result.value, dict):
                    paths_ok += int(set(leaf_paths(result.value)) == set(leaf_paths(case.expected)))
                latencies.append(result.latency_ms)
                tokens += result.input_tokens + result.output_tokens
                cost += result.cost_eur
            except InferenceError as exc:
                reason = getattr(exc, "reason", None)
                kinds = getattr(exc, "kinds", ())
                # right shape, failed only the semantic validator: still schema-valid
                schema_ok += int(bool(kinds) and kinds[-1] == "semantic")
                oom += int(reason == "oom")
                timeouts += int(reason in ("timeout", "backend_down"))
                busy += int(reason in ("render_active", "queue_full", "gpu_busy", "insufficient_vram", "circuit_open"))
                failures.append({"case": case.name, "error": str(exc), "reason": reason})
            if vram_probe is not None:
                sample = vram_probe()
                if sample is not None:
                    vram_peak = sample if vram_peak is None else max(vram_peak, sample)
        if unload is not None:
            unload(candidate)
        count = len(materialized)
        rows.append({
            "model": candidate.model, "backend": candidate.backend, "cases": count,
            "valid": valid, "valid_rate": valid / count if count else 0.0,
            "schema_valid_rate": schema_ok / count if count else 0.0,
            "oom": oom, "timeouts": timeouts, "busy": busy,
            "expected_cases": sum(1 for c in materialized if c.expected is not None),
            "exact": exact, "exact_rate": exact / count if count else 0.0,
            "paths": paths_ok, "paths_rate": paths_ok / count if count else 0.0,
            "attempts_per_valid": round(attempts / valid, 3) if valid else 0.0,
            "vram_peak_mb": vram_peak,
            "latency_p50_ms": _quantile(latencies, 0.50),
            "latency_p95_ms": _quantile(latencies, 0.95),
            "tokens": tokens, "cost_eur": round(cost, 8), "failures": failures,
        })
    return {"capability": capability_name, "models": rows, "dataset_version": dataset_version(materialized),
            "cases": len(materialized)}


def write_result(result: dict[str, Any], path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _quantile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = round((len(ordered) - 1) * fraction)
    return round(ordered[index], 3)
