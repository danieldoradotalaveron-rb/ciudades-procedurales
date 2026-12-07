"""The small agents: local models through src.infer, always behind a capability contract.

Deterministic code comes first everywhere in the studio; this module is only for what code cannot do (free text ->
merge patch, one-line titles). Without a local model it raises ModelUnavailable and the studio carries on without it.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

LOOK_CONTEXT_DROP = {"grading": ("mobile",)}      # long sub-blocks the model does not need to edit a look


class ModelUnavailable(RuntimeError):
    pass


def look_context(raw: dict) -> dict:
    ctx = {}
    for b in ("grading", "pixel_art", "tower_glitch"):
        if isinstance(raw.get(b), dict):
            ctx[b] = {k: v for k, v in raw[b].items() if k not in LOOK_CONTEXT_DROP.get(b, ())}
    return ctx


def blocks_context(raw: dict, blocks: list[str], limit: int = 3500) -> dict:
    """The scene blocks a change request is about, each cut to ``limit`` characters of JSON (model budget)."""
    out = {}
    for b in blocks:
        if b in raw and len(json.dumps(raw[b])) <= limit:
            out[b] = raw[b]
        elif b in raw and isinstance(raw[b], dict):
            out[b] = {k: v for k, v in raw[b].items() if len(json.dumps(v)) <= 400}
    return out


def text_to_patch(slug: str, request: str, raw: dict, *, router=None, context_fn: Callable = look_context) -> dict:
    """{"patch", "by": {kind: "model", model, backend, attempts, latency_ms, tokens, cost_eur}} for a free-text change."""
    try:
        if router is None:
            from src.infer import Router
            router = Router()
        res = router.run("scene_patch", {"request": request, "scene": f"scenes/{slug}/scene.json",
                                          "context": context_fn(raw)})
    except Exception as e:                                                 # noqa: BLE001 - Ollama down, budget, schema...
        raise ModelUnavailable(f"{type(e).__name__}: {e}") from e
    return {"patch": res.value["patch"],
            "by": {"kind": "model", "model": res.model, "backend": res.backend, "attempts": res.attempts,
                   "latency_ms": round(res.latency_ms), "tokens": res.input_tokens + res.output_tokens,
                   "cost_eur": res.cost_eur}}


def telemetry_report(path: Path | None = None) -> dict[str, Any]:
    """What the small agents have cost so far (src/infer telemetry); {} when nothing has been called."""
    from src.infer.telemetry import Telemetry
    try:
        return Telemetry(path).report()
    except Exception:                                                      # noqa: BLE001
        return {}
