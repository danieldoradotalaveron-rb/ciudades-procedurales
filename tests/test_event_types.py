"""A14: registered timeline event types expand into effects and core events (GPU-free)."""
from __future__ import annotations

import pytest

from src.core.common import load_config
from src.event_types import expansions, has_effects, names, scene_effects
from src.scene import schema
from src.timeline import timeline

EV = {"id": "fall_1", "type": "building_collapse", "t_s": 6.0, "at": {"xy": [0.0, 0.0]}, "max": 2, "flash": 0.2}


def _cfg(*events):
    c = load_config()
    c["timeline"] = list(c.get("timeline", [])) + [dict(e) for e in events]
    return c


def test_registered_type_is_valid_and_expands():
    assert "building_collapse" in names()
    c = _cfg(EV)
    assert has_effects(c) and not has_effects(load_config())
    fx, evs = expansions(c)
    assert {f["use"] for f in fx} == {"collapse", "tremor"} and all(f["id"].startswith("fall_1.") for f in fx)
    assert fx[0]["window"]["t_s"] == 6.0 and fx[0]["target"]["buildings"]["max"] == 2
    tl = timeline(c)
    assert tl["fall_1"]["type"] == "building_collapse" and tl["fall_1.e0"]["type"] == "flash"
    assert len(scene_effects(c)) == 2


def test_schema_accepts_registered_and_rejects_unknown():
    from pydantic import TypeAdapter
    ta = TypeAdapter(schema.Event)
    ta.validate_python(EV)
    with pytest.raises(Exception, match="unknown event type"):
        ta.validate_python({**EV, "type": "nope"})
    with pytest.raises(Exception):
        ta.validate_python({**EV, "max": 99})                   # the type's own Params
    with pytest.raises(Exception):
        ta.validate_python({"id": "f", "type": "flash", "t_s": 1.0})   # core types still strict (dur_s, amp)
