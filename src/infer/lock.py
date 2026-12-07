"""Pinned model identities (`config/infer/models.lock.json`).

A tag such as `qwen3.5:4b` can change under our feet, so every call records the digest the lock pins for it.
The lock is data, written by `scripts/infer/verify_models.py`; a missing lock only means "unknown", never an error.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_LOCK = Path(__file__).resolve().parents[2] / "config" / "infer" / "models.lock.json"


@dataclass(frozen=True)
class LockedModel:
    alias: str
    tag: str
    digest: str | None
    quantization: str | None
    approved: bool
    approved_for: tuple[str, ...]
    measured_peak_vram_mb: float | None
    preview_shared: bool
    artifact_size_bytes: int | None
    exclusive_gpu: bool
    default_reasoning_effort: str | None
    runtime: str


class ModelLock:
    def __init__(self, data: dict[str, Any] | None = None):
        data = data or {}
        self.runtime_version: str | None = (data.get("runtime") or {}).get("version")
        self._by_tag: dict[str, LockedModel] = {}
        for alias, item in (data.get("models") or {}).items():
            model = LockedModel(
                alias=alias, tag=item["model"], digest=item.get("digest"),
                quantization=item.get("quantization"), approved=bool(item.get("approved", False)),
                approved_for=tuple(item.get("approved_for", ())),
                measured_peak_vram_mb=item.get("measured_peak_vram_mb"),
                preview_shared=bool(item.get("preview_shared", False)),
                artifact_size_bytes=item.get("artifact_size_bytes"),
                exclusive_gpu=bool(item.get("exclusive_gpu", False)),
                default_reasoning_effort=item.get("default_reasoning_effort"),
                runtime=item.get("runtime", "ollama"),
            )
            self._by_tag[model.tag] = model

    @classmethod
    def load(cls, path: str | Path | None = None) -> "ModelLock":
        source = Path(path or os.environ.get("INFER_MODELS_LOCK") or DEFAULT_LOCK)
        try:
            return cls(json.loads(source.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return cls()

    def get(self, tag: str) -> LockedModel | None:
        return self._by_tag.get(tag)

    def identity(self, tag: str) -> dict[str, Any]:
        """Telemetry fields for a model tag: alias, digest, quantization and the pinned runtime version."""

        model = self.get(tag)
        return {
            "model_alias": model.alias if model else None,
            "model_digest": model.digest if model else None,
            "quantization": model.quantization if model else None,
            "runtime_version": self.runtime_version,
        }
