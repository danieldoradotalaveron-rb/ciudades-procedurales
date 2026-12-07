"""The intent document (``scenes/<slug>/intent.json``): what the user means, as an instance of the six-dimension grammar.

Optional: a scene without one works as before. ``scene.json`` is derived from it (src/grammar/compose.py), never the
other way round by hand. Every field is optional except ``prompt`` so a partial intent is already valid; the validator
(src/grammar/validate.py) says what is incompatible or cannot be drawn yet.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AXES = ("structural", "aesthetic", "narrative")
DIMENSIONS = ("world", "props", "events", "style", "motion", "composition")
WATER = ("none", "shore", "partial", "flooded")
RENDER = ("pixel", "mono", "halftone", "plain")
PACE = ("still", "slow", "steady", "tense", "frantic")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reference(_Strict):
    kind: Literal["image", "text"]
    value: str = Field(min_length=1, description="path (image) or free text (text)")
    use: list[Literal["palette", "contrast", "density", "vocabulary"]] = []


class Landmark(_Strict):
    family: str | None = Field(None, description="generator or kit id: spire_cluster, cathedral...")
    preset: str | None = None
    traits: list[str] = Field([], description="lexicon words: brutalist, gothic, ruined...")
    interior: bool = False


class World(_Strict):
    structure: str | None = Field(None, description="structural axis: city, industrial_complex, monument_field...")
    landmark: Landmark = Landmark()
    water: Literal["none", "shore", "partial", "flooded"] = "none"
    damage: float | None = Field(None, ge=0, le=1)
    region: str | None = None
    place: str | None = Field(None, description="free-text place, resolved by `cli new`")


class Prop(_Strict):
    kind: Literal["detail", "people", "kit", "layer"]
    id: str
    preset: str | None = None
    density: float | None = Field(None, ge=0, le=1)
    traits: list[str] = []


class Event(_Strict):
    recipe: str
    anchor: str | None = Field(None, description="k1|k2|k3|loop_start|loop_end, or a free label")
    behaviour: str | None = None


class Style(_Strict):
    look: str | None = None
    atmosphere: str | None = None
    render: Literal["pixel", "mono", "halftone", "plain"] = "pixel"
    palette_from: str | None = Field(None, description="reference image path")
    light: list[str] = Field([], description="lexicon words: reddish, cold, amber...")


class Motion(_Strict):
    camera_rig: str | None = None
    camera_moves: list[str] = Field([], description="descend, orbit, rise, push_in, crane, enter_interior...")
    pace: Literal["still", "slow", "steady", "tense", "frantic"] = "steady"
    behaviours: list[str] = Field([], description="inspect, march, flee, vigil...")


class Composition(_Strict):
    focus: str | None = None
    framing: list[str] = Field([], description="low_angle, wide, centered, deep...")
    horizon: Literal["high", "mid", "low"] | None = None


class Axes(_Strict):
    structural: str | None = None
    aesthetic: str | None = None
    narrative: str | None = None


class Lock(_Strict):
    path: str = Field(description="dotted path into the intent, e.g. style.look or world.landmark.family")
    reason: str | None = None


class Intent(_Strict):
    version: Literal[1] = 1
    prompt: str = Field(min_length=3)
    seed: int = 1
    adjectives: list[str] = []
    axes: Axes = Axes()
    world: World = World()
    props: list[Prop] = []
    events: list[Event] = []
    style: Style = Style()
    motion: Motion = Motion()
    composition: Composition = Composition()
    references: list[Reference] = []
    must_have: list[str] = []
    must_not: list[str] = []
    locks: list[Lock] = []

    @field_validator("adjectives", "must_have", "must_not")
    @classmethod
    def _norm(cls, v):
        return [s.strip().lower() for s in v if s.strip()]

    def canonical(self) -> dict:
        return json.loads(self.model_dump_json(exclude_defaults=False))


def load_intent(path: str | Path) -> Intent:
    return Intent.model_validate_json(Path(path).read_text(encoding="utf-8"))


def get_path(data: dict, path: str):
    """Dotted lookup; returns (found, value). A list on the way is searched element-wise and flattened."""
    cur = [data]
    for part in path.split("."):
        nxt = []
        for c in cur:
            if isinstance(c, dict) and part in c:
                nxt.append(c[part])
            elif isinstance(c, list):
                nxt.extend(x[part] for x in c if isinstance(x, dict) and part in x)
        cur = nxt
        if not cur:
            return False, None
    flat = []
    for c in cur:
        flat.extend(c) if isinstance(c, list) else flat.append(c)
    return True, (flat[0] if len(flat) == 1 and not any(isinstance(c, list) for c in cur) else flat)
