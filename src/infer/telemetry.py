"""Append-only JSONL telemetry and aggregate reporting."""

from __future__ import annotations

import json
import os
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def cache_dir() -> Path:
    root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return root / "paris-after-collapse" / "infer"


class Telemetry:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else cache_dir() / "calls.jsonl"
        self._lock = threading.Lock()

    def record(self, event: dict[str, Any]) -> None:
        row = {"timestamp": datetime.now(timezone.utc).isoformat(), **event}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
        with self._lock:
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()

    def events(self) -> Iterable[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows = []
        with self.path.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid telemetry at {self.path}:{line_number}") from exc
        return rows

    def report(self, claude_cost_eur: float | None = None, include_simulated: bool = False) -> dict[str, Any]:
        all_events = list(self.events())
        events = [e for e in all_events if include_simulated or not e.get("simulated")]
        grouped: dict[str, dict[str, Any]] = defaultdict(lambda: {
            "calls": 0, "valid": 0, "fallbacks": 0, "tokens": 0,
            "cost_eur": 0.0, "latency_ms": [],
        })
        for event in events:
            stats = grouped[event.get("capability", "unknown")]
            stats["calls"] += 1
            stats["valid"] += int(bool(event.get("valid")))
            stats["fallbacks"] += int(bool(event.get("fallback")))
            stats["tokens"] += int(event.get("input_tokens", 0)) + int(event.get("output_tokens", 0))
            stats["cost_eur"] += float(event.get("cost_eur", 0.0))
            for field in ("queue_ms", "load_ms"):
                if event.get(field) is not None:
                    stats.setdefault(field + "_total", 0.0)
                    stats[field + "_total"] += float(event[field])
            if event.get("vram_peak_mb") is not None:
                stats["vram_peak_mb"] = max(stats.get("vram_peak_mb", 0.0), float(event["vram_peak_mb"]))
            stats["latency_ms"].append(float(event.get("latency_ms", 0.0)))
        capabilities = {}
        for name, stats in grouped.items():
            latencies = sorted(stats.pop("latency_ms"))
            stats["valid_rate"] = stats["valid"] / stats["calls"] if stats["calls"] else 0.0
            stats["latency_p50_ms"] = _percentile(latencies, 0.50)
            stats["latency_p95_ms"] = _percentile(latencies, 0.95)
            stats["cost_eur"] = round(stats["cost_eur"], 8)
            capabilities[name] = stats
        delegated = round(sum(item["cost_eur"] for item in capabilities.values()), 8)
        result: dict[str, Any] = {
            "events": len(events),
            "simulated_excluded": len(all_events) - len(events),
            "delegated_cost_eur": delegated,
            "capabilities": capabilities,
        }
        if claude_cost_eur is not None:
            result["claude_cost_eur"] = claude_cost_eur
            result["saving_eur"] = round(claude_cost_eur - delegated, 8)
            result["delegation_is_cheaper"] = delegated < claude_cost_eur
        return result


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    index = round((len(values) - 1) * fraction)
    return round(values[index], 3)
