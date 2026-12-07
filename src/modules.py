"""Module registry: every pipeline stage is a *slot* with interchangeable implementations.

    @register("camera.rig", "orbit_pivot")
    class OrbitPivot(Module):
        class Params(BaseModel): ...
        @classmethod
        def describe(cls) -> str: ...      # one line + minimal example: what an agent reads in the catalogue

A scene picks one implementation per slot (`{"use": "<name>", ...params}`). `Params` (pydantic) validates the block
and gives the JSON Schema; `catalogue()` lists slot, name, description and schema, so an agent (Claude or a local
model) can discover what exists without reading the code.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict

MODULES: dict[str, dict[str, type]] = {}


class Params(BaseModel):
    """Base for module parameters: unknown keys are errors, `comment` is always allowed."""
    model_config = ConfigDict(extra="forbid")
    comment: str | None = None


class Module:
    slot = ""
    name = ""
    Params = Params

    @classmethod
    def describe(cls) -> str:
        return (cls.__doc__ or "").strip().splitlines()[0] if cls.__doc__ else ""


def register(slot: str, name: str):
    def deco(cls):
        if name in MODULES.setdefault(slot, {}):
            raise ValueError(f"module {slot}/{name} registered twice")
        cls.slot, cls.name = slot, name
        MODULES[slot][name] = cls
        return cls
    return deco


def get(slot: str, name: str) -> type:
    _load()
    try:
        return MODULES[slot][name]
    except KeyError:
        raise ValueError(f"{slot}: unknown module {name!r}; available: {sorted(MODULES.get(slot, {}))}") from None


def catalogue() -> list[dict]:
    """[{slot, name, describe, schema}] of every registered module."""
    _load()
    return [{"slot": s, "name": n, "describe": c.describe(), "schema": c.Params.model_json_schema()}
            for s in sorted(MODULES) for n, c in sorted(MODULES[s].items())]


def _load():
    # modules register on import
    import src.core.camera_rigs  # noqa: F401
    import src.core.geo  # noqa: F401
