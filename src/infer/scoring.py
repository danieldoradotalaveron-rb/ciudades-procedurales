"""Deterministic model selection (deep-research-report, "Selección final de modelo").

    score = 0.55 * quality + 0.20 * latency + 0.15 * vram + 0.10 * stability

after mandatory filters: schema valid 100 %, semantic valid >= the capability threshold (97 % when its output can
change a scene, 95 % when it only informs), no OOM. The smallest model that passes is promoted even if a larger one
scores a little higher: the point of the local model is to leave small work off Claude, not to move frontier reasoning
onto the GPU.
"""

from __future__ import annotations

from typing import Any

WEIGHTS = {"quality": 0.55, "latency": 0.20, "vram": 0.15, "stability": 0.10}
SEMANTIC_SCENE, SEMANTIC_INFO = 0.97, 0.95
TOTAL_VRAM_MB = 16303.0


def threshold(affects_scene: bool) -> float:
    return SEMANTIC_SCENE if affects_scene else SEMANTIC_INFO


def clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def components(row: dict[str, Any], *, budget_s: float, total_vram_mb: float = TOTAL_VRAM_MB) -> dict[str, float]:
    quality = row["exact_rate"] if row.get("expected_cases") else row["valid_rate"]
    return {
        "quality": clamp(quality),
        "latency": clamp(1.0 - row["latency_p95_ms"] / (budget_s * 1000.0)),
        "vram": clamp(1.0 - (row.get("vram_peak_mb") or total_vram_mb) / total_vram_mb),
        # first-try validity: retries and infrastructure trouble both cost stability
        "stability": clamp((1.0 / row["attempts_per_valid"] if row["attempts_per_valid"] else 0.0)
                           * (1.0 - (row.get("timeouts", 0) + row.get("oom", 0)) / max(1, row["cases"]))),
    }


def score(row: dict[str, Any], *, budget_s: float, total_vram_mb: float = TOTAL_VRAM_MB) -> float:
    parts = components(row, budget_s=budget_s, total_vram_mb=total_vram_mb)
    return round(sum(WEIGHTS[k] * v for k, v in parts.items()), 4)


def filters(row: dict[str, Any], *, affects_scene: bool) -> list[str]:
    """Reasons the row fails the mandatory filters (empty = passes)."""

    out = []
    if row["schema_valid_rate"] < 1.0:
        out.append(f"schema valid {row['schema_valid_rate']:.0%} < 100%")
    if row["valid_rate"] < threshold(affects_scene):
        out.append(f"semantic valid {row['valid_rate']:.0%} < {threshold(affects_scene):.0%}")
    if row.get("oom", 0):
        out.append(f"{row['oom']} OOM")
    return out


def pick(rows_by_model: dict[str, dict[str, Any]], sizes: dict[str, int], *, affects_scene: bool) -> str | None:
    """Smallest model (artifact size) whose row passes the filters; None when nobody does."""

    passing = [m for m, row in rows_by_model.items() if not filters(row, affects_scene=affects_scene)]
    return min(passing, key=lambda m: (sizes.get(m, 1 << 62), m)) if passing else None
